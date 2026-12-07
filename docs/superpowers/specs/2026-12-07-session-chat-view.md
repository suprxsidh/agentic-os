# Session chat view (phone)

**Decision:** the Session screen becomes a chat: message blocks, rendered markdown, one status chip, prompt buttons only when Claude asks.
The Mac adds `items`, `status`, `prompt` when the phone sends `chat: true`. Without the flag nothing changes.

An *item* is one conversation entry. A *prompt* is a choice menu at the pane bottom.

## 1. Payload

The phone adds `"chat":true` to `tail`. Old Macs ignore it.

```json
{"type":"tail_reply","ok":true,"pane_id":7,"screen_hash":"a1b2c3d4e5f6","lines":[],
 "items":[{"role":"user","text":"fix it"},{"role":"assistant","text":"**Done**"},{"role":"tool","text":"Bash"}],
 "status":{"state":"waiting","note":"running 1 agent"},
 "prompt":{"question":"Do you want to proceed?",
           "options":[{"key":"1","label":"Yes","selected":true},{"key":"2","label":"No (esc)","selected":false}]}}
```

| Case | `items` | `lines` | `status`, `prompt` from |
|---|---|---|---|
| Pane + transcript | last 40 | `[]` | screen |
| Pane, no transcript | none | screen | screen |
| Negative pane, `session` | last 40 | `[]` | transcript; no `prompt` |
| No flag | none | unchanged | none |

Mac rules:
1. Cut each item at 4000 chars, ending `\n…(cut)`.
2. Apply `_SECRET` redaction, then `phone_safe`, to all sent text.
3. While `len(json.dumps(reply)) > REPLY_MAX_CHARS`, drop the oldest item.
4. `state`: `working`, `idle`, `waiting`, `unknown`. `note` matches `(\d+) background (agent|task)`.
5. `parse_prompt` runs only when `shows_approval` is true, on `strip_escapes` of `_tail_lines(screen)`.
6. Option regex: `^[\s│┃|]*(?P<sel>[❯>])?\s*(?P<num>[1-9])[.)]\s+(?P<label>.+?)\s*[│┃|]?\s*$`.
7. Take the last run numbered from 1. Skip indented descriptions. The question is the line above option 1.

Phone fallback (`items` absent), `ChatLogic.fromLines`:
1. Strip ANSI. Drop the `---- screen now ----` line and all below it.
2. Drop furniture: `Auto-update failed`, `background agent`, `^\W*\w+ for \d+[smh]`, `※ recap`, `Jump to bottom`, `auto mode`, `tokens`, box rules, bare `>`.
3. `you: `/`claude: ` start an item; `[tool X]` is a tool item; other lines form a `Screen` item.
4. Approval text in the last 12 raw lines shows `1 2 3 Esc`.

Taps on 1-3 use `sayKey(pane, key, screenHash)`. Options 4+ show disabled, pointing to More.

## 2. Layout

```
┌──────────────────────────────────────┐
│ [←] agentic-os          (● waiting)  │
├──────────────────────────────────────┤
│                       ( fix it )     │
│ **Done.** Two changes:               │
│ ┌ code ──────────────────────────▸ ┐ │
│ · ran 3 tools: Bash, Read, Edit      │
│                         [latest ↓]   │
├──────────────────────────────────────┤
│ Do you want to proceed?              │
│ [ 1  Yes                          ]  │
├──────────────────────────────────────┤
│ [⋯] [ Message Claude...    ] [🎤][➤] │
└──────────────────────────────────────┘
```

1. Sizes: bar 56dp; name 18sp; body 16sp/24sp; code 13sp mono; tool, question 13sp; headings 20/18/16sp.
2. Bubble 85% max, 12dp padding. Code 10dp padding. Gaps 12dp, gutter 16dp. Targets 48dp+. Field 16sp, 1-5 lines.
3. While `working` with an empty field, Send becomes a quiet Stop (`ctrl_c`).
4. `⋯` opens More: all `PhoneKeys.ALL` keys in a grid.
5. Read-only: no action bar, More or input row.
6. Chip colors: working Accent, waiting Warn, idle TextDim.
7. Night palette. Tables: monospace sideways block. Keep `imePadding()`.

