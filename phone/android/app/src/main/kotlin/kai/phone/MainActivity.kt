package kai.phone

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ButtonDefaults
import androidx.compose.ui.Alignment
import android.widget.Toast
import androidx.activity.compose.setContent
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.lifecycleScope
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import kai.protocol.PairPayload
import kai.protocol.PhoneClient
import kai.protocol.PairResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

class MainActivity : FragmentActivity() {
    private val vault = Vault()
    private lateinit var store: AppStore
    private lateinit var phone: PhoneClient

    private var paired by mutableStateOf(false)
    private var phoneFp by mutableStateOf("(locked)")
    private var macFp by mutableStateOf("")
    private var status by mutableStateOf("")
    private var pasteText by mutableStateOf("")
    private var commandText by mutableStateOf("")
    private var busy by mutableStateOf(false)
    private val inbox = mutableStateListOf<String>()
    private var pollJob: Job? = null

    private var listening by mutableStateOf(false)
    private var partial by mutableStateOf("")
    private var voiceNote by mutableStateOf("")
    private var speechIn: SpeechInput? = null
    private var speechOut: SpeechOutput? = null
    private val micPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) startListening()
        else voiceNote = "Microphone permission denied. Turn it on in Settings > Apps > Kai > Permissions, or type below."
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // No screenshots or recents thumbnails of Kai screens.
        window.setFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE,
            android.view.WindowManager.LayoutParams.FLAG_SECURE)
        store = AppStore(filesDir, vault)
        phone = PhoneClient(store)
        paired = store.loadPair() != null
        speechIn = Voice.input(this)
        speechOut = Voice.output(this)
        setContent { MaterialTheme { Surface(Modifier.fillMaxSize()) { if (paired) Home() else PairScreen() } } }
    }

    override fun onStart() {
        super.onStart()
        lifecycleScope.launch {
            try {
                unlock()
                phoneFp = withContext(Dispatchers.IO) { phone.phoneFingerprint() }
                macFp = withContext(Dispatchers.IO) { phone.macFingerprint() } ?: ""
                if (paired) startPolling()
            } catch (e: InvalidatedException) {
                // Android dropped the key (fingerprints changed). Old keys are unreadable: start over.
                withContext(Dispatchers.IO) { store.clear(); vault.reset() }
                paired = false
                macFp = ""
                status = "Phone key was reset by Android. Run `agentic phone revoke` on the Mac, then pair again."
            } catch (e: Exception) {
                status = "Locked: ${e.message}"
            }
        }
    }

    override fun onDestroy() {
        speechIn?.cancel()
        speechOut?.shutdown()
        super.onDestroy()
    }

    override fun onStop() {
        speechIn?.cancel()
        listening = false
        speechOut?.stop()
        pollJob?.cancel()
        pollJob = null
        store.lock()
        phoneFp = "(locked)"
        super.onStop()
    }

    /** Needs a fresh fingerprint or PIN if the 60 s window has passed. */
    private suspend fun unlock() {
        try {
            vault.probe()
            return
        } catch (e: LockedException) { /* fall through to prompt */ }
        suspendCancellableCoroutine { cont ->
            val prompt = BiometricPrompt(this, ContextCompat.getMainExecutor(this),
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        if (cont.isActive) cont.resume(Unit)
                    }
                    override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                        if (cont.isActive) cont.resumeWithException(Exception(errString.toString()))
                    }
                })
            prompt.authenticate(BiometricPrompt.PromptInfo.Builder()
                .setTitle("Unlock Kai")
                .setAllowedAuthenticators(BIOMETRIC_STRONG or DEVICE_CREDENTIAL)
                .build())
            cont.invokeOnCancellation { prompt.cancelAuthentication() }
        }
    }

    private fun startPolling() {
        if (pollJob?.isActive == true) return
        pollJob = lifecycleScope.launch(Dispatchers.IO) {
            status = "Listening"
            while (isActive) {
                try {
                    for (r in phone.poll(25)) {
                        val line = when (r.type) {
                            "pong" -> "pong (signature ok)"
                            "reply" -> (if (r.ok) "Kai: " else "Kai (failed): ") + (r.text ?: "")
                            else -> "${r.type} (signature ok)"
                        }
                        withContext(Dispatchers.Main) {
                            inbox.add(0, "#${r.seq} $line")
                            if (r.type == "reply") speechOut?.speak(r.say?.takeIf { it.isNotBlank() } ?: r.text ?: "")
                        }
                    }
                } catch (e: Exception) {
                    status = "Poll error: ${e.message}"
                    delay(5000)
                }
            }
        }
    }

    private fun doPair(text: String) {
        lifecycleScope.launch {
            busy = true
            try {
                val payload = PairPayload.parse(text)
                val res: PairResult = withContext(Dispatchers.IO) { phone.pair(payload) }
                phoneFp = res.phoneFingerprint
                macFp = res.macFingerprint
                status = "Paired. Compare the fingerprint with the Mac, then type yes there."
                paired = true
                startPolling()
            } catch (e: Exception) {
                status = "Pair failed: ${e.message}"
            } finally { busy = false }
        }
    }

    private fun scan() {
        val opts = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
        GmsBarcodeScanning.getClient(this, opts).startScan()
            .addOnSuccessListener { it.rawValue?.let { raw -> pasteText = raw; doPair(raw) } }
            .addOnFailureListener { Toast.makeText(this, "Scan failed: ${it.message}", Toast.LENGTH_LONG).show() }
    }

    private fun doPing() {
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val seq = phone.ping("ping")
                status = "Ping #$seq sent. The pong arrives when the Mac is awake."
            } catch (e: Exception) { status = "Ping failed: ${e.message}" }
        }
    }

    private fun onMicTap() {
        if (listening) {
            speechIn?.stop()  // the final text arrives through the listener
            // Safety: if the engine never answers, free the button after 5 s.
            Handler(Looper.getMainLooper()).postDelayed({
                if (listening) { speechIn?.cancel(); listening = false; partial = ""; voiceNote = "Heard nothing." }
            }, 5000)
            return
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED)
            startListening()
        else micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun startListening() {
        speechOut?.stop()
        partial = ""
        voiceNote = ""
        listening = true
        speechIn?.start(object : SpeechInput.Listener {
            override fun onPartial(text: String) { partial = text }
            override fun onFinal(text: String) {
                listening = false
                partial = ""
                sendCommand(text)
            }
            override fun onError(message: String) {
                listening = false
                partial = ""
                voiceNote = message
            }
        })
    }

    private fun doCommand() {
        val text = commandText.trim()
        if (text.isEmpty()) return
        commandText = ""
        sendCommand(text)
    }

    private fun sendCommand(raw: String) {
        val text = raw.trim().take(PhoneClient.MAX_COMMAND_CHARS)
        if (text.isEmpty()) return
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val seq = phone.command(text)
                withContext(Dispatchers.Main) { inbox.add(0, "#$seq You: $text") }
                status = "Sent. The reply arrives when the Mac is awake."
            } catch (e: Exception) { status = "Send failed: ${e.message}" }
        }
    }

    @androidx.compose.runtime.Composable
    private fun PairScreen() {
        Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Pair with your Mac", style = MaterialTheme.typography.headlineSmall)
            Text("Phone fingerprint: $phoneFp")
            Button(onClick = { scan() }, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("Scan QR code") }
            OutlinedTextField(pasteText, { pasteText = it }, label = { Text("Or paste the pairing text") },
                modifier = Modifier.fillMaxWidth())
            OutlinedButton(onClick = { doPair(pasteText) }, enabled = !busy && pasteText.isNotBlank(),
                modifier = Modifier.fillMaxWidth()) { Text("Pair") }
            Text(status)
        }
    }

    @androidx.compose.runtime.Composable
    private fun Home() {
        Column(Modifier.fillMaxSize().padding(16.dp)) {
            Text("Kai", style = MaterialTheme.typography.headlineSmall)
            Text("Phone fingerprint: $phoneFp")
            if (macFp.isNotEmpty()) Text("Mac fingerprint: $macFp")
            Spacer(Modifier.height(8.dp))
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                Button(onClick = { onMicTap() }, shape = CircleShape, modifier = Modifier.size(144.dp),
                    colors = if (listening) ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                             else ButtonDefaults.buttonColors()) {
                    Text(if (listening) "Tap to send" else "Tap to talk")
                }
            }
            Text(if (listening && partial.isEmpty()) "Listening..." else partial,
                modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp))
            if (voiceNote.isNotEmpty()) Text(voiceNote, color = MaterialTheme.colorScheme.error)
            OutlinedTextField(commandText, { commandText = it.take(PhoneClient.MAX_COMMAND_CHARS) },
                label = { Text("Or type (for example: volume 30)") }, modifier = Modifier.fillMaxWidth(),
                singleLine = true)
            Button(onClick = { doCommand() }, enabled = commandText.isNotBlank(),
                modifier = Modifier.fillMaxWidth()) { Text("Send to Kai") }
            OutlinedButton(onClick = { doPing() }, modifier = Modifier.fillMaxWidth()) { Text("Ping") }
            Text(status, modifier = Modifier.padding(vertical = 8.dp))
            Text("Received", style = MaterialTheme.typography.titleMedium)
            LazyColumn { items(inbox) { Text(it, modifier = Modifier.padding(vertical = 4.dp)) } }
        }
    }
}
