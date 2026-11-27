package kai.phone

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

/** The kind of a log line. Colour helps; the icon and the word carry the meaning. */
enum class LogKind(val icon: String, val word: String) {
    INFO("i", "info"),
    RUNNING("▶", "running"),
    WAITING("!", "waiting"),
    DONE("✓", "done"),
    FAILED("✕", "failed"),
    YOU("›", "you"),
}

object LogLogic {
    val Grey = Color(0xFF9AA0A8)
    val Blue = Color(0xFF6FA8DC)
    val Amber = Color(0xFFE0A93B)
    val Green = Color(0xFF6BBF8A)
    val Red = Color(0xFFE07070)
    val White = Color(0xFFFFFFFF)

    fun colour(k: LogKind): Color = when (k) {
        LogKind.INFO -> Grey
        LogKind.RUNNING -> Blue
        LogKind.WAITING -> Amber
        LogKind.DONE -> Green
        LogKind.FAILED -> Red
        LogKind.YOU -> White
    }

    /** Message types that wait for him, finish, or fail. No regex: plain checks on the text after "#12 ". */
    fun kind(line: String): LogKind {
        val body = line.substringAfter(" ", line)
        return when {
            body.startsWith("You: ") -> LogKind.YOU
            body.startsWith("Kai (failed): ") -> LogKind.FAILED
            body.startsWith("Kai: ") -> LogKind.DONE
            body.startsWith("build_failed") -> LogKind.FAILED
            body.startsWith("build_ready") -> LogKind.DONE
            body.startsWith("build_start") || body.startsWith("build_command") -> LogKind.WAITING
            body.startsWith("build_running") || body.startsWith("progress") -> LogKind.RUNNING
            else -> LogKind.INFO
        }
    }

    /** Text shown after the icon: the line without its "#12 " number. */
    fun text(line: String): String = line.substringAfter(" ", line)
}

/** One list, newest first. Each line has a colour, an icon and a word for its kind. */
@Composable
fun LogsScreen(lines: List<String>, onBack: () -> Unit) {
    Column(Modifier.fillMaxSize().systemBarsPadding().padding(16.dp)) {
        Text("Logs", style = MaterialTheme.typography.headlineSmall)
        LazyColumn(Modifier.weight(1f)) {
            items(lines) { line ->
                val k = LogLogic.kind(line)
                val c = LogLogic.colour(k)
                val weight = if (k == LogKind.YOU) FontWeight.Bold else FontWeight.Normal
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(k.icon, color = c, fontWeight = FontWeight.Bold)
                    Column(Modifier.weight(1f)) {
                        Text(LogLogic.text(line), color = c, fontWeight = weight)
                        Text(k.word, color = c, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
        OutlinedButton(onClick = onBack, modifier = Modifier.fillMaxWidth()) { Text("Back") }
    }
}
