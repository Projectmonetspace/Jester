package dev.jester.agent

import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException

/** The user stopped the task while a model call was in flight. */
class Cancelled : Exception("cancelled")

/** [waitS]: how soon asking again could help (a busy model, no connection); null: it can't. */
open class AllProvidersFailed(message: String, val waitS: Double? = null) : ProviderError(message)

data class Attempt(val ref: String, val outcome: String, val again: Double? = null)

class RoutedDecision(val decision: Decision, val info: ModelInfo, val costUsd: Double?, val attempts: List<Attempt>,
                     val sentImages: Boolean)

class RoutedResponse(val response: ModelResponse, val info: ModelInfo, val costUsd: Double?,
                     val attempts: List<Attempt>, val sentImages: Boolean)

/** Tokens a model may think, on top of its reply. */
private const val THINKING_ROOM = 2000

/** Fallback router: walks a role's chain, handles 429 cooldowns, missing keys and cancellation. */
class Router(
    val cfg: AgentConfig,
    val usage: UsageTracker = UsageTracker(),
    providers: Map<String, Provider> = emptyMap(),
    private val clock: () -> Double = ::monotonicSeconds,
    private val client: okhttp3.OkHttpClient? = null,
    val budget: Budget = Budget(cfg.limits),
) {
    private val providers = HashMap(providers)
    private val cooldown = HashMap<String, Double>()
    private val disabled = HashMap<String, String>()
    private val silent = HashMap<String, Double>()      // until when it is asked last: it left you waiting

    /** Nothing at all for this long: ask the next model (a reply usually begins within one second). */
    @Volatile var silenceS = 8.0
    private val began = ArrayDeque<Double>()            // how long the last replies took to begin, in s
    private var inVain = 0                              // models in a row that said nothing: then it may well be the connection

    /** [silenceS]; longer where replies take that long to begin (a slow connection, a big picture to send), or none came. */
    private fun silence(): Double = synchronized(this) {
        maxOf(silenceS, minOf(30.0, 2 * (began.maxOrNull() ?: 0.0))) * (1 shl minOf(inVain, 2))
    }

    internal fun answered(afterS: Double) = synchronized(this) { began.addLast(afterS); if (began.size > 8) began.removeFirst(); inVain = 0 }
    private val pool = Executors.newCachedThreadPool { r -> Thread(r, "jester-model").apply { isDaemon = true } }

    @Synchronized
    fun provider(id: String): Provider = providers.getOrPut(id) { cfg.buildProvider(id, client) }

    @Synchronized
    fun firstAvailable(role: String, chain: List<Pair<String, String>>? = null): ModelInfo? {
        for ((pid, model) in inOrder(chain ?: cfg.chain(role))) {
            if (pid in disabled || (cooldown["$pid:$model"] ?: 0.0) > clock()) continue
            if (!keyPresent(pid)) continue
            return cfg.modelInfo(pid, model)
        }
        return null
    }

    private fun keyPresent(pid: String): Boolean {
        if (pid in providers) return true
        val env = cfg.providers[pid]?.get("key_env") as? String ?: return true
        return !cfg.keys(env).isNullOrEmpty()
    }

    /** Asks you: may the work go from this company to that one? */
    @Volatile var mayLeave: ((String, String) -> Boolean)? = null
    private val left = HashMap<Pair<String, String>, Boolean>()          // what you said, for this task

    /** The company you gave this job: the first in the list that you can use at all. */
    private fun home(chain: List<Pair<String, String>>): String = chain.firstOrNull { (p, _) -> (p in cfg.providers || p in providers) && keyPresent(p) }?.first ?: ""

    /** True or false: it is settled whether the work may go there. Null: you haven't been asked. A model on your own computer is no company. */
    private fun open(home: String, pid: String): Boolean? {
        if (home.isEmpty() || pid == home || pid == "fake" || truthy(cfg.providers[pid]?.get("local")) ||
            java.net.URI.create(cfg.providers[pid]?.str("base_url").orEmpty().substringBefore("\$")).host in setOf("localhost", "127.0.0.1", "[::1]")) return true
        return when (cfg.safety["other_company"]) {
            "always" -> true
            "never" -> false
            else -> synchronized(left) { left[home to pid] } ?: if (mayLeave == null) false else null
        }
    }

    private fun maySend(home: String, ref: String, attempts: MutableList<Attempt>, ask: Boolean = true): Boolean {
        val pid = ref.substringBefore(':')
        val ok = open(home, pid) ?: if (ask) (mayLeave?.invoke(home, pid) ?: false).also { synchronized(left) { left[home to pid] = it } } else null
        if (ok != true) attempts += Attempt(ref, "not asked: another company, and you didn't allow that")
        return ok == true
    }

    /** For whoever walks a list by themselves: may this one be asked, if need be after asking you? */
    fun allowed(chain: List<Pair<String, String>>, ref: String): Boolean = maySend(home(chain), ref, mutableListOf())

    /** As you set it, but one that left you waiting comes last for a while. */
    private fun inOrder(chain: List<Pair<String, String>>): List<Pair<String, String>> = synchronized(this) {
        chain.sortedBy { (p, m) -> (silent["$p:$m"] ?: 0.0) > clock() }
    }

    /** How long this task stood waiting for models, in all. */
    @Volatile var waitedMs = 0.0; private set

    internal fun <T> waiting(block: () -> T): T {
        val t0 = System.nanoTime()
        try { return block() } finally { synchronized(this) { waitedMs += (System.nanoTime() - t0) / 1e6 } }
    }

    internal fun wasSilent(ref: String) { synchronized(this) { silent[ref] = clock() + 120.0; silences++; inVain++ } }
    @Volatile var silences = 0; private set

    /** How long a reply may show no sign of life. Null: as long as the call may take, for a model on your own computer, one that thinks
     *  first, or a reply that comes all at once. The last one that can answer gets longer: it may just be slow. */
    private fun patience(provider: Provider, info: ModelInfo, role: String, chain: List<Pair<String, String>>?): Double? {
        val effort = extra(info)?.get("reasoning").asMap()?.get("effort")
        if (truthy(cfg.providers[info.provider]?.get("local")) || !provider.streams || (effort != null && effort != "none")) return null
        if (info.provider != "openrouter") return silence() * 3         // it may think first without saying so
        val order = inOrder(chain ?: cfg.chain(role))
        val at = order.indexOfFirst { (p, m) -> "$p:$m" == info.ref }
        val another = order.drop(at + 1).any { (p, m) -> synchronized(this) { p !in disabled && (cooldown["$p:$m"] ?: 0.0) <= clock() && (silent["$p:$m"] ?: 0.0) <= clock() } && keyPresent(p) }
        return silence() * (if (another && at >= 0) 1 else 3)
    }

    private fun candidates(role: String, chain: List<Pair<String, String>>?, attempts: MutableList<Attempt>) = sequence {
        val c = chain ?: cfg.chain(role)
        if (c.isEmpty()) throw AllProvidersFailed("no models configured for role '$role'")
        for ((pid, model) in inOrder(c)) {
            val ref = "$pid:$model"
            val off = synchronized(this@Router) { disabled[pid] }
            if (off != null) { attempts += Attempt(ref, "skipped: $off"); continue }
            val wait = synchronized(this@Router) { cooldown[ref] ?: 0.0 } - clock()
            if (wait > 0) { attempts += Attempt(ref, "cooling down ${Math.rint(wait).toLong()}s after rate limit", wait); continue }
            val info = cfg.modelInfo(pid, model)
            val provider = try { provider(pid) } catch (e: AuthError) {
                val why = (e.message ?: "").substringAfter(": ")
                synchronized(this@Router) { disabled[pid] = why }
                attempts += Attempt(ref, "skipped: $why")
                continue
            }
            yield(Triple(ref, info, provider))
        }
    }

    private fun request(info: ModelInfo, provider: Provider, messages: List<Message>, maxTokens: Int, jsonMode: Boolean,
                        temperature: Double, schema: String? = null): ModelRequest {
        val msgs = if (info.vision) messages else stripImages(messages)
        val p = cfg.providers[info.provider] ?: emptyMap()
        var cacheControl = info.cache == "explicit" || p["kind"] == "anthropic"
        if (!((p["prompt_cache"] as? Boolean) ?: (p["kind"] == "anthropic"))) cacheControl = false
        return ModelRequest(msgs, info.model, maxTokens, temperature, jsonMode && info.jsonMode, provider.timeoutS,
            info.routing, cacheControl, extra(info), schema)
    }

    /** Catalogue extras, plus OpenRouter's `reasoning` field so models don't think at length by default. */
    internal fun extra(info: ModelInfo): Map<String, Any?>? {
        val extra = LinkedHashMap(info.extraBody ?: emptyMap())
        if (info.provider == "openrouter" && "reasoning" !in extra) {
            val setting = cfg.planner["reasoning_effort"] as? String ?: "off"
            Reasoning.param(Reasoning.modelMeta(info.model), setting)?.let { extra["reasoning"] = it }
        }
        // Models that can think do so by default in Ollama. The others ignore this.
        if (info.provider == "ollama" && extra.keys.none { it in setOf("think", "reasoning", "reasoning_effort") }) {
            val setting = cfg.planner["reasoning_effort"] as? String ?: "off"
            if (setting != "default") extra["think"] = setting != "off"
        }
        return extra.ifEmpty { null }
    }

    /** The longest reply. Thinking counts towards it, also where a model can't leave it out. Only what is used is paid. */
    internal fun room(info: ModelInfo, maxTokens: Int, role: String): Int {
        if (role == "speed test") return maxTokens       // you were told what it costs at most
        val asked = extra(info)?.get("reasoning") as? Map<*, *> ?: return maxTokens
        return if (asked["enabled"] != false && asked["effort"] != "none") maxTokens + THINKING_ROOM else maxTokens
    }

    private fun failed(ref: String, pid: String, e: ProviderError, attempts: MutableList<Attempt>) = synchronized(this) {
        when (e) {
            is RateLimited -> {
                val cool = e.retryAfter ?: 30.0
                cooldown[ref] = clock() + minOf(cool, 3600.0)
                attempts += Attempt(ref, "rate limited; cooling down ${Math.rint(cool).toLong()}s", cool)
            }
            is AuthError -> { disabled[pid] = "authentication failed"; attempts += Attempt(ref, Redact.apply(e.message ?: "")) }
            else -> attempts += Attempt(ref, Redact.apply(e.message ?: "").also {
                if (e !is BadRequest && e.status == null) providers[pid]?.newConnection() },      // it may be the connection that is dead
                if (e !is BadRequest && (e.status == null || e.status in setOf(408, 425) || e.status >= 500)) 0.0 else null)
        }
    }

    /** Known price per 1M tokens, 0 for free and local models, null where nobody knows. */
    private fun prices(info: ModelInfo, servedBy: String? = null): Pair<Double?, Double?> {
        val p = cfg.providers[info.provider] ?: emptyMap()
        if (info.free || truthy(p["local"]) || p["billing"] == "free" || info.provider == "fake") return 0.0 to 0.0
        return info.priceFor(servedBy)
    }

    /** The most this call could cost; refuses it (before anything is sent) if that could pass a limit. */
    private fun reserve(role: String, ref: String, info: ModelInfo, texts: List<String>, images: Int, maxOut: Int): Hold {
        val (pin, pout) = prices(info)
        val est = budget.worstCase(Budget.estimateTokens(texts, if (info.vision) images else 0), maxOut, pin, pout)
        return budget.reserve(est, synchronized(usage) { usage.costUsd }, "a $role call to $ref")
    }

    /** The call failed. If it may be on the bill all the same, its estimate is counted. */
    internal fun lost(e: Throwable, info: ModelInfo, hold: Hold) {
        if (hold.usd > 0 && maybeBilled(e)) cost(ModelResponse("", info.provider, info.model), info, hold.usd, cut = true, hold = hold)
        else hold.settle(0.0)
    }

    private fun reserve(role: String, ref: String, info: ModelInfo, messages: List<Message>, maxOut: Int) =
        reserve(role, ref, info, messages.map { it.text }, messages.sumOf { it.images.size }, maxOut)

    /** Record a finished call; [est] (the worst case) is counted when nobody can say what it cost. */
    internal fun cost(resp: ModelResponse, info: ModelInfo, est: Double, cut: Boolean = false, role: String = "",
                      attempts: List<Attempt> = emptyList(), hold: Hold? = null): Double? {
        val skipped = attempts.filter { it.outcome != "ok" }.associate { it.ref to it.outcome }
        val c = synchronized(usage) {
            val known = if (cut) null to null else prices(info, resp.servedBy)
            // A reply that doesn't say how many tokens it used didn't use none.
            val (pin, pout) = if (resp.usage.costUsd == null && resp.usage.tokensIn == 0L && known.first != 0.0) null to null else known
            usage.add(resp, pin, pout, role, info.model, skipped) ?: if (est > 0) { usage.addEstimate(est); est } else null
        }
        hold?.settle(c ?: 0.0)                   // after the task's own sum went up: never too little in between
        return c
    }

    private fun allFailed(role: String, attempts: List<Attempt>): AllProvidersFailed {
        synchronized(usage) { usage.failed[role] = attempts.associate { it.ref to it.outcome } }
        return AllProvidersFailed("all models for '$role' failed (" + attempts.joinToString("; ") { "${it.ref}: ${it.outcome}" } + ")",
            attempts.mapNotNull { it.again }.minOrNull())
    }

    fun complete(role: String, messages: List<Message>, maxTokens: Int = 600, jsonMode: Boolean = false,
                 cancel: (() -> Boolean)? = null, temperature: Double = 0.2, chain: List<Pair<String, String>>? = null,
                 schema: String? = null): RoutedResponse {
        val attempts = mutableListOf<Attempt>()
        val home = home(chain ?: cfg.chain(role))
        for ((ref, info, provider) in candidates(role, chain, attempts)) {
            if (!maySend(home, ref, attempts)) continue
            val room = room(info, maxTokens, role)
            val hold = reserve(role, ref, info, messages, room)
            val req = request(info, provider, messages, room, jsonMode, temperature, schema)
            val resp = try { waiting { wait(provider, cancel, { late(it, info, hold, role) }) { provider.complete(req) } } }
                catch (e: ProviderError) { lost(e, info, hold); failed(ref, info.provider, e, attempts); continue }
            val c = cost(resp, info, hold.usd, role = role, attempts = attempts, hold = hold)
            attempts += Attempt(ref, "ok")
            return RoutedResponse(resp, info, c, attempts, info.vision && messages.any { it.images.isNotEmpty() })
        }
        throw allFailed(role, attempts)
    }

    /** Start a streamed call. Falls back to the next model on any error before the first token. [quick]: looked at until the first token;
     *  what it returns, if anything, is thrown as [Overtaken], and nobody reads this reply. */
    fun stream(role: String, messages: List<Message>, maxTokens: Int = 600, jsonMode: Boolean = false,
               cancel: (() -> Boolean)? = null, temperature: Double = 0.2, chain: List<Pair<String, String>>? = null, quick: (() -> Any?)? = null): RoutedStream {
        val attempts = mutableListOf<Attempt>()
        val bell = java.util.concurrent.Semaphore(0)
        val home = home(chain ?: cfg.chain(role))
        fun begin(c: Triple<String, ModelInfo, Provider>): RoutedStream {
            val (ref, info, provider) = c
            val room = room(info, maxTokens, role)
            val hold = reserve(role, ref, info, messages, room)
            val req = request(info, provider, messages, room, jsonMode, temperature)
            return RoutedStream(this, provider, req, info, attempts, cancel, info.vision && messages.any { it.images.isNotEmpty() }, hold, role,
                patience(provider, info, role, chain), bell).also { it.begin() }
        }

        val left = candidates(role, chain, attempts).iterator()
        val later = ArrayDeque<Triple<String, ModelInfo, Provider>>()      // not fit to be asked alongside another one
        val running = mutableListOf<RoutedStream>()
        try {
            while (true) {
                if (quick != null && running.isNotEmpty()) quick()?.let { by ->
                    running.forEach { it.letGo() }
                    running.clear()
                    throw Overtaken(by)
                }
                if (running.isEmpty()) {
                    val next = later.removeFirstOrNull() ?: (if (left.hasNext()) left.next() else throw allFailed(role, attempts))
                    if (!maySend(home, next.first, attempts)) continue
                    running += begin(next)
                }
                for (st in running.toList()) {
                    val began = try { st.began() } catch (e: ProviderError) {
                        running -= st
                        failed(st.info.ref, st.info.provider, e, attempts)
                        continue
                    }
                    if (!began) continue
                    running -= st
                    beaten(running, st, attempts)
                    attempts += Attempt(st.info.ref, "ok")
                    return st
                }
                if (running.size == 1 && tooSlow(running[0])) {
                    var one: Triple<String, ModelInfo, Provider>? = null
                    while (one == null && left.hasNext()) {
                        val c = left.next()
                        if (c.second.promptStyle == running[0].info.promptStyle && open(home, c.second.provider) == true && patience(c.third, c.second, role, chain) != null) one = c else later += c
                    }
                    if (one == null) running[0].alone = true
                    else try { one.third.newConnection(); running += begin(one).also { it.second = true } }      // it may be the connection that hangs
                    catch (e: BudgetExceeded) { later += one; running[0].alone = true }
                }
                if (cancel?.invoke() == true) throw Cancelled()
                if (running.isNotEmpty()) waiting { if (bell.tryAcquire(if (quick == null) 50L else 10L, TimeUnit.MILLISECONDS)) bell.drainPermits() }
            }
        } catch (e: Throwable) {
            running.forEach { it.close(abort = true) }
            throw e
        }
    }

    /** Is it paid by use? Not on your own computer or in a free tier. */
    fun costs(info: ModelInfo): Boolean = prices(info) != (0.0 to 0.0)

    /** Ask in the background, while another model is asked too: the answer, or what went wrong. It ends by itself; its cost is counted either way. */
    fun decideBeside(role: String, state: Any, questions: Map<String, Any?>, timeoutS: Double): java.util.concurrent.atomic.AtomicReference<Any?> {
        val got = java.util.concurrent.atomic.AtomicReference<Any?>()
        startThread("jester-beside") { got.set(try { decide(role, state, questions, timeoutS = timeoutS) } catch (e: Exception) { e }) }
        return got
    }

    /** Nothing yet after this long: ask the next model as well, and take whichever begins first. Null: never. */
    @Volatile var secondS: Double? = if (cfg.planner["second_model"] as? Boolean ?: true) 2.5 else null
    private var noGain = 0                              // second models in a row that were no quicker: it is the connection, so wait longer

    /** Time to ask a second model as well? Not for one on your computer or one that thinks first, and later where that never helps. */
    private fun tooSlow(st: RoutedStream): Boolean {
        val s = secondS
        if (s == null || st.patienceS == null || st.alone) return false
        return st.waitedS() > s * (1 shl minOf(synchronized(this) { noGain }, 2)) * (if (st.info.provider == "openrouter") 1 else 3)
    }

    private fun beaten(others: List<RoutedStream>, winner: RoutedStream, attempts: MutableList<Attempt>) {
        for (st in others) {
            st.leave()                                  // what it may have cost is counted
            attempts += Attempt(st.info.ref, "slow to begin; another model was quicker")
            if (winner.second && !st.second) synchronized(this) { silent[st.info.ref] = clock() + 120.0 }
        }
        synchronized(this) { noGain = if (winner.second) 0 else noGain + (if (others.isEmpty()) 0 else 1) }
    }

    /** Every model of the role left you waiting a moment ago. */
    fun resting(role: String): Boolean = synchronized(this) { cfg.chain(role).all { (p, m) -> (silent["$p:$m"] ?: 0.0) > clock() } }

    /** Ask the role's decision models (OpenRouter Decisions API) in order. [state] is text, or a list of text and image
     *  parts; images are left out for a model that can't see. A chat model in the chain gets the same questions as a prompt
     *  and answers in JSON (its confidence is then its own estimate). */
    fun decide(role: String, state: Any, questions: Map<String, Any?>, cancel: (() -> Boolean)? = null,
               chain: List<Pair<String, String>>? = null, timeoutS: Double = 15.0): RoutedDecision {
        val attempts = mutableListOf<Attempt>()
        val hasImages = state is List<*> && state.any { it is Map<*, *> }
        val home = home(chain ?: cfg.chain(role))
        for ((ref, info, provider) in candidates(role, chain, attempts)) {
            if (!maySend(home, ref, attempts, ask = false)) continue       // a pick isn't worth a question: the planner does it
            val sent: Any = if (hasImages && !info.vision) (state as List<*>).filterIsInstance<String>().joinToString("\n") else state
            val parts = sent as? List<*> ?: listOf(sent)
            val typed = info.decisions || info.provider == "fake"
            val hold = reserve(role, ref, info, parts.filterIsInstance<String>() + Json.write(questions), parts.count { it is Map<*, *> }, if (typed) 64 else 200)
            val d = try {
                waiting { wait(provider, cancel, { it.let { d -> late(ModelResponse("", d.provider, d.model, d.usage), info, hold, role) } }) {
                    if (typed) provider.decide(info.model, sent, questions, timeoutS) else chatDecide(info, provider, sent, questions, timeoutS) } }
            } catch (e: ProviderError) {
                lost(e, info, hold); failed(ref, info.provider, e, attempts)
                if (e.status == null && e !is BadRequest) synchronized(this) { silent[ref] = clock() + 120.0 }   // no answer in time: not every step waits for it again
                continue
            }
            val c = cost(ModelResponse("", d.provider, d.model, d.usage, d.latencyMs, d.servedBy), info, hold.usd, role = role, attempts = attempts, hold = hold)
            attempts += Attempt(ref, "ok")
            return RoutedDecision(d, info, c, attempts, hasImages && info.vision)
        }
        throw allFailed(role, attempts)
    }

    private fun chatDecide(info: ModelInfo, provider: Provider, state: Any, questions: Map<String, Any?>, timeoutS: Double): Decision {
        val q = request(info, provider, Decisions.prompt(state, questions), 200, true, 0.0)
        val r = provider.complete(ModelRequest(q.messages, q.model, q.maxTokens, q.temperature, q.jsonMode, timeoutS, q.routing, q.cacheControl, q.extraBody))
        return Decision(Decisions.read(r.text, questions), r.provider, r.model, r.usage, r.latencyMs, r.servedBy)
    }

    /** You pressed Stop while it was running: its reply is thrown away, but not its cost. */
    private fun late(r: ModelResponse, info: ModelInfo, hold: Hold, role: String) {
        cost(ModelResponse("", r.provider, r.model, r.usage), info, hold.usd, role = role, hold = hold)
    }

    /** Run a call so that Stop ends the waiting at once. One that was cut off keeps what was set aside for it, unless its reply
     *  still arrives and tells the real cost. */
    private fun <T : Any> wait(provider: Provider, cancel: (() -> Boolean)?, late: (T) -> Unit, body: () -> T): T {
        if (cancel == null) return body()
        val left = java.util.concurrent.atomic.AtomicBoolean()
        val fut = pool.submit<T> { body().also { if (left.get()) late(it) } }
        while (true) {
            try {
                return fut.get(100, TimeUnit.MILLISECONDS)
            } catch (e: TimeoutException) {
                if (cancel()) { left.set(true); provider.cancel(); throw Cancelled() }
            } catch (e: ExecutionException) {
                val c = e.cause
                if (c is ProviderError) throw c
                throw ProviderError("${provider.id}: ${c?.javaClass?.simpleName}: ${c?.message}", provider.id)
            }
        }
    }

    internal fun startThread(name: String, body: () -> Unit) { pool.submit(body) }

    fun close() { pool.shutdownNow() }

    companion object {
        fun stripImages(messages: List<Message>): List<Message> = messages.map { m ->
            if (m.images.isEmpty()) m
            else Message(m.role, m.text + "\n(Screenshot omitted: this model cannot see images. Use the element list.)")
        }
    }
}

