package dev.jester.app

import android.accessibilityservice.AccessibilityService
import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import dev.jester.agent.Element

/**
 * Reads the accessibility tree of the windows on screen into the agent's elements. Ids are assigned in
 * reading order per observation; [nodes] keeps the live node behind each id so typing can use ACTION_SET_TEXT.
 */
class A11yTree(private val service: AccessibilityService) {
    class Snapshot(val elements: List<Element>, val nodes: Map<Int, AccessibilityNodeInfo>, val app: String, val title: String)

    fun read(maxNodes: Int = 800): Snapshot {
        val elements = mutableListOf<Element>()
        val nodes = HashMap<Int, AccessibilityNodeInfo>()
        var app = ""
        var title = ""
        val roots = mutableListOf<AccessibilityNodeInfo>()
        val windows = try { service.windows } catch (e: Exception) { emptyList<AccessibilityWindowInfo>() }
        // Application and system windows (dialogs, permission prompts), top layer first. Skip our own overlay,
        // the keyboard and split-screen dividers.
        for (w in windows.sortedByDescending { it.layer }) {
            if (w.type != AccessibilityWindowInfo.TYPE_APPLICATION && w.type != AccessibilityWindowInfo.TYPE_SYSTEM) continue
            val root = w.root ?: continue
            if (root.packageName?.toString() == service.packageName) continue
            if (w.type == AccessibilityWindowInfo.TYPE_SYSTEM && root.packageName?.toString() == "com.android.systemui" && !w.isFocused) continue
            if (app.isEmpty() && (w.isActive || w.isFocused) && w.type == AccessibilityWindowInfo.TYPE_APPLICATION) {
                app = root.packageName?.toString() ?: ""
                title = w.title?.toString() ?: ""
            }
            roots += root
        }
        if (roots.isEmpty()) service.rootInActiveWindow?.let { roots += it; app = it.packageName?.toString() ?: "" }
        if (app.isEmpty()) app = roots.firstOrNull()?.packageName?.toString() ?: ""

        val rect = Rect()
        // Every child is a question to the app on screen, and a busy app may take seconds to answer each: then a part has to do.
        val until = android.os.SystemClock.uptimeMillis() + LIMIT_MS
        fun visit(n: AccessibilityNodeInfo, depth: Int) {
            if (elements.size >= maxNodes || depth > 60 || android.os.SystemClock.uptimeMillis() > until) return
            if (!n.isVisibleToUser) return
            n.getBoundsInScreen(rect)
            val el = toElement(n, elements.size + 1, rect)
            if (el != null) { elements += el; nodes[el.id] = n }
            for (i in 0 until n.childCount) {
                if (android.os.SystemClock.uptimeMillis() > until) return
                n.getChild(i)?.let { visit(it, depth + 1) }
            }
        }
        roots.forEach { visit(it, 0) }
        return Snapshot(elements, nodes, app, title)
    }

    private fun toElement(n: AccessibilityNodeInfo, id: Int, r: Rect): Element? {
        if (r.width() < 2 || r.height() < 2) return null
        val cls = n.className?.toString() ?: ""
        val text = n.text?.toString()?.takeUnless { n.isShowingHintText } ?: ""
        val desc = n.contentDescription?.toString() ?: ""
        val hint = n.hintText?.toString() ?: ""
        val editable = n.isEditable
        val clickable = n.isClickable || n.isLongClickable || n.isCheckable
        val role = role(cls, n, editable, clickable)
        val name: String
        val value: String
        val description: String
        if (editable) {
            name = hint.ifEmpty { desc.ifEmpty { n.paneTitle?.toString() ?: "" } }
            value = if (n.isPassword) "" else text
            description = if (desc != name) desc else ""
        } else {
            var own = text.ifEmpty { desc }
            if (own.isEmpty() && clickable) own = childText(n, 80)
            name = own
            value = ""
            description = if (text.isNotEmpty() && desc.isNotEmpty() && desc != text) desc else n.tooltipText?.toString() ?: ""
        }
        // Plain containers with nothing to say and nothing to do are left out.
        if (!clickable && !editable && name.isEmpty() && description.isEmpty() && role in setOf("other", "list")) return null
        return Element(
            id = id, role = role,
            bounds = listOf(r.left.toDouble(), r.top.toDouble(), r.width().toDouble(), r.height().toDouble()),
            name = name.take(200), value = value.take(400), description = description.take(200),
            enabled = n.isEnabled, focused = n.isFocused, editable = editable, clickable = clickable,
            checked = if (n.isCheckable) n.isChecked else null, password = n.isPassword, selected = n.isSelected,
            nativeId = n.viewIdResourceName ?: "",
            filled = n.isPassword && text.isNotEmpty(),  // that there is something, never what or how long
        )
    }

    private fun childText(n: AccessibilityNodeInfo, limit: Int): String {
        val parts = mutableListOf<String>()
        fun walk(c: AccessibilityNodeInfo, depth: Int) {
            if (depth > 4 || parts.sumOf { it.length } > limit) return
            val t = (c.text ?: c.contentDescription)?.toString()?.trim()
            if (!t.isNullOrEmpty()) parts += t
            for (i in 0 until c.childCount) c.getChild(i)?.let { walk(it, depth + 1) }
        }
        for (i in 0 until n.childCount) n.getChild(i)?.let { walk(it, 0) }
        return parts.joinToString(" · ").take(limit)
    }

    companion object {
        private const val LIMIT_MS = 2000L

        fun role(cls: String, n: AccessibilityNodeInfo, editable: Boolean, clickable: Boolean): String {
            val c = cls.substringAfterLast('.')
            return when {
                editable || c.contains("EditText") || c.contains("AutoComplete") -> "text_field"
                c.contains("Switch") || c == "ToggleButton" -> "switch"
                c.contains("CheckBox") || c == "CheckedTextView" -> "checkbox"
                c.contains("RadioButton") -> "radio"
                c.contains("SeekBar") || c.contains("Slider") || n.rangeInfo != null -> "slider"
                c.contains("Spinner") -> "combo_box"
                c == "ImageButton" || c.contains("FloatingActionButton") -> "image_button"
                c.contains("Button") -> "button"
                c.contains("Tab") && clickable -> "tab"
                n.collectionItemInfo != null && clickable -> "list_item"
                c.contains("RecyclerView") || c.contains("ListView") || c.contains("ScrollView") || c.contains("GridView") -> "list"
                c.contains("WebView") -> "other"
                c.contains("Image") -> if (clickable) "image_button" else "image"
                c.contains("TextView") -> if (clickable) (if (n.isCheckable) "checkbox" else "button") else "text"
                clickable -> if (n.isCheckable) "checkbox" else "button"
                else -> "other"
            }
        }
    }
}