## 3. Build blocks

| Block | Owns only |
|---|---|
| A Mac | `claude_sessions.py`, `claude_transcripts.py` |
| B logic | new `Markdown.kt`, new `ChatLogic.kt`, `SessionMessages.kt` |
| C UI | new `Chat.kt` |
| D wiring | `SessionsScreen.kt`, `MainActivity.kt` |
| T tests | new `tests/claude_sessions/test_chat_payload.py`, `MarkdownTest.kt`, `ChatLogicTest.kt` |

1. A adds `ct.tail_items(sid, 40, 4000)`, `parse_prompt`, `screen_status`. No check changes.
2. D stores `chat: ChatView` in `SessionsModel`. A refused tap updates `screenHash`, then polls.
3. Keep uncommitted fixes. Nobody edits `Terminal.kt`, `KeyBar.kt`.

B contract:

```kotlin
sealed interface MdInline {
    data class Text(val text: String) : MdInline
    data class Bold(val children: List<MdInline>) : MdInline
    data class Italic(val children: List<MdInline>) : MdInline
    data class Code(val text: String) : MdInline
}
sealed interface MdBlock {
    data class Heading(val level: Int, val inlines: List<MdInline>) : MdBlock
    data class Paragraph(val inlines: List<MdInline>) : MdBlock
    data class CodeBlock(val lang: String, val text: String) : MdBlock
    data class ListBlock(val ordered: Boolean, val start: Int, val items: List<List<MdBlock>>) : MdBlock
    data class Table(val header: List<String>, val rows: List<List<String>>) : MdBlock
}
object Markdown {
    fun parse(text: String): List<MdBlock>   // never throws
    fun tableText(t: MdBlock.Table): String
}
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
}
enum class ActionMode { NONE, PROMPT, GENERIC_KEYS }
data class ChatView(val items: List<ChatItem>, val status: ChatStatus,
                    val prompt: ChatPrompt?, val structured: Boolean) {
    companion object { val EMPTY = ChatView(emptyList(), ChatStatus("unknown", ""), null, false) }
}
object ChatLogic {
    fun fromReply(m: JsonObject): ChatView
    fun fromLines(lines: List<String>): ChatView
    fun collapseTools(items: List<ChatItem>): List<ChatItem>
    fun toolLabel(names: List<String>): String
    fun chipText(s: ChatStatus): String
    fun actionMode(v: ChatView, readOnly: Boolean): ActionMode
}
// SessionMessages.tail(), tailSession(): add `chat: Boolean = false`
```

C exports `ChatScreen(view, readOnly, label, input, onInput, listening, notes, onSend, onMic, onOption, onShortcut, onBack)`, reusing `ScrollFollow`.

## 4. Tests (block T)

| Mac | Phone |
|---|---|
| No flag: reply unchanged | Markdown: emphasis, code, nested lists, headings, tables, unclosed fence, stray `*` |
| Boxed, unboxed, wrapped menus parse | `fromLines` drops footer and furniture |
| Reply list "1. Fix X" gives no `prompt` | Prefixes become User/Assistant items |
| Secret becomes `[redacted]` | Tool runs collapse; ids stay stable |
| 30,000-char transcript fits 20,000; negative pane has no `prompt` | `actionMode` cases, read-only gives NONE |

## 5. Screenshot plan

Device 1080x2400, density 420, scratch Claude pane. Cases:
1. Long reply with lists and code: code scrolls only inside its block.
2. Permission prompt: real labels show; tap 1 works.
3. Long unbroken line, keyboard open, font_scale 1.3 and 1.5: no page sideways scroll, input row unclipped.

Suggestions (not done): stacked-row tables; tap a tool line for its command.