/** Another answer was there before this reply began. */
class Overtaken(val by: Any) : Exception("another answer was quicker")

/** Iterate to get text deltas. After the iteration ends, [response] and [costUsd] are set. */
class RoutedStream internal constructor(
    private val router: Router, val provider: Provider, val req: ModelRequest, val info: ModelInfo,
    val attempts: MutableList<Attempt>, private val cancel: (() -> Boolean)?, val sentImages: Boolean,
    private val hold: Hold = Hold(), private val role: String = "", internal val patienceS: Double? = null,
    private val bell: java.util.concurrent.Semaphore = java.util.concurrent.Semaphore(0),
) : Iterable<String> {
    internal var second = false; internal var alone = false     // asked because another was slow; there is no other to ask
    @Volatile var response: ModelResponse? = null; private set
    var costUsd: Double? = null; private set
    var ttftMs: Double? = null; private set
    private val q = LinkedBlockingQueue<Pair<String, Any?>>()
    @Volatile private var closed = false
    @Volatile private var detached = false
    private val lock = Object()
    private var first: String? = null
    private var t0 = 0L
    private val done = java.util.concurrent.CountDownLatch(1)

    private fun produce() {
        try {
            val resp = provider.stream(req) { delta ->
                if (closed) throw Cancelled()
                if (!detached) { q.put("delta" to delta); bell.release() }
            }
            synchronized(lock) {
                if (detached && response == null) finish(resp) else q.put("done" to resp)
            }
        } catch (e: Cancelled) {
            synchronized(lock) {
                if (response == null) {
                    // Cut off mid-reply: tokens may still be billed, so count the worst case instead of dropping it.
                    val r = ModelResponse("", provider.id, req.model)
                    costUsd = router.cost(r, info, hold.usd, cut = true, role = role, attempts = attempts, hold = hold)
                    response = r
                }
            }
        } catch (e: Throwable) {
            router.lost(e, info, hold)
            q.put("error" to e)
        } finally {
            bell.release()
            done.countDown()
        }
    }

    private fun giveUp(): Nothing {
        leave()
        provider.newConnection()
        router.wasSilent(info.ref)
        throw ProviderError("${provider.id}: no answer for ${Math.round(patienceS!!)} s", provider.id)
    }

    /** Stop this one; other calls to the same provider go on. */
    internal fun leave() { closed = true; req.abort?.invoke() }

    private fun take(): Pair<String, Any?> = router.waiting(::next)

    private fun next(): Pair<String, Any?> {
        val began = System.nanoTime()
        while (true) {
            if (patienceS != null && (System.nanoTime() - began) / 1e9 > patienceS && q.isEmpty()) {
                giveUp()
            }
            if (cancel?.invoke() == true) { close(abort = true); throw Cancelled() }
            q.poll(100, TimeUnit.MILLISECONDS)?.let { return it }
        }
    }

    private fun raise(v: Any?): Nothing {
        if (v is ProviderError) throw v
        val t = v as Throwable
        throw ProviderError("${provider.id}: ${t.javaClass.simpleName}: ${t.message}", provider.id)
    }

    internal fun begin() {
        t0 = System.nanoTime()
        router.startThread("jester-stream") { produce() }
    }

    internal fun waitedS() = (System.nanoTime() - t0) / 1e9

    /** Has the reply begun? Throws what went wrong, also when it has said nothing for too long. Doesn't wait. */
    internal fun began(): Boolean {
        val (kind, v) = q.poll() ?: run { if (patienceS != null && waitedS() > patienceS) giveUp(); return false }
        if (kind == "error") raise(v)
        ttftMs = waitedS() * 1000
        router.answered(waitedS())
        if (kind == "done") synchronized(lock) { finish(v as ModelResponse) } else first = v as String
        return true
    }

    override fun iterator(): Iterator<String> = iterator {
        first?.let { first = null; yield(it) }
        while (response == null && !closed) {
            val (kind, v) = take()
            when (kind) {
                "delta" -> yield(v as String)
                "done" -> synchronized(lock) { if (response == null) finish(v as ModelResponse) }
                else -> raise(v)
            }
        }
    }

    private fun finish(resp: ModelResponse) {
        if (resp.latencyMs == 0.0) resp.latencyMs = (System.nanoTime() - t0) / 1e6
        if (resp.ttftMs == null) resp.ttftMs = ttftMs
        response = resp
        costUsd = router.cost(resp, info, hold.usd, role = role, attempts = attempts, hold = hold)
    }

    /** Nobody reads this reply, but it may finish by itself: only then is it known what it cost. */
    internal fun letGo() = synchronized(lock) {
        detached = true
        while (response == null) { val (kind, v) = q.poll() ?: break; if (kind == "done") finish(v as ModelResponse) }
    }

    /**
     * The caller has what it needs. abort=false lets the rest of the reply arrive in the background (up to
     * [waitS]) so its tokens and cost are counted; abort=true (Stop pressed) stops reading at once.
     */
    fun close(abort: Boolean = false, waitS: Double = 1.0) {
        if (abort) { closed = true; provider.cancel(); return }
        synchronized(lock) {
            if (response != null) return
            detached = true
            while (true) {
                val (kind, v) = q.poll() ?: break
                if (kind == "done") { finish(v as ModelResponse); return }
            }
        }
        done.await((waitS * 1000).toLong(), TimeUnit.MILLISECONDS)
        if (response == null) { closed = true; provider.cancel() }
    }
}

