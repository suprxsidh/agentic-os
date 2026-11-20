package kai.phone

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import java.util.concurrent.ConcurrentHashMap

/** UI state for the Sessions tab. MainActivity owns one and fills it from replies. */
class SessionsModel {
    var rows by mutableStateOf(listOf<SessionMessages.Row>())
    var listNote by mutableStateOf("")
    var openPane by mutableStateOf<Int?>(null)
    var openLabel by mutableStateOf("")
    var lines by mutableStateOf(listOf<String>())
    var tailNote by mutableStateOf("")
    var sayNote by mutableStateOf("")
    var sayFailed by mutableStateOf(false)
    var replyText by mutableStateOf("")
    /** seq of a request we sent -> kind ("sessions", "tail", "say"). The Mac echoes the seq as `ack`. */
    val pending = ConcurrentHashMap<Long, String>()

    fun open(row: SessionMessages.Row) {
        lines = emptyList(); tailNote = ""; sayNote = ""; replyText = ""
        openLabel = row.folder.ifEmpty { row.title }
        openPane = row.pane
    }
    fun close() { openPane = null }
}

@Composable
fun SessionsListScreen(m: SessionsModel, onRefresh: () -> Unit, onBack: () -> Unit) {
    BackHandler { onBack() }
    LaunchedEffect(Unit) { onRefresh() }
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Text("Sessions", style = MaterialTheme.typography.headlineSmall)
        Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onRefresh) { Text("Refresh") }
            OutlinedButton(onClick = onBack) { Text("Back") }
        }
        if (m.listNote.isNotEmpty()) Text(m.listNote)
        LazyColumn {
            itemsIndexed(m.rows) { _, r ->
                Column(Modifier.fillMaxWidth().clickable { m.open(r) }.padding(vertical = 8.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(r.folder.ifEmpty { r.title }, style = MaterialTheme.typography.titleMedium)
                        Text(r.state, color = if (r.state == "waiting") MaterialTheme.colorScheme.error
                                              else MaterialTheme.colorScheme.primary)
                        if (r.isWork) Text("work", color = MaterialTheme.colorScheme.tertiary,
                            style = MaterialTheme.typography.labelLarge)
                    }
                    Text(r.last, maxLines = 2, overflow = TextOverflow.Ellipsis,
                        fontFamily = FontFamily.Monospace, fontSize = 12.sp)
                }
                HorizontalDivider()
            }
        }
    }
}

@Composable
fun SessionDetailScreen(
    m: SessionsModel, listening: Boolean, partial: String, voiceNote: String,
    onPoll: (Int) -> Unit, onSendText: () -> Unit, onKey: (String) -> Unit, onMic: () -> Unit, onBack: () -> Unit,
) {
    val pane = m.openPane ?: return
    BackHandler { onBack() }
    // Runs only while this screen is composed: cancelled on leave.
    LaunchedEffect(pane) { while (true) { onPoll(pane); delay(3000) } }
    val listState = rememberLazyListState()
    LaunchedEffect(m.lines) { if (m.lines.isNotEmpty()) listState.scrollToItem(m.lines.lastIndex) }
    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onBack) { Text("Back") }
            Text(m.openLabel, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp))
        }
        if (m.tailNote.isNotEmpty()) Text(m.tailNote, color = MaterialTheme.colorScheme.error)
        LazyColumn(Modifier.weight(1f).fillMaxWidth().padding(vertical = 4.dp), state = listState) {
            itemsIndexed(m.lines) { _, l -> Text(l, fontFamily = FontFamily.Monospace, fontSize = 11.sp, lineHeight = 14.sp) }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            for (k in SessionMessages.KEYS) {
                OutlinedButton(onClick = { onKey(k) }, modifier = Modifier.weight(1f),
                    contentPadding = ButtonDefaults.TextButtonContentPadding) { Text(k, maxLines = 1) }
            }
        }
        if (m.sayNote.isNotEmpty()) Text(m.sayNote,
            color = if (m.sayFailed) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
        if (listening) Text(if (partial.isEmpty()) "Listening..." else partial)
        if (voiceNote.isNotEmpty()) Text(voiceNote, color = MaterialTheme.colorScheme.error)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            OutlinedTextField(m.replyText, { m.replyText = it.take(SessionMessages.MAX_TEXT_CHARS) },
                label = { Text("Reply") }, modifier = Modifier.weight(1f))
            Button(onClick = onMic, colors = if (listening) ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                                             else ButtonDefaults.buttonColors()) { Text(if (listening) "Stop" else "Mic") }
            Button(onClick = onSendText, enabled = m.replyText.isNotBlank()) { Text("Send") }
        }
    }
}
