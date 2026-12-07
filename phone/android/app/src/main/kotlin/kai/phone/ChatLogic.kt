package kai.phone

import com.google.gson.JsonObject

data class ChatStatus(val state: String, val note: String)

data class PromptOption(val key: String, val label: String, val selected: Boolean) {
    val tappable: Boolean get() = key == "1" || key == "2" || key == "3"
}

data class ChatPrompt(val question: String, val options: List<PromptOption>)

sealed interface ChatItem {
    val id: String   // role + text hash + repeat count
    data class User(override val id: String, val text: String) : ChatItem
    data class Assistant(override val id: String, val blocks: List<MdBlock>) : ChatItem
    data class Tools(override val id: String, val names: List<String>) : ChatItem
    data class Screen(override val id: String, val lines: List<String>) : ChatItem
    /** A quiet one-liner, for example "interrupted". */
    data class Note(override val id: String, val text: String) : ChatItem
}

enum class ActionMode { NONE, PROMPT, GENERIC_KEYS }

data class ChatView(val items: List<ChatItem>, val status: ChatStatus,
                    val prompt: ChatPrompt?, val structured: Boolean) {
    companion object { val EMPTY = ChatView(emptyList(), ChatStatus("unknown", ""), null, false) }
}

/** Pure Kotlin: turns a tail reply (or old screen lines) into chat items. */
object ChatLogic {
    private val FURNITURE = listOf(
        Regex("Auto-update failed"), Regex("background agent"), Regex("^\\W*\\w+ for \\d+[smh]"),
        Regex("※ recap"), Regex("Jump to bottom"), Regex("auto mode"), Regex("tokens"),
        Regex("^\\s*[─-╿▀-▟][\\s─-╿▀-▟]*$"), Regex("^\\s*[>❯]\\s*$"),
    )
    private val APPROVAL = Regex("(?i)do you want to|\\b1[.)]\\s*yes\\b|esc to cancel|\\(y/n\\)|\\bproceed\\?")
    private val TOOL_LINE = Regex("^\\[tool\\s+(.+?)]\\s*$")
    private val INTERRUPT = Regex("(?i)^\\[?\\s*request interrupted.*")
    private const val SCREEN_MARK = "---- screen now ----"

    private fun stripAnsi(s: String) = Ansi.parse(s).joinToString("") { it.text }

    /** Makes ids: role + text hash + how many times that pair already appeared. Stable across polls. */
    private class Ids {
        private val seen = HashMap<String, Int>()
        fun next(role: String, text: String): String {
            val k = role + "-" + Integer.toHexString(text.hashCode())
            val n = seen.merge(k, 1, Int::plus)!! - 1
            return "$k-$n"
        }
    }

    private fun str(o: JsonObject, k: String) = o.get(k)?.takeIf { it.isJsonPrimitive }?.asString ?: ""

    fun fromReply(m: JsonObject): ChatView {
        val arr = m.get("items")?.takeIf { it.isJsonArray }?.asJsonArray
        val status = parseStatus(m)
        val prompt = parsePrompt(m)
        if (arr == null) {
            val base = fromLines(SessionMessages.parseLines(m))
            val st = if (status.state != "unknown" || status.note.isNotEmpty()) status else base.status
            return base.copy(status = st, prompt = prompt)
        }
        val ids = Ids()
        val items = mutableListOf<ChatItem>()
        for (el in arr) {
            val o = el.takeIf { it.isJsonObject }?.asJsonObject ?: continue
            val role = str(o, "role")
            val text = str(o, "text")
            when (role) {
                "user" -> {
                    val t = text.trim()
                    if (t.isEmpty()) continue
                    if (INTERRUPT.matches(t.lineSequence().first().trim())) items.add(ChatItem.Note(ids.next("note", "interrupted"), "interrupted"))
                    else items.add(ChatItem.User(ids.next("user", text), text))
                }
                "tool" -> {
                    val n = text.trim()
                    if (n.isNotEmpty()) items.add(ChatItem.Tools(ids.next("tool", n), listOf(n)))
                }
                else -> if (text.isNotBlank()) items.add(ChatItem.Assistant(ids.next("assistant", text), Markdown.parse(text)))
            }
        }
        return ChatView(collapseTools(items), status, prompt, true)
    }

