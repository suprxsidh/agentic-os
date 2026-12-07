package kai.phone

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.offset
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.unit.IntOffset
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.flow.drop
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.lazy.items
import kai.protocol.ConfirmCard
import kai.protocol.PhoneClient

/** Everything the home screen shows. MainActivity owns the state and passes a fresh copy each time. */
data class HomeState(
    val macSeen: MacSeen,
    val now: Long,
    val card: ConfirmCard?,
    val cardWaiting: Boolean,
    val listening: Boolean,
    val partial: String,
    val level: Float,
    val onIt: Boolean,
    val voiceNote: String,
    val commandText: String,
    val lastReply: String?,
    val status: String,
    val moreCount: Int = 0,
    /** The Mac's running-work line (stage, step, minutes), or null when nothing runs. */
    val runningLine: String? = null,
)

class HomeActions(
    val onMicDown: () -> Unit,
    val onMicUp: () -> Unit,
    val onMicCancel: () -> Unit,
    val onCommandText: (String) -> Unit,
    val onSend: () -> Unit,
    val onPing: () -> Unit,
    val onTapCard: (Boolean) -> Unit,
    val onDropCard: () -> Unit,
    val onDismissCard: () -> Unit,
    val onLogs: () -> Unit,
    val onSessions: () -> Unit,
    val onMore: () -> Unit,
)

/** Home layout "Glance": top bar with the Ping dot, updates, talk button, textbox, last reply, button row. */
@Composable
fun HomeScreen(s: HomeState, a: HomeActions) {
    val scroll = rememberScrollState()
    var follow by remember { mutableStateOf(true) }
    // A finger scroll decides: at the bottom means follow new text, anywhere else means stay put.
    LaunchedEffect(scroll) {
        snapshotFlow { scroll.isScrollInProgress }.drop(1).collect { moving ->
            if (!moving) follow = ScrollFollow.followAfterScroll(scroll.value, scroll.maxValue)
        }
    }
    // A new reply (or a longer partial text) brings the bottom into view, unless he scrolled up.
    LaunchedEffect(s.lastReply, s.partial, s.status, s.voiceNote) { if (follow) scroll.animateScrollTo(scroll.maxValue) }
    Column(Modifier.fillMaxSize().systemBarsPadding().imePadding().padding(16.dp)) {
        // Everything above the textbox scrolls. The textbox and Send sit below it, above the keyboard.
        Box(Modifier.weight(1f)) {
        Column(Modifier.fillMaxSize().verticalScroll(scroll)) {
        TopBar(s, a)
        s.runningLine?.let {
            Text("Running: $it", style = MaterialTheme.typography.bodyMedium, color = Night.Accent,
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp))
        }
        Column(Modifier.fillMaxWidth().heightIn(max = 280.dp).verticalScroll(rememberScrollState())) { UpdateArea(s, a) }
        Column {
            Spacer(Modifier.height(12.dp))
            TalkButton(s, a)
            if (s.listening) {
                LinearProgressIndicator(
                    progress = { s.level },
                    modifier = Modifier.fillMaxWidth().height(6.dp).padding(top = 4.dp))
            }
            Text(if (s.listening && s.partial.isEmpty()) "Listening..." else s.partial,
                modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp))
            if (s.onIt) Text("On it", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(bottom = 4.dp))
            if (s.voiceNote.isNotEmpty()) Text(s.voiceNote, color = MaterialTheme.colorScheme.error)
            s.lastReply?.let {
                Text("Last reply", style = MaterialTheme.typography.labelMedium, color = Night.TextDim,
                    modifier = Modifier.padding(top = 12.dp))
                Text(it)
            }
            if (s.status.isNotEmpty()) Text(s.status, color = Night.TextDim, style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(top = 8.dp))
        }
        }
        if (ScrollFollow.showJump(follow, scroll.canScrollForward)) {
            val scope = rememberCoroutineScope()
            OutlinedButton(onClick = { follow = true; scope.launch { scroll.animateScrollTo(scroll.maxValue) } },
                modifier = Modifier.align(Alignment.BottomEnd)) { Text("Latest") }
        }
        }
        OutlinedTextField(s.commandText, { a.onCommandText(it.take(PhoneClient.MAX_COMMAND_CHARS)) },
            label = { Text("Or type (for example: volume 30)") },
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp), singleLine = true,
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
            keyboardActions = KeyboardActions(onSend = { if (HomeLogic.sendOnImeAction(s.commandText)) a.onSend() }))
        Button(onClick = a.onSend, enabled = s.commandText.isNotBlank(),
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) { Text("Send to Kai") }
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = a.onLogs, modifier = Modifier.weight(1f)) { Text("Logs") }
            OutlinedButton(onClick = a.onSessions, modifier = Modifier.weight(1f)) { Text("Sessions") }
            OutlinedButton(onClick = a.onMore, modifier = Modifier.weight(1f)) { Text("More") }
        }
    }
}

@Composable
private fun TopBar(s: HomeState, a: HomeActions) {
    val dot = HomeLogic.dot(s.macSeen, s.now)
    val color = when (dot) {
        MacDot.AWAKE -> Night.Accent
        MacDot.QUEUED -> Color(0xFFC9B38A)
        MacDot.ASLEEP -> Night.Warn
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween) {
        Text("Kai", style = MaterialTheme.typography.headlineSmall)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Box(Modifier.size(10.dp).clip(CircleShape).background(color))
            Text(HomeLogic.dotLabel(s.macSeen, s.now), style = MaterialTheme.typography.bodySmall)
            OutlinedButton(onClick = a.onPing) { Text("Ping") }
        }
    }
}

