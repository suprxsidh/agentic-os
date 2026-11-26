package kai.phone

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Scrollable row of Claude Code shortcut keys under the terminal. Each press ticks, then sends once:
 *  a repeat of the same key inside 300 ms is dropped. */
@Composable
fun KeyBar(onKey: (String) -> Unit) {
    val debounce = remember { KeyDebounce() }
    val haptic = LocalHapticFeedback.current
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 4.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        for (k in PhoneKeys.ALL) {
            // Stop and exit keys are red-bordered so they are never hit by habit.
            val danger = k.name == "ctrl_c" || k.name == "ctrl_d"
            val color = if (danger) androidx.compose.ui.graphics.Color(0xFFFF6B6B) else Term.Green
            OutlinedButton(
                onClick = {
                    if (debounce.allow(k.name, System.currentTimeMillis())) {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        onKey(k.name)
                    }
                },
                modifier = Modifier.heightIn(min = 52.dp).widthIn(min = 56.dp),
                border = BorderStroke(1.dp, color),
                contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                colors = ButtonDefaults.outlinedButtonColors(containerColor = Term.Bg, contentColor = color),
            ) { Text(k.label, style = Term.Style.copy(color = color, fontSize = 14.sp), maxLines = 1) }
        }
    }
}
