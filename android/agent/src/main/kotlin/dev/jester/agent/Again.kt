package dev.jester.agent

import kotlin.math.abs

/**
 * Is what was chosen on an earlier look at the screen still there? Asked before every action: a model needs seconds to answer,
 * and you may take minutes to approve. Rules only, no model. The same as jester_core.observe.again; both run
 * spec/fixtures/again.json.
 */
object Again {
    /** These don't care what is in front. */
    private val ANYWHERE = setOf("open_app", "home", "recents", "wait", "note", "look", "done", "ask_user", "tool")
    private val KEYS = setOf("type", "hotkey")
    /** They move what is there: a place is enough. */
    private val MOVES = setOf("scroll", "swipe")
    private const val PATCH = 8              // how far around a point the picture is compared, in pixels of a screen 320 wide
    private const val PATCH_CHANGED = 0.1    // so much of it may be different: a blinking cursor is less

    val WHY = mapOf(
        "gone" to "it isn't there any more, or it can't be told which one it is now",
        "covered" to "something else lies over it now",
        "app" to "another app came to the front",
        "window" to "another window came to the front",
        "keyboard" to "the keyboard is somewhere else now",
        "picture" to "that part of the screen looks different now",
    )

    private fun name(e: Element) = e.name.ifEmpty { e.description }.lowercase().trim().replace(Regex("\\s+"), " ")
    private fun area(e: Element) = e.bounds[2] * e.bounds[3]

    /** What stands in the same row and only once on the screen: what tells one "Delete" from the next. True: plain words, false: another control. */
    private fun beside(el: Element, obs: Observation): Map<String, Boolean> {
        val seen = obs.elements.map(::name).filter { it.isNotEmpty() }.groupingBy { it }.eachCount()
        val out = LinkedHashMap<String, Boolean>()
        for (e in obs.elements) {
            val n = name(e)
            if (e.id == el.id || seen[n] != 1 || n.none { it.isLetter() } || n == name(el)) continue
            if (area(e) * 4 > obs.width.toDouble() * obs.height || abs(e.center.second - el.center.second) * 2 > maxOf(el.bounds[3], e.bounds[3])) continue
            out[n] = e.role in setOf("text", "list_item", "link") && !e.editable
        }
        return out
    }

    private fun apart(a: Element, b: Element): Double {
        val dx = a.center.first - b.center.first
        val dy = a.center.second - b.center.second
        return dx * dx + dy * dy
    }

    private fun overlap(a: Element, b: Element): Boolean {
        val (ax, ay, aw, ah) = a.bounds
        val (bx, by, bw, bh) = b.bounds
        return ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah
    }

    /**
     * Element [eid] of an earlier look, on the new screen: same role and label; of several, the one in the same row, else the
     * nearest. [strict]: null too when it can't be told which one it is. [approved]: nor when its row is about something else.
     */
    fun rematch(eid: Int, old: Observation, new: Observation, strict: Boolean = false, approved: Boolean = false): Int? {
        val el = old.element(eid) ?: return null
        if (old === new) return eid
        var same = new.elements.filter { it.role == el.role && it.label() == el.label() }
        if (same.isEmpty() && strict && el.editable && name(el).isEmpty())      // it is only known by the text in it, which changes
            same = new.elements.filter { it.role == el.role && it.editable && name(it).isEmpty() && overlap(it, el) }
        if (same.isEmpty()) return null
        val row = beside(el, old)
        val rows = same.associate { it.id to beside(it, new) }
        val best = same.minWith(compareBy({ e -> -row.keys.count { it in rows.getValue(e.id) } }, { apart(it, el) }))
        if (!strict) return best.id
        val now = rows.getValue(best.id)
        val before = old.elements.count { it.role == el.role && it.label() == el.label() }
        if (row.isNotEmpty() && row.keys.none { it in now } && (now.isNotEmpty() || before > 1 || same.size > 1)) return null
        if (row.isEmpty() && (before > 1 || same.size > 1) && (before != same.size || !overlap(best, el))) return null  // equal ones with nothing beside them, and they moved
        if (approved && row.any { (n, words) -> words && n !in now }) return null
        return best.id
    }

