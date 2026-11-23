package kai.phone

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.OffsetMapping
import androidx.compose.ui.text.input.TransformedText
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.drop

/** Classic terminal palette: black, phosphor green, off-white, dim grey. */
object Term {
    val Bg = Color(0xFF000000)
    val Fg = Color(0xFFD8D8D8)
    val Green = Color(0xFF4AF626)
    val Dim = Color(0xFF6E6E6E)
    val Font = FontFamily.Monospace
    val Style = TextStyle(fontFamily = Font, fontSize = 12.sp, lineHeight = 15.sp, color = Fg)
}

private val BOX_ONLY = Regex("^[\\s─-╿▀-▟]+$")
private val PROMPTY = Regex("^\\s*([>$#❯]|[│|]\\s*[>❯])(\\s|$)")

/** One screen line as styled text. Real ANSI codes win. A line with none gets a light touch:
 *  prompts green, rules dim, the rest off-white. */
fun styleLine(line: String): AnnotatedString {
    val runs = Ansi.parse(line)
    val hasCodes = line.indexOf('\u001B') >= 0
    return buildAnnotatedString {
        if (!hasCodes) {
            val c = when {
                line.isBlank() -> Term.Fg
                BOX_ONLY.matches(line) -> Term.Dim
                PROMPTY.containsMatchIn(line) -> Term.Green
                else -> Term.Fg
            }
            withStyle(SpanStyle(color = c)) { append(line) }
            return@buildAnnotatedString
        }
        for (r in runs) {
            var fg = r.fg?.let { Color(0xFF000000.toInt() or it) } ?: Term.Fg
            var bg = r.bg?.let { Color(0xFF000000.toInt() or it) }
            if (r.dim) fg = fg.copy(alpha = 0.55f)
            if (r.reverse) { val f = bg ?: Term.Bg; bg = fg; fg = f }
            withStyle(SpanStyle(color = fg, background = bg ?: Color.Unspecified,
                fontWeight = if (r.bold) FontWeight.Bold else null)) { append(r.text) }
        }
    }
}

/** Black screen of fixed-width lines. No wrapping: a long line scrolls sideways, as in a real terminal.
 *  Sticks to the bottom until he scrolls up; then a chip jumps back. */
@Composable
fun TerminalLog(lines: List<String>, modifier: Modifier = Modifier) {
    val listState = rememberLazyListState()
    var follow by remember { mutableStateOf(true) }
    // A finger scroll decides: at the end means follow, anywhere else means stay put.
    LaunchedEffect(listState) {
        snapshotFlow { listState.isScrollInProgress }.drop(1).collect { moving ->
            if (!moving) follow = !listState.canScrollForward
        }
    }
    LaunchedEffect(lines) { if (follow && lines.isNotEmpty()) listState.scrollToItem(lines.lastIndex) }
    Box(modifier.background(Term.Bg)) {
        Box(Modifier.fillMaxSize().horizontalScroll(rememberScrollState())) {
            LazyColumn(Modifier.padding(horizontal = 6.dp), state = listState) {
                itemsIndexed(lines) { _, l ->
                    Text(styleLine(l), style = Term.Style, softWrap = false, maxLines = 1)
                }
            }
        }
        if (!follow) {
            Text("v bottom", color = Term.Bg, style = Term.Style,
                modifier = Modifier.align(Alignment.BottomEnd).padding(8.dp)
                    .background(Term.Green, androidx.compose.foundation.shape.RoundedCornerShape(50))
                    .clickable { follow = true }.padding(horizontal = 12.dp, vertical = 6.dp))
        }
        // Keep the view on the last line when he taps the chip.
        LaunchedEffect(follow) { if (follow && lines.isNotEmpty()) listState.scrollToItem(lines.lastIndex) }
    }
}

/** Appends a block cursor to the typed text. The real caret is hidden. */
private class BlockCursor(private val on: Boolean) : VisualTransformation {
    override fun filter(text: AnnotatedString): TransformedText {
        val n = text.length
        return TransformedText(AnnotatedString(text.text + if (on) "█" else " ", text.spanStyles),
            object : OffsetMapping {
                override fun originalToTransformed(offset: Int) = offset
                override fun transformedToOriginal(offset: Int) = offset.coerceAtMost(n)
            })
    }
}

/** The input line, styled as a shell prompt: green `> `, off-white text, blinking block cursor. */
@Composable
fun PromptLine(value: String, onChange: (String) -> Unit, onSend: () -> Unit, modifier: Modifier = Modifier) {
    var blink by remember { mutableStateOf(true) }
    LaunchedEffect(Unit) { while (true) { delay(530); blink = !blink } }
    Row(modifier.fillMaxWidth().background(Term.Bg).padding(horizontal = 6.dp, vertical = 6.dp)) {
        Text("> ", style = Term.Style.copy(color = Term.Green, fontWeight = FontWeight.Bold))
        BasicTextField(value, onChange, modifier = Modifier.weight(1f),
            textStyle = Term.Style.copy(color = Term.Fg),
            cursorBrush = SolidColor(Color.Transparent),
            visualTransformation = BlockCursor(blink),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
            keyboardActions = KeyboardActions(onSend = { onSend() }))
    }
}
