package kai.phone

import com.google.gson.Gson
import com.google.gson.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ChatLogicTest {
    private val g = Gson()
    private fun obj(s: String) = g.fromJson(s, JsonObject::class.java)

    private val sep = "\u001b[2m---- screen now ----\u001b[0m"

    private fun textOf(i: ChatItem): String = when (i) {
        is ChatItem.User -> i.text
        is ChatItem.Assistant -> i.blocks.joinToString("\n") { b ->
            when (b) {
                is MdBlock.Paragraph -> inl(b.inlines)
                is MdBlock.Heading -> inl(b.inlines)
                is MdBlock.CodeBlock -> b.text
                else -> ""
            }
        }
        is ChatItem.Tools -> i.names.joinToString(" ")
        is ChatItem.Screen -> i.lines.joinToString("\n")
        is ChatItem.Note -> i.text
    }

    private fun inl(l: List<MdInline>): String = l.joinToString("") {
        when (it) {
            is MdInline.Text -> it.text
            is MdInline.Bold -> inl(it.children)
            is MdInline.Italic -> inl(it.children)
            is MdInline.Code -> it.text
        }
    }

    private fun all(v: ChatView) = v.items.joinToString("\n") { textOf(it) }

    private fun toolNames(v: ChatView) = v.items.filterIsInstance<ChatItem.Tools>().flatMap { it.names }

    // ---------- fromReply ----------

    private val reply = """{"type":"tail_reply","ok":true,"pane_id":7,"screen_hash":"a1b2c3d4e5f6","lines":[],
        "items":[{"role":"user","text":"fix it"},{"role":"tool","text":"Bash"},{"role":"tool","text":"Read"},
                 {"role":"tool","text":"Edit"},{"role":"assistant","text":"**Done**"}],
        "status":{"state":"waiting","note":"running 1 agent"},
        "prompt":{"question":"Do you want to proceed?","options":[
            {"key":"1","label":"Yes","selected":true},{"key":"2","label":"No (esc)","selected":false}]}}"""

    @Test fun fromReplyStructuredRolesMapped() {
        val v = ChatLogic.fromReply(obj(reply))
        assertTrue(v.structured)
        assertEquals(3, v.items.size)
        assertEquals("fix it", (v.items[0] as ChatItem.User).text)
        assertTrue(v.items[2] is ChatItem.Assistant)
        val blocks = (v.items[2] as ChatItem.Assistant).blocks
        val p = blocks.single() as MdBlock.Paragraph
        assertTrue(p.inlines.single() is MdInline.Bold)
    }

    @Test fun fromReplyCollapsesConsecutiveTools() {
        val v = ChatLogic.fromReply(obj(reply))
        val t = v.items[1] as ChatItem.Tools
        assertEquals(listOf("Bash", "Read", "Edit"), t.names)
        assertEquals(1, v.items.count { it is ChatItem.Tools })
    }

    @Test fun fromReplySeparatedToolsStaySeparate() {
        val v = ChatLogic.fromReply(obj("""{"items":[{"role":"tool","text":"Bash"},{"role":"assistant","text":"ok"},
            {"role":"tool","text":"Read"}]}"""))
        assertEquals(3, v.items.size)
        assertEquals(listOf("Bash"), (v.items[0] as ChatItem.Tools).names)
        assertEquals(listOf("Read"), (v.items[2] as ChatItem.Tools).names)
    }

    @Test fun fromReplyStatusAndPrompt() {
        val v = ChatLogic.fromReply(obj(reply))
        assertEquals(ChatStatus("waiting", "running 1 agent"), v.status)
        val p = v.prompt!!
        assertEquals("Do you want to proceed?", p.question)
        assertEquals(listOf(PromptOption("1", "Yes", true), PromptOption("2", "No (esc)", false)), p.options)
    }

    @Test fun fromReplyWithoutPromptOrStatus() {
        val v = ChatLogic.fromReply(obj("""{"items":[{"role":"user","text":"hi"}]}"""))
        assertEquals(null, v.prompt)
        assertEquals("unknown", v.status.state)
        assertTrue(v.structured)
    }

    @Test fun idsStableAcrossTwoParses() {
        val a = ChatLogic.fromReply(obj(reply)).items.map { it.id }
        val b = ChatLogic.fromReply(obj(reply)).items.map { it.id }
        assertEquals(a, b)
        assertEquals(a.size, a.toSet().size)
    }

    @Test fun idsUniqueForRepeatedIdenticalTexts() {
        val j = """{"items":[{"role":"user","text":"ok"},{"role":"assistant","text":"hi"},
            {"role":"user","text":"ok"},{"role":"assistant","text":"hi"},{"role":"user","text":"ok"}]}"""
        val ids = ChatLogic.fromReply(obj(j)).items.map { it.id }
        assertEquals(5, ids.toSet().size)
        assertEquals(ids, ChatLogic.fromReply(obj(j)).items.map { it.id })
    }

    @Test fun idsSurviveWindowSliding() {
        val a = ChatLogic.fromReply(obj("""{"items":[{"role":"user","text":"one"},{"role":"assistant","text":"two"}]}"""))
        val b = ChatLogic.fromReply(obj("""{"items":[{"role":"user","text":"one"},{"role":"assistant","text":"two"},
            {"role":"user","text":"three"}]}"""))
        assertEquals(a.items.map { it.id }, b.items.take(2).map { it.id })
    }

    @Test fun idDiffersByRole() {
        val v = ChatLogic.fromReply(obj("""{"items":[{"role":"user","text":"same"},{"role":"assistant","text":"same"}]}"""))
        assertNotEquals(v.items[0].id, v.items[1].id)
    }

    @Test fun fromReplyOnlyLinesFallsBackToFromLines() {
        val lines = listOf("you: hi", "claude: yo", "[tool Bash]")
        val m = obj("""{"type":"tail_reply","ok":true,"lines":["you: hi","claude: yo","[tool Bash]"]}""")
        val v = ChatLogic.fromReply(m)
        assertEquals(ChatLogic.fromLines(lines), v)
        assertFalse(v.structured)
        assertEquals(3, v.items.size)
    }

    @Test fun fromReplyEmptyItemsAndLinesDoesNotThrow() {
        val v = ChatLogic.fromReply(obj("""{"type":"tail_reply","ok":true}"""))
        assertTrue(v.items.isEmpty())
    }

    // ---------- fromLines ----------

    @Test fun fromLinesCutsScreenNowAndBelow() {
        val v = ChatLogic.fromLines(listOf("you: hi", "claude: yo", sep, "Do you want to proceed?", " ❯ 1. Yes", "Esc to cancel"))
        assertEquals(2, v.items.size)
        val s = all(v)
        assertFalse(s.contains("screen now"))
        assertFalse(s.contains("Do you want"))
        assertFalse(s.contains("Yes"))
        assertFalse(v.structured)
    }

    @Test fun fromLinesDropsFurniture() {
        val furniture = listOf(
            "Auto-update failed · Run claude doctor",
            "* Waiting for 1 background agent",
            "* Worked for 8s · done 12:34 PM",
            "※ recap: the user fixed the build",
            "Jump to bottom (click)",
            "auto mode on (shift+tab to cycle)",
            "Sonnet 5.5 [###] 7% 66k/1000k tokens",
            "──────────────────────────────",
            ">",
        )
        for (f in furniture) {
            val v = ChatLogic.fromLines(listOf("you: hello", f, "claude: world"))
            assertEquals(f, 2, v.items.size)
            assertEquals(f, "hello\nworld", all(v))
        }
    }

    @Test fun fromLinesDropsAllFurnitureAtOnce() {
        val v = ChatLogic.fromLines(listOf(
            "Auto-update failed · Run claude doctor", "claude: only this", "──────", ">", "auto mode on (shift+tab to cycle)"))
        assertEquals(1, v.items.size)
        assertTrue(v.items[0] is ChatItem.Assistant)
        assertEquals("only this", all(v))
    }

    @Test fun fromLinesPrefixesStartItems() {
        val v = ChatLogic.fromLines(listOf("you: fix it", "claude: **Done**"))
        assertEquals("fix it", (v.items[0] as ChatItem.User).text)
        val a = v.items[1] as ChatItem.Assistant
        assertTrue((a.blocks.single() as MdBlock.Paragraph).inlines.single() is MdInline.Bold)
    }

    @Test fun fromLinesToolLine() {
        val v = ChatLogic.fromLines(listOf("you: go", "[tool Bash]", "claude: ok"))
        assertEquals(listOf("Bash"), toolNames(v))
        assertTrue(v.items[1] is ChatItem.Tools)
    }

    @Test fun fromLinesConsecutiveToolsKeepAllNames() {
        val v = ChatLogic.fromLines(listOf("[tool Bash]", "[tool Read]", "[tool Edit]"))
        assertEquals(listOf("Bash", "Read", "Edit"), toolNames(v))
    }

    @Test fun fromLinesOtherLinesBecomeScreen() {
        val v = ChatLogic.fromLines(listOf("some raw output"))
        val s = v.items.single() as ChatItem.Screen
        assertEquals(listOf("some raw output"), s.lines)
    }

    @Test fun fromLinesStripsAnsi() {
        val v = ChatLogic.fromLines(listOf("\u001b[1;32myou: hi\u001b[0m", "\u001b[36mclaude: yo\u001b[0m"))
        assertEquals("hi", (v.items[0] as ChatItem.User).text)
        assertEquals("yo", all(v).lines().last())
        assertFalse(all(v).contains("\u001b"))
    }

    @Test fun fromLinesApprovalInLastLinesMeansWaiting() {
        val v = ChatLogic.fromLines(listOf("you: run it", "claude: ok", sep,
            "Do you want to proceed?", " ❯ 1. Yes", "   2. No", "Esc to cancel"))
        assertEquals("waiting", v.status.state)
        assertEquals(null, v.prompt)
        assertEquals(ActionMode.GENERIC_KEYS, ChatLogic.actionMode(v, false))
    }

    @Test fun fromLinesWithoutApprovalIsNotWaiting() {
        val v = ChatLogic.fromLines(listOf("you: hi", "claude: 1. Fix X", "2. Fix Y"))
        assertNotEquals("waiting", v.status.state)
        assertEquals(ActionMode.NONE, ChatLogic.actionMode(v, false))
    }

    @Test fun fromLinesEmptyDoesNotThrow() {
        assertTrue(ChatLogic.fromLines(emptyList()).items.isEmpty())
    }

    @Test fun fromLinesIdsStableAndUnique() {
        val lines = listOf("you: ok", "claude: hi", "you: ok", "claude: hi")
        val a = ChatLogic.fromLines(lines).items.map { it.id }
        assertEquals(4, a.toSet().size)
        assertEquals(a, ChatLogic.fromLines(lines).items.map { it.id })
    }

    // ---------- collapseTools, toolLabel, Note ----------

    @Test fun collapseToolsMergesRuns() {
        val items = listOf(
            ChatItem.User("u", "hi"),
            ChatItem.Tools("t1", listOf("Bash")),
            ChatItem.Tools("t2", listOf("Read", "Edit")),
            ChatItem.Assistant("a", emptyList()),
            ChatItem.Tools("t3", listOf("Bash")),
        )
        val out = ChatLogic.collapseTools(items)
        assertEquals(4, out.size)
        assertEquals(listOf("Bash", "Read", "Edit"), (out[1] as ChatItem.Tools).names)
        assertEquals(listOf("Bash"), (out[3] as ChatItem.Tools).names)
    }

    @Test fun collapseToolsLeavesNoteAlone() {
        val items = listOf(ChatItem.Tools("t1", listOf("Bash")), ChatItem.Note("n", "sent"), ChatItem.Tools("t2", listOf("Read")))
        val out = ChatLogic.collapseTools(items)
        assertEquals(3, out.size)
        assertEquals(ChatItem.Note("n", "sent"), out[1])
    }

    @Test fun noteHoldsIdAndText() {
        val n = ChatItem.Note("n1", "Message sent")
        assertEquals("n1", n.id)
        assertEquals("Message sent", n.text)
    }

    @Test fun toolLabelNamesTools() {
        val one = ChatLogic.toolLabel(listOf("Bash"))
        assertTrue(one.contains("Bash"))
        val three = ChatLogic.toolLabel(listOf("Bash", "Read", "Edit"))
        assertTrue(three.contains("3"))
        for (n in listOf("Bash", "Read", "Edit")) assertTrue(three.contains(n))
    }

    // ---------- chipText ----------

    @Test fun chipTextWaiting() {
        assertEquals("waiting for you", ChatLogic.chipText(ChatStatus("waiting", "")))
    }

    @Test fun chipTextAppendsNote() {
        val s = ChatLogic.chipText(ChatStatus("waiting", "running 1 agent"))
        assertTrue(s.startsWith("waiting for you"))
        assertTrue(s.contains("running 1 agent"))
    }

    @Test fun chipTextNoteOnOtherStates() {
        assertTrue(ChatLogic.chipText(ChatStatus("working", "running 2 agent")).contains("running 2 agent"))
    }

    // ---------- actionMode ----------

    private val prompt = ChatPrompt("Proceed?", listOf(PromptOption("1", "Yes", true), PromptOption("2", "No", false)))
    private fun view(state: String, p: ChatPrompt?) = ChatView(emptyList(), ChatStatus(state, ""), p, true)

    @Test fun actionModeReadOnlyIsNone() {
        assertEquals(ActionMode.NONE, ChatLogic.actionMode(view("waiting", prompt), true))
        assertEquals(ActionMode.NONE, ChatLogic.actionMode(view("waiting", null), true))
        assertEquals(ActionMode.NONE, ChatLogic.actionMode(view("idle", null), true))
    }

    @Test fun actionModePrompt() {
        assertEquals(ActionMode.PROMPT, ChatLogic.actionMode(view("waiting", prompt), false))
    }

    @Test fun actionModeWaitingWithoutPromptIsGenericKeys() {
        assertEquals(ActionMode.GENERIC_KEYS, ChatLogic.actionMode(view("waiting", null), false))
    }

    @Test fun actionModeIdleIsNone() {
        assertEquals(ActionMode.NONE, ChatLogic.actionMode(view("idle", null), false))
    }

    @Test fun emptyViewIsNone() {
        assertEquals(ActionMode.NONE, ChatLogic.actionMode(ChatView.EMPTY, false))
        assertTrue(ChatView.EMPTY.items.isEmpty())
        assertFalse(ChatView.EMPTY.structured)
    }

    // ---------- PromptOption, SessionMessages ----------

    @Test fun tappableOnlyOneToThree() {
        for (k in listOf("1", "2", "3")) assertTrue(k, PromptOption(k, "x", false).tappable)
        for (k in listOf("0", "4", "5", "9", "", "10", "a")) assertFalse(k, PromptOption(k, "x", false).tappable)
    }

    @Test fun tailChatFlag() {
        val on = SessionMessages.tail(1, chat = true)
        assertEquals(true, on["chat"])
        assertTrue(g.toJson(on).contains("\"chat\":true"))
        val off = SessionMessages.tail(1)
        assertFalse(off.containsKey("chat"))
        assertFalse(g.toJson(off).contains("chat"))
    }

    @Test fun tailSessionChatFlag() {
        assertEquals(true, SessionMessages.tailSession("abc", chat = true)["chat"])
        assertFalse(SessionMessages.tailSession("abc").containsKey("chat"))
    }
}
