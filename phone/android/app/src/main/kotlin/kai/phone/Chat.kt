package kai.phone

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.interaction.DragInteraction
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val Body = Color(0xFFDCE0E5)
private val BodyBold = Color(0xFFF2F4F6)
private val UserBubble = Color(0xFF1C2B27)

private fun AnnotatedString.Builder.addInlines(ins: List<MdInline>, bold: Boolean, italic: Boolean) {
    for (x in ins) when (x) {
        is MdInline.Text -> withStyle(SpanStyle(
            fontWeight = if (bold) FontWeight.SemiBold else null,
            fontStyle = if (italic) FontStyle.Italic else null,
            color = if (bold) BodyBold else Color.Unspecified)) { append(x.text) }
        is MdInline.Bold -> addInlines(x.children, true, italic)
        is MdInline.Italic -> addInlines(x.children, bold, true)
        is MdInline.Code -> withStyle(SpanStyle(fontFamily = FontFamily.Monospace, fontSize = 14.sp,
            background = Night.Raised, color = BodyBold)) { append(x.text) }
    }
}

private fun annotate(ins: List<MdInline>): AnnotatedString = buildAnnotatedString { addInlines(ins, false, false) }

private val BodyStyle = TextStyle(fontSize = 16.sp, lineHeight = 24.sp, color = Body)
private val MonoStyle = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 13.sp, lineHeight = 18.sp, color = Body)

/** A small tappable text target (48dp). */
@Composable
private fun GlyphButton(glyph: String, description: String, color: Color = Night.TextDim,
                        fill: Color? = null, enabled: Boolean = true, onClick: () -> Unit) {
    Box(Modifier.size(48.dp).alpha(if (enabled) 1f else 0.4f).semantics { contentDescription = description }
        .clickable(enabled = enabled, role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center) {
        Box(Modifier.size(40.dp).let { if (fill != null) it.background(fill, CircleShape) else it.border(1.dp, Night.Line, CircleShape) },
            contentAlignment = Alignment.Center) {
            Text(glyph, color = color, fontSize = 18.sp, textAlign = TextAlign.Center)
        }
    }
}

@Composable
private fun TopBar(label: String, readOnly: Boolean, status: ChatStatus, onBack: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(end = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(48.dp).semantics { contentDescription = "Back" }
            .clickable(role = Role.Button, onClick = onBack), contentAlignment = Alignment.Center) {
            Text("←", color = Night.Text, fontSize = 24.sp)
        }
        Text(label, color = BodyBold, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, maxLines = 1,
            overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(end = 8.dp))
        if (readOnly) Text("read-only", color = Night.TextDim, fontSize = 12.sp, modifier = Modifier.padding(end = 8.dp))
        val chip = ChatLogic.chipText(status)
        if (chip.isNotEmpty()) {
            val c = when (status.state) { "working" -> Night.Accent; "waiting" -> Night.Warn; else -> Night.TextDim }
            Row(Modifier.widthIn(max = 190.dp).background(c.copy(alpha = 0.14f), RoundedCornerShape(50))
                .padding(horizontal = 10.dp, vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(8.dp).background(c, CircleShape))
                Text(chip, color = c, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(start = 6.dp))
            }
        }
    }
}

@Composable
private fun CodeBox(label: String, text: String) {
    Column(Modifier.fillMaxWidth().background(Night.Raised, RoundedCornerShape(10.dp)).padding(10.dp)) {
        if (label.isNotEmpty()) Text(label, color = Night.TextDim, fontSize = 11.sp, modifier = Modifier.padding(bottom = 4.dp))
        Text(text, style = MonoStyle, softWrap = false, modifier = Modifier.horizontalScroll(rememberScrollState()))
    }
}

