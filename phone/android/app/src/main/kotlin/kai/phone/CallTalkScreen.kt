package kai.phone

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** The live call: who is talking, the last line Kai said (on screen only, never logged), and the red hang-up button. */
@Composable
internal fun TalkScreen(status: String, line: String, onRed: () -> Unit) {
    Column(
        Modifier.fillMaxSize().padding(32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        // A long line scrolls here, so the End button always stays on screen.
        Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Spacer(Modifier.height(48.dp))
            Text("Kai", color = Night.Text, fontSize = 28.sp)
            Spacer(Modifier.height(8.dp))
            Text(status, color = Night.TextDim, fontSize = 16.sp)
            Spacer(Modifier.height(32.dp))
            Text(line, color = Night.Text, fontSize = 20.sp, textAlign = TextAlign.Center)
        }
        Box(
            Modifier.size(72.dp).clip(CircleShape).background(Color(0xFFD64545)).clickable { onRed() },
            contentAlignment = Alignment.Center,
        ) { Text("End", color = Color.White, fontSize = 16.sp) }
        Spacer(Modifier.height(24.dp))
    }
}