    private fun parseStatus(m: JsonObject): ChatStatus {
        val o = m.get("status")?.takeIf { it.isJsonObject }?.asJsonObject ?: return ChatStatus("unknown", "")
        return ChatStatus(str(o, "state").ifEmpty { "unknown" }, str(o, "note"))
    }

    private fun parsePrompt(m: JsonObject): ChatPrompt? {
        val o = m.get("prompt")?.takeIf { it.isJsonObject }?.asJsonObject ?: return null
        val arr = o.get("options")?.takeIf { it.isJsonArray }?.asJsonArray ?: return null
        val opts = arr.mapNotNull { el ->
            val p = el.takeIf { it.isJsonObject }?.asJsonObject ?: return@mapNotNull null
            val key = str(p, "key")
            if (key.isEmpty()) return@mapNotNull null
            PromptOption(key, str(p, "label"), p.get("selected")?.takeIf { it.isJsonPrimitive }?.asBoolean ?: false)
        }
        return ChatPrompt(str(o, "question"), opts)
    }

    fun fromLines(lines: List<String>): ChatView {
        val clean = lines.map { stripAnsi(it) }
        val cut = clean.indexOfFirst { it.contains(SCREEN_MARK) }
        val body = if (cut >= 0) clean.subList(0, cut) else clean
        val waiting = clean.takeLast(12).any { APPROVAL.containsMatchIn(it) }
        val ids = Ids()
        val items = mutableListOf<ChatItem>()
        var screen = mutableListOf<String>()
        fun flushScreen() {
            while (screen.isNotEmpty() && screen.first().isBlank()) screen.removeAt(0)
            while (screen.isNotEmpty() && screen.last().isBlank()) screen.removeAt(screen.lastIndex)
            if (screen.isNotEmpty()) items.add(ChatItem.Screen(ids.next("screen", screen.joinToString("\n")), screen.toList()))
            screen = mutableListOf()
        }
        for (l in body) {
            if (FURNITURE.any { it.containsMatchIn(l) }) continue
            val t = l.trimStart()
            val tool = TOOL_LINE.matchEntire(t.trim())
            when {
                t.startsWith("you:", ignoreCase = true) -> {
                    flushScreen(); val x = t.substring(4).trim(); items.add(ChatItem.User(ids.next("user", x), x))
                }
                t.startsWith("claude:", ignoreCase = true) -> {
                    flushScreen(); val x = t.substring(7).trim(); items.add(ChatItem.Assistant(ids.next("assistant", x), Markdown.parse(x)))
                }
                tool != null -> { flushScreen(); val n = tool.groupValues[1]; items.add(ChatItem.Tools(ids.next("tool", n), listOf(n))) }
                else -> screen.add(l.trimEnd())
            }
        }
        flushScreen()
        return ChatView(collapseTools(items), ChatStatus(if (waiting) "waiting" else "unknown", ""), null, false)
    }

    /** Consecutive Tools items merge into one. The merged item keeps the first id, so it stays stable. */
    fun collapseTools(items: List<ChatItem>): List<ChatItem> {
        val out = mutableListOf<ChatItem>()
        for (it in items) {
            val last = out.lastOrNull()
            if (it is ChatItem.Tools && last is ChatItem.Tools) out[out.lastIndex] = last.copy(names = last.names + it.names)
            else out.add(it)
        }
        return out
    }

    /** "ran 3 tools: Bash, Read, Edit": the count covers every run, the names are listed once each. */
    fun toolLabel(names: List<String>): String {
        val n = names.size
        val distinct = names.distinct()
        return "ran $n tool${if (n == 1) "" else "s"}" + if (distinct.isEmpty()) "" else ": " + distinct.joinToString(", ")
    }

    fun chipText(s: ChatStatus): String {
        val base = when (s.state) {
            "working" -> "working"
            "waiting" -> "waiting for you"
            "idle" -> "idle"
            else -> return ""
        }
        return if (s.note.isNotEmpty()) "$base · ${s.note}" else base
    }

    fun actionMode(v: ChatView, readOnly: Boolean): ActionMode = when {
        readOnly -> ActionMode.NONE
        v.prompt != null && v.prompt.options.isNotEmpty() -> ActionMode.PROMPT
        v.status.state == "waiting" -> ActionMode.GENERIC_KEYS
        else -> ActionMode.NONE
    }
}