/** A decision request's typed questions for a chat model, and its JSON as typed answers. Same words as jester_core's router.py. */
object Decisions {
    fun prompt(state: Any, questions: Map<String, Any?>): List<Message> {
        val parts = state as? List<*> ?: listOf(state)
        val images = parts.mapNotNull { p ->
            val url = p.asMap()?.map("image_url")?.str("url") ?: return@mapNotNull null
            if (!url.startsWith("data:") || ";base64," !in url) null
            else ModelImage(url.substringAfter(";base64,"), url.substringBefore(";base64,").removePrefix("data:"))
        }
        val asked = questions.map { (key, q0) ->
            val q = q0.asMap()!!
            if (q["type"] == "choice") "\"$key\": ${q["instructions"]}\n" + q.map("criteria").entries.joinToString("\n") { (k, v) -> "  $k: $v" } +
                "\n  Answer: {\"choice\": one of the keys above, \"confidence\": 0 to 1}"
            else "\"$key\": ${q["instructions"]}\n  Answer: {\"probability\": 0 to 1 that it is true}"
        }
        return listOf(Message("system", "You answer questions about a screen. Reply with one JSON object and nothing else, with these keys:\n\n" +
            asked.joinToString("\n\n") + "\n\nBe honest about confidence: below 0.6 when you are not sure."),
            Message("user", parts.filterIsInstance<String>().joinToString("\n\n"), images))
    }

    /** Anything malformed is left out, which reads as "not answered". */
    fun read(text: String, questions: Map<String, Any?>): Map<String, Any?> {
        val (from, to) = text.indexOf('{') to text.lastIndexOf('}')
        val doc = (if (from in 0 until to) Json.parseOrNull(text.substring(from, to + 1)) else null).asMap() ?: return emptyMap()
        val out = LinkedHashMap<String, Any?>()
        for ((key, q0) in questions) {
            val q = q0.asMap() ?: continue
            val a = doc[key].asMap() ?: continue
            val choice = q["type"] == "choice"
            val n = a.num(if (choice) "confidence" else "probability")?.takeIf { it in 0.0..1.0 } ?: continue
            if (!choice) out[key] = mapOf("type" to "noul", "noul" to n)
            else if (a["choice"] in q.map("criteria").keys) out[key] = mapOf("type" to "choice", "choice" to a["choice"], "confidence" to n)
        }
        return out
    }
}