@Composable
private fun Blocks(blocks: List<MdBlock>, gap: Int = 10) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(gap.dp)) {
        for (b in blocks) when (b) {
            is MdBlock.Heading -> Text(annotate(b.inlines), color = BodyBold, fontWeight = FontWeight.SemiBold,
                fontSize = when (b.level) { 1 -> 20.sp; 2 -> 18.sp; else -> 16.sp },
                lineHeight = when (b.level) { 1 -> 28.sp; 2 -> 25.sp; else -> 24.sp })
            is MdBlock.Paragraph -> Text(annotate(b.inlines), style = BodyStyle)
            is MdBlock.CodeBlock -> CodeBox(b.lang, b.text)
            is MdBlock.Table -> {
                fun clean(s: String) = s.replace("**", "").replace("`", "")
                CodeBox("table", Markdown.tableText(MdBlock.Table(b.header.map(::clean), b.rows.map { r -> r.map(::clean) })))
            }
            is MdBlock.ListBlock -> Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                b.items.forEachIndexed { idx, item ->
                    Row(Modifier.fillMaxWidth()) {
                        Text(if (b.ordered) "${b.start + idx}." else "•", style = BodyStyle, color = Night.TextDim,
                            modifier = Modifier.widthIn(min = 24.dp).padding(end = 6.dp))
                        Box(Modifier.weight(1f)) { Blocks(item, 4) }
                    }
                }
            }
        }
    }
}

@Composable
private fun QuietLine(text: String) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(5.dp).background(Night.TextDim, CircleShape))
        Text(text, color = Night.TextDim, fontSize = 13.sp, modifier = Modifier.padding(start = 8.dp))
    }
}

@Composable
private fun ItemView(item: ChatItem) {
    when (item) {
        is ChatItem.User -> BoxWithConstraints(Modifier.fillMaxWidth()) {
            Text(item.text, style = BodyStyle, color = BodyBold,
                modifier = Modifier.align(Alignment.CenterEnd).widthIn(max = maxWidth * 0.85f)
                    .background(UserBubble, RoundedCornerShape(18.dp)).padding(12.dp))
        }
        is ChatItem.Assistant -> Blocks(item.blocks)
        is ChatItem.Tools -> QuietLine(ChatLogic.toolLabel(item.names))
        is ChatItem.Note -> QuietLine(item.text)
        is ChatItem.Screen -> Text(item.lines.joinToString("\n"), style = MonoStyle,
            modifier = Modifier.fillMaxWidth().background(Night.Raised, RoundedCornerShape(10.dp)).padding(10.dp))
    }
}

@Composable
private fun MessageList(items: List<ChatItem>, modifier: Modifier) {
    val listState = rememberLazyListState()
    var follow by remember { mutableStateOf(true) }
    // Chat layout: reversed, so index 0 is the newest item and sits at the bottom. The list opens
    // at the newest text with no scroll call. "Toward newer" is scrolling backward.
    val newestFirst = remember(items) { items.asReversed() }
    // Only a finger drag decides. Our own scrolling must never turn follow off.
    LaunchedEffect(listState) {
        listState.interactionSource.interactions.collect { i ->
            if (i is DragInteraction.Stop || i is DragInteraction.Cancel) follow = !listState.canScrollBackward
        }
    }
    val newestId = items.lastOrNull()?.id
    LaunchedEffect(newestId, follow) {
        if (follow && newestId != null) listState.scrollToItem(0)
    }
    Column(modifier) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (items.isEmpty()) Text("No messages yet", color = Night.TextDim, fontSize = 14.sp, modifier = Modifier.align(Alignment.Center))
            LazyColumn(Modifier.fillMaxSize(), state = listState, reverseLayout = true,
                verticalArrangement = Arrangement.spacedBy(12.dp, Alignment.Bottom),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp, vertical = 12.dp)) {
                items(newestFirst, key = { it.id }) { ItemView(it) }
            }
        }
        // A slim strip under the list, not a button over it: it never hides text.
        if (ScrollFollow.showJump(follow, listState.canScrollBackward)) {
            Box(Modifier.fillMaxWidth().heightIn(min = 44.dp).background(Night.Raised)
                .clickable(role = Role.Button) { follow = true }, contentAlignment = Alignment.Center) {
                Text("Latest ↓", color = Night.Accent, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

@Composable
private fun ActionBar(view: ChatView, mode: ActionMode, onOption: (String) -> Unit) {
    Column(Modifier.fillMaxWidth().heightIn(max = 260.dp).verticalScroll(rememberScrollState())
        .padding(horizontal = 16.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (mode == ActionMode.PROMPT) {
            val p = view.prompt!!
            if (p.question.isNotEmpty()) Text(p.question, color = Night.TextDim, fontSize = 13.sp)
            for (o in p.options) {
                OutlinedButton(onClick = { onOption(o.key) }, enabled = o.tappable,
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(if (o.selected) 2.dp else 1.dp, if (o.selected) Night.Accent else Night.Line),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = Body, disabledContentColor = Night.TextDim)) {
                    Text(if (o.tappable) "${o.key}  ${o.label}" else "${o.key}  ${o.label}  (use ⋯)",
                        fontSize = 15.sp, modifier = Modifier.fillMaxWidth())
                }
            }
        } else {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (k in listOf("1", "2", "3", "Esc")) {
                    OutlinedButton(onClick = { onOption(k) }, modifier = Modifier.weight(1f).heightIn(min = 48.dp),
                        shape = RoundedCornerShape(12.dp), border = BorderStroke(1.dp, Night.Line),
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 4.dp),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = Body)) { Text(k, fontSize = 15.sp) }
                }
            }
        }
    }
}