@Composable
private fun UpdateArea(s: HomeState, a: HomeActions) {
    val c = s.card
    if (c == null) {
        Text("No updates", color = Night.TextDim, modifier = Modifier.padding(vertical = 8.dp))
        return
    }
    val offset = remember(c.id) { Animatable(0f) }
    var widthPx by remember(c.id) { mutableStateOf(0f) }
    var dismissedAt by remember(c.id) { mutableStateOf<Long?>(null) } // set when a swipe dismisses; undo window runs from here
    val scope = rememberCoroutineScope()
    val haptic = LocalHapticFeedback.current
    // The undo window: after 5 s the dismissal is saved (the card never comes back). Undo cancels this.
    LaunchedEffect(dismissedAt) {
        if (dismissedAt != null) {
            delay(SwipeRule.UNDO_WINDOW_MS)
            if (SwipeRule.action(0f, widthPx, System.currentTimeMillis() - (dismissedAt ?: 0L)) == SwipeAction.UNDO_WINDOW_OVER) {
                a.onDismissCard()
            }
        }
    }
    if (dismissedAt != null) {
        Row(Modifier.fillMaxWidth().clip(MaterialTheme.shapes.medium).background(Night.Raised).padding(12.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Dismissed.")
            OutlinedButton(onClick = {
                dismissedAt = null
                scope.launch { offset.snapTo(0f) }
            }) { Text("Undo") }
        }
        return
    }
    Column(Modifier.fillMaxWidth()
        .offset { IntOffset(offset.value.roundToInt(), 0) }
        .onSizeChanged { widthPx = it.width.toFloat() }
        .clip(MaterialTheme.shapes.medium).background(Night.Raised)
        .pointerInput(c.id) {
            detectHorizontalDragGestures(
                onDragEnd = {
                    val act = SwipeRule.action(offset.value, widthPx, null)
                    scope.launch {
                        if (act == SwipeAction.DISMISS) {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            val dir = if (offset.value < 0f) -1f else 1f
                            offset.animateTo(dir * widthPx, tween(SwipeRule.SLIDE_MS.toInt()))
                            dismissedAt = System.currentTimeMillis()
                        } else {
                            offset.animateTo(0f, spring())
                        }
                    }
                },
                onDragCancel = { scope.launch { offset.animateTo(0f, spring()) } },
                onHorizontalDrag = { _, delta -> scope.launch { offset.snapTo(offset.value + delta) } })
        }
        .padding(12.dp)) {
        Text(c.title, style = MaterialTheme.typography.titleMedium)
        Text(c.text, modifier = Modifier.padding(vertical = 4.dp))
        if (c.hasButtons) {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(onClick = { a.onTapCard(true) }, enabled = !s.cardWaiting) { Text(c.yesLabel) }
                OutlinedButton(onClick = { a.onTapCard(false) }, enabled = !s.cardWaiting) { Text(c.noLabel) }
                c.dropLabel?.let { label ->
                    OutlinedButton(onClick = a.onDropCard, enabled = !s.cardWaiting) { Text(label) }
                }
            }
            if (s.cardWaiting) Text("Waiting for the Mac...")
        } else {
            OutlinedButton(onClick = a.onDismissCard) { Text("Dismiss") }
        }
        CardQueue.moreLabel(s.moreCount)?.let {
            Text(it, color = Night.TextDim, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 6.dp))
        }
        Text("Swipe to dismiss", color = Night.TextDim, style = MaterialTheme.typography.labelSmall)
    }
}

@Composable
private fun TalkButton(s: HomeState, a: HomeActions) {
    val bg = if (s.listening) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceVariant
    val fg = if (s.listening) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.primary
    Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        Box(Modifier.size(144.dp).clip(CircleShape).background(bg)
            .pointerInput(Unit) {
                awaitEachGesture {
                    awaitFirstDown().consume()
                    a.onMicDown()
                    // Eat the drag so the scrolling column behind the button never takes the finger.
                    // Letting go inside the button sends. Letting go outside cancels.
                    var inside = true
                    do {
                        val ev = awaitPointerEvent()
                        ev.changes.forEach { c ->
                            inside = c.position.x in 0f..size.width.toFloat() && c.position.y in 0f..size.height.toFloat()
                            c.consume()
                        }
                    } while (ev.changes.any { it.pressed })
                    if (inside) a.onMicUp() else a.onMicCancel()
                }
            }, contentAlignment = Alignment.Center) {
            Text(if (s.listening) "Listening... release to send" else "Hold to talk", color = fg,
                textAlign = TextAlign.Center, modifier = Modifier.padding(16.dp))
        }
    }
}

enum class HomeTab { HOME, LOGS, MORE }

/** More: setup details moved off the home screen. */
@Composable
fun MoreScreen(phoneFp: String, macFp: String, alertsOn: Boolean, hasTopic: Boolean,
               onAlerts: (Boolean) -> Unit, onBack: () -> Unit) {
    Column(Modifier.fillMaxSize().systemBarsPadding().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("More", style = MaterialTheme.typography.headlineSmall)
        Text("Phone fingerprint: $phoneFp")
        if (macFp.isNotEmpty()) Text("Mac fingerprint: $macFp")
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween) {
            Column(Modifier.weight(1f)) {
                Text(if (alertsOn) "Alerts on" else "Alerts off")
                if (!hasTopic) Text("No alert topic yet", color = Night.TextDim, style = MaterialTheme.typography.bodySmall)
            }
            Switch(checked = alertsOn, onCheckedChange = onAlerts)
        }
        OutlinedButton(onClick = onBack, modifier = Modifier.fillMaxWidth()) { Text("Back") }
    }
}
