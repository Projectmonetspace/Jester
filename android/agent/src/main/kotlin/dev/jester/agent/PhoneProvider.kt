package dev.jester.agent

import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The model on this phone as a provider like any other. It keeps the model in memory between the steps of a task and lets it go when
 * nobody has asked for a while, or when Android needs the memory ([release]). One for the whole app.
 */
class PhoneProvider(private val models: PhoneModels, private val open: (String) -> PhoneEngine = { models.open(it) },
                    /** Why it must not run right now (too hot, nearly empty, no memory), or "". */
                    private val trouble: (PhoneModel, loaded: Boolean) -> String = { _, _ -> "" }) : Provider(ID, timeoutS = 180.0) {
    private val lock = Any()
    private var loaded: Pair<String, PhoneEngine>? = null
    @Volatile private var stop: AtomicBoolean? = null
    @Volatile private var busy = false
    private val later = Executors.newSingleThreadScheduledExecutor { r -> Thread(r, "jester-phone-model").apply { isDaemon = true } }
    private var idle: ScheduledFuture<*>? = null
    private val idleS = models.spec.num("idle_s")!!.toLong()

    /** "" when this model could begin now. */
    fun ready(id: String): String {
        val m = models.model(id) ?: return "The model isn't on this phone."
        return if (!models.here(id)) "${m.name} isn't on this phone. Get it in Settings → Models → On this phone." else trouble(m, loaded?.first == id)
    }

    override fun doComplete(req: ModelRequest): ModelResponse {
        val mine = AtomicBoolean()
        req.abort = { mine.set(true) }
        stop = mine
        synchronized(lock) {
            if (mine.get()) throw Cancelled()
            ready(req.model).let { if (it.isNotEmpty()) throw BadRequest(it, id) }     // asking again right away wouldn't help
            idle?.cancel(false)
            busy = true
            try {
                val engine = loaded?.takeIf { it.first == req.model }?.second ?: run {
                    drop()
                    open(req.model).also { loaded = req.model to it }
                }
                val r = engine.reply(req.messages.filter { it.role == "system" }.joinToString("\n\n") { it.text },
                    req.messages.filter { it.role != "system" }.joinToString("\n\n") { it.text }, req.schema, req.maxTokens, mine::get)
                val out = r.text.length / 3L
                return ModelResponse(r.text, id, req.model, TokenUsage(maxOf(0, r.tokens - out), out, 0.0))
            } catch (e: PhoneUnavailable) { throw BadRequest(e.message!!, id)
            } catch (e: java.io.IOException) { throw BadRequest("the model stopped: ${e.message?.take(120)}", id)
            } finally {
                busy = false
                idle = later.schedule({ release() }, idleS, TimeUnit.SECONDS)
            }
        }
    }

    private fun drop() { loaded?.second?.close(); loaded = null }

    /** Give the memory back, unless it is working. */
    fun release() { if (!busy) synchronized(lock) { if (!busy) drop() } }

    /** Before its files are deleted: stop what runs and let go of it. */
    fun leave() { cancel(); synchronized(lock) { drop() } }

    override fun cancel() { stop?.set(true) }

    companion object {
        const val ID = "phone"
    }
}

/**
 * How a small model on the phone works through a task. The usual planner prompt is far too long for it (13 to 28 s a step), so it gets
 * short questions, one at a time, each with a fixed form of answer: is this a question or something to do on the phone, is it finished,
 * and what is the one next step. The rules that decide what needs your yes are the same as for every other model.
 */
class Mini(private val spec: Map<String, Any?>, private val model: PhoneModel, private val ask: (system: String, user: String, schema: String?, maxTokens: Int) -> String) {
    private val prompts = spec.map("prompts")

    private fun json(prompt: String, user: String, form: String, maxTokens: Int): Map<String, Any?> =
        Parse.firstObject(ask(prompt, user, Json.write(spec.map("schemas")[form]), maxTokens)) { true }
            ?: throw ParseError("the model on this phone gave no usable answer")

    private val context = spec.num("context")!!

    /** How many tokens are left for what you said, beside these rules and an answer of [out]. */
    private fun room(system: String, out: Int) = context - out - SPARE - Prompts.tokens(system)

    /** It is never cut: the end may be what matters ("… but not on Sunday"). Null when it fits. */
    private fun tooLong(text: String, room: Double, yours: String): Map<String, Any?>? {
        val over = Prompts.tokens(text) - room
        if (over <= 0) return null
        val each = if (yours.isEmpty()) 1.0 else Prompts.tokens(yours) / yours.length
        val chars = minOf(Math.ceil(over / each / 100).toInt() * 100, yours.length)
        return done("This is too long for the model on this phone, and I don't want to leave out a part of it by myself. " +
            "Make it about $chars characters shorter, ask for one part at a time, or use another model for it.", false)
    }

