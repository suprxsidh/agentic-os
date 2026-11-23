package kai.phone

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

/** Night mode: always dark, never follows the system. One accent (calm teal), everything else grey. */
object Night {
    val Background = Color(0xFF0B0C0E)
    val Raised = Color(0xFF15171A)
    val Text = Color(0xFFB4B9C0)
    val TextDim = Color(0xFF7C838C)
    val Accent = Color(0xFF7DB5A3)
    val Warn = Color(0xFFC98A8A)
    val Line = Color(0xFF2A2E33)
}

private val NightScheme = darkColorScheme(
    primary = Night.Accent, onPrimary = Color(0xFF0B0C0E),
    primaryContainer = Night.Raised, onPrimaryContainer = Night.Text,
    secondary = Night.Accent, onSecondary = Color(0xFF0B0C0E),
    secondaryContainer = Night.Raised, onSecondaryContainer = Night.Text,
    tertiary = Night.TextDim, onTertiary = Night.Background,
    background = Night.Background, onBackground = Night.Text,
    surface = Night.Background, onSurface = Night.Text,
    surfaceVariant = Night.Raised, onSurfaceVariant = Night.TextDim,
    surfaceContainer = Night.Raised, surfaceContainerHigh = Night.Raised,
    surfaceContainerHighest = Night.Raised, surfaceContainerLow = Night.Background,
    surfaceContainerLowest = Night.Background,
    outline = Night.TextDim, outlineVariant = Night.Line,
    error = Night.Warn, onError = Night.Background,
    errorContainer = Night.Raised, onErrorContainer = Night.Warn,
)

@Composable
fun KaiTheme(content: @Composable () -> Unit) = MaterialTheme(colorScheme = NightScheme, content = content)