@Composable
private fun MorePanel(onShortcut: (String) -> Unit, onClose: () -> Unit) {
    Column(Modifier.fillMaxWidth().heightIn(max = 280.dp).verticalScroll(rememberScrollState())
        .padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        for (row in PhoneKeys.ALL.chunked(3)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (k in row) {
                    val stop = k.name == "ctrl_c"
                    OutlinedButton(onClick = { onShortcut(k.name); onClose() },
                        modifier = Modifier.weight(1f).heightIn(min = 48.dp), shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, if (stop) Night.Warn else Night.Line),
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 4.dp),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = if (stop) Night.Warn else Body)) {
                        Text(if (stop) "Stop" else k.label, fontSize = 13.sp, textAlign = TextAlign.Center)
                    }
                }
                repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
    }
}

@Composable
fun ChatScreen(
    view: ChatView, readOnly: Boolean, label: String,
    input: String, onInput: (String) -> Unit,
    listening: Boolean, notes: String,
    onSend: () -> Unit, onMic: () -> Unit, onOption: (String) -> Unit,
    onShortcut: (String) -> Unit, onBack: () -> Unit,
    notesError: Boolean = false,
) {
    var more by remember { mutableStateOf(false) }
    val mode = ChatLogic.actionMode(view, readOnly)
    val working = view.status.state == "working"
    Column(Modifier.fillMaxSize().background(Night.Background).systemBarsPadding().imePadding()) {
        TopBar(label, readOnly, view.status, onBack)
        MessageList(view.items, Modifier.weight(1f).fillMaxWidth())
        if (!readOnly) {
            if (mode != ActionMode.NONE) {
                Box(Modifier.fillMaxWidth().height1(Night.Line))
                ActionBar(view, mode, onOption)
            }
            if (more) {
                Box(Modifier.fillMaxWidth().height1(Night.Line))
                MorePanel(onShortcut) { more = false }
            }
            if (notes.isNotEmpty()) Text(notes, color = if (notesError) Night.Warn else Night.TextDim, fontSize = 12.sp,
                maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = 16.dp, vertical = 2.dp))
            Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 6.dp), verticalAlignment = Alignment.Bottom) {
                GlyphButton("⋯", if (more) "Close more keys" else "More keys", color = if (more) Night.Accent else Night.TextDim) { more = !more }
                BasicTextField(input, onInput, modifier = Modifier.weight(1f).padding(horizontal = 4.dp),
                    textStyle = BodyStyle.copy(color = BodyBold), cursorBrush = SolidColor(Night.Accent),
                    minLines = 1, maxLines = 5,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { if (input.isNotBlank()) onSend() }),
                    decorationBox = { inner ->
                        Box(Modifier.fillMaxWidth().heightIn(min = 48.dp).background(Night.Raised, RoundedCornerShape(24.dp))
                            .border(1.dp, Night.Line, RoundedCornerShape(24.dp)).padding(horizontal = 16.dp, vertical = 10.dp),
                            contentAlignment = Alignment.CenterStart) {
                            if (input.isEmpty()) Text("Message Claude", color = Night.TextDim, fontSize = 16.sp)
                            inner()
                        }
                    })
                GlyphButton(if (listening) "■" else "🎤", if (listening) "Stop listening" else "Speak",
                    color = if (listening) Night.Background else Night.TextDim,
                    fill = if (listening) Night.Warn else null, onClick = onMic)
                if (working && input.isBlank()) GlyphButton("■", "Stop Claude", color = Night.TextDim) { onShortcut("ctrl_c") }
                else GlyphButton("↑", "Send", color = Night.Background, fill = Night.Accent, enabled = input.isNotBlank(),
                    onClick = onSend)
            }
        }
    }
}

private fun Modifier.height1(c: Color): Modifier = this.heightIn(min = 1.dp, max = 1.dp).background(c)