    /** The next action. [first]: nothing has been done for this task and it isn't being taken up again. */
    fun next(ctx: PromptContext, first: Boolean): Map<String, Any?> {
        if (first && ctx.mode == "act" && ctx.steering.isEmpty()) {
            tooLong(ctx.task, room(prompts.str("sort"), 30), ctx.task)?.let { return it }
            val question = json(prompts.str("sort"), ctx.task, "sort", 30)["kind"] == "question"
            if (question) {
                val rules = prompts.str("answer") + "\n" + Prompts.todayLine(ctx.today) + Memory.block(ctx.memory)
                tooLong(ctx.task, room(rules, 300), ctx.task)?.let { return it }
                val text = ask(rules, ctx.task, null, 300)
                if (text.isBlank()) throw ParseError("the model on this phone gave no answer")
                return done(text)
            }
        }
        if (!model.steps) return done(spec.str("only_answers"), false)
        val rules = prompts.str("step") + Prompts.wishes(ctx.wishes)
        val room = minOf(room(rules, 160), room(prompts.str("check"), 120))
        val screen = Prompts.phonePrompt(ctx, spec.num("screen_tokens")!!.toInt(), spec.num("history")!!.toInt(), room)
        tooLong(screen, room, ctx.task + ctx.steering.joinToString(""))?.let { return it }
        val last = ctx.history.lastOrNull { Spec.actions().map(it.action.str("action")).str("kind") in listOf("act", "show") }
        if (last != null && ctx.steering.isEmpty()) {
            val c = json(prompts.str("check"), screen, "check", 120)
            if (c["finished"] == true) return done(c.str("text")) - "_local"
        }
        var step = act(json(rules, screen, "step", 160), ctx)
        // A small model likes to do its last step again, which would turn a switch off that it has just turned on.
        if (last != null && same(step, last)) {
            step = act(json(rules, screen + "\n" + prompts.str("again").replace("{step}", last.line().substringBefore(" → ")), "step", 160), ctx)
            if (same(step, last)) return done("The model on this phone doesn't know how to go on from here.", false)
        }
        return step
    }

    private fun same(a: Map<String, Any?>, s: Step) = a["action"] in listOf("tap", "type", "open_app", "point") && s.action["action"] == a["action"] &&
        s.action.str("reason") == a.str("reason") && s.outcome.let { o -> listOf("ok", "done", "no visible change").any { o.startsWith(it) } }

    /** [_local]: nothing was done on the phone, so there is nothing to check on its screen. */
    private fun done(text: String, ok: Boolean = true) = mapOf("action" to "done", "summary" to text.trim().take(1500), "success" to ok, "_local" to true)

    private fun act(r: Map<String, Any?>, ctx: PromptContext): Map<String, Any?> {
        val text = r.str("text").trim()
        val on = r.num("n")?.toInt()
        val el = on?.let { n -> ctx.obs.elements.firstOrNull { it.id == n } ?: throw ParseError("there is no [$n] on the screen") }
        val name = el?.label().orEmpty().ifEmpty { el?.role.orEmpty() }.take(40)
        val target = on?.let { mapOf("element" to it.toLong()) }
        val show = ctx.mode != "act"
        return when (val what = r.str("do")) {
            "tap" -> if (show) mapOf("action" to "point", "target" to target, "label" to "Tap “$name”", "reason" to "Tap “$name”")
                else mapOf("action" to "tap", "target" to target, "risk" to r.str("risk", "none"), "reason" to "Tap “$name”")
            "type" -> if (show) mapOf("action" to "point", "target" to target, "label" to "Type “${text.take(60)}” here", "reason" to "Type “${text.take(60)}”")
                else mapOf("action" to "type", "target" to target, "text" to text, "submit" to (r["enter"] == true), "reason" to "Type into “$name”: “${text.take(60)}”")
            "done" -> done(text) - "_local"
            "ask" -> mapOf("action" to "ask_user", "question" to text.ifEmpty { "What should I do next?" })
            "open" -> if (show) done("Open $text.") else mapOf("action" to "open_app", "name" to text, "reason" to "Open $text")
            "scroll", "back", "home" -> if (show) done(mapOf("scroll" to "Scroll down to see more.", "back" to "Go back.", "home" to "Go to the home screen.").getValue(what))
                else if (what == "scroll") mapOf("action" to "swipe", "direction" to "up", "reason" to "Scroll down") else mapOf("action" to what)
            else -> throw ParseError("the model on this phone gave no usable step")
        }
    }

    private companion object { const val SPARE = 48 }         // for the model's own marks around each message
}