    /** Something you can press lies over the middle of it that wasn't there before: a banner, a dialog, a menu. */
    private fun covered(el: Element, oldEl: Element, old: Observation, new: Observation): Boolean {
        fun top(e: Element, obs: Observation) = RiskGate.hitTest(obs, e.center.first / maxOf(1, obs.width), e.center.second / maxOf(1, obs.height))
        val over = top(el, new) ?: return false
        if (over.id == el.id || !(over.clickable || over.editable)) return false
        val was = top(oldEl, old) ?: return true
        return was.id == oldEl.id || was.role != over.role || name(was) != name(over)
    }

    /** Compare a small part of the two pictures. Without pictures there is nothing to say. */
    private fun looksDifferent(old: Observation, new: Observation, fx: Double, fy: Double): Boolean {
        val a = old.image?.grey() ?: return false
        val b = new.image?.grey() ?: return false
        if (a.width != b.width || a.height != b.height) return true
        val cx = (fx * a.width).toInt()
        val cy = (fy * a.height).toInt()
        var all = 0
        var other = 0
        for (y in maxOf(0, cy - PATCH) until minOf(a.height, cy + PATCH)) for (x in maxOf(0, cx - PATCH) until minOf(a.width, cx + PATCH)) {
            val p = a.px[y * a.width + x]
            val q = b.px[y * a.width + x]
            if (p < 0 || q < 0) continue
            all++
            if (abs(p - q) >= 25) other++
        }
        return other > PATCH_CHANGED * all
    }

    /** A window title without what changes by itself: a count, a star for "not saved". */
    private fun title(t: String) = t.lowercase().replace(Regex("[^\\p{L}]+"), " ").trim()

    private fun sameBox(a: Element, b: Element): Boolean =
        a.role == b.role && name(a) == name(b) && (name(a).isNotEmpty() || overlap(a, b))

    /**
     * The action with its targets where they are on the new screen, or null and why it must not be done.
     * [approved]: you said yes to it, so what can't be told counts as changed.
     */
    fun find(action: Map<String, Any?>, old: Observation, new: Observation, approved: Boolean = false): Pair<Map<String, Any?>?, String> {
        val name = action["action"]
        if (old === new || name in ANYWHERE) return action to ""
        if (old.app.isNotEmpty() && new.app.isNotEmpty() && old.app != new.app) return null to "app"
        val out = LinkedHashMap(action)
        for (k in listOf("target", "from", "to")) {
            val t = out[k].asMap() ?: continue
            if ("describe" in t || (name in MOVES && "element" !in t)) continue
            val el = RiskGate.targetElement(old, t)
            if ("element" in t) {
                if (el == null) continue              // it never was there: said when its place is looked up
            } else if (el == null || area(el) * 4 > old.width.toDouble() * old.height || !(el.clickable || el.editable || name(el).isNotEmpty())) {
                val x = t.num("x") ?: continue
                val y = t.num("y") ?: continue
                if (looksDifferent(old, new, x, y)) return null to "picture"
                continue
            }
            val now = rematch(el.id, old, new, strict = true, approved = approved)?.let { new.element(it) } ?: return null to "gone"
            if (name !in MOVES && covered(now, el, old, new)) return null to "covered"
            if ("element" in t) out[k] = linkedMapOf("element" to now.id.toLong())
            else if (now.bounds != el.bounds) {       // the same spot on it
                val px = (t.num("x")!! * old.width - el.bounds[0]) / maxOf(1.0, el.bounds[2])
                val py = (t.num("y")!! * old.height - el.bounds[1]) / maxOf(1.0, el.bounds[3])
                out[k] = linkedMapOf("x" to pyRound((now.bounds[0] + px * now.bounds[2]) / new.width, 4),
                    "y" to pyRound((now.bounds[1] + py * now.bounds[3]) / new.height, 4))
            }
        }
        if (name in KEYS && "target" !in action) {
            if (approved && title(old.windowTitle) != title(new.windowTitle)) return null to "window"
            val had = old.focused()
            val has = new.focused()
            if (had != null && (if (has == null) approved else !sameBox(had, has))) return null to "keyboard"
        }
        return out to ""
    }
}
