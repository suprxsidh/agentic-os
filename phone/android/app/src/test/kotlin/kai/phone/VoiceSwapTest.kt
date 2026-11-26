package kai.phone

import android.content.Context
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Plan item 6. Plain JVM test: Speech.kt has no Android types, so a fake engine runs without a device. */
class VoiceSwapTest {
    private class FakeInput : SpeechInput {
        var listener: SpeechInput.Listener? = null
        var stopped = false
        override fun start(listener: SpeechInput.Listener) { this.listener = listener }
        override fun stop() { stopped = true }
    }

    private class FakeOutput : SpeechOutput {
        val spoken = mutableListOf<String>()
        var stops = 0
        var shut = false
        override fun speak(text: String) { spoken += text }
        override fun stop() { stops++ }
        override fun shutdown() { shut = true }
    }

    /** Stands in for screen code: it only knows the interfaces. */
    private class Screen(val input: SpeechInput, val output: SpeechOutput) {
        val heard = mutableListOf<String>()
        val partials = mutableListOf<String>()
        val errors = mutableListOf<String>()
        fun tap() = input.start(object : SpeechInput.Listener {
            override fun onPartial(text: String) { partials += text }
            override fun onFinal(text: String) { heard += text; output.speak("ok $text") }
            override fun onError(message: String) { errors += message }
        })
    }

    @Test
    fun fakeEnginesDriveTheScreenThroughTheInterfaces() {
        val input = FakeInput()
        val output = FakeOutput()
        val screen = Screen(input, output)
        screen.tap()
        input.listener!!.onPartial("volu")
        input.listener!!.onFinal("volume 30")
        input.listener!!.onError("no match")
        assertEquals(listOf("volu"), screen.partials)
        assertEquals(listOf("volume 30"), screen.heard)
        assertEquals(listOf("ok volume 30"), output.spoken)
        assertEquals(listOf("no match"), screen.errors)
        output.stop(); output.shutdown(); input.stop()
        assertTrue(output.shut && output.stops == 1 && input.stopped)
    }

    @Test
    fun speechInterfacesAreInterfaces() {
        assertTrue(SpeechInput::class.java.isInterface)
        assertTrue(SpeechOutput::class.java.isInterface)
        assertTrue(SpeechInput.Listener::class.java.isInterface)
    }

    @Test
    fun voiceFactoryDeclaresInterfaceReturnTypes() {
        // Reflection only: building a real engine needs an Android Context, so the factory is not called.
        val input = Voice::class.java.getMethod("input", Context::class.java)
        val output = Voice::class.java.getMethod("output", Context::class.java)
        assertEquals(SpeechInput::class.java, input.returnType)
        assertEquals(SpeechOutput::class.java, output.returnType)
    }

    @Test
    fun voiceOffersOnlyTheFactoryMethodsAndWarmUp() {
        val names = Voice::class.java.declaredMethods.filter { !it.isSynthetic && !it.name.contains('$') }.map { it.name }.toSet()
        assertEquals(setOf("input", "output", "warmUp"), names)  // warmUp added by I8 (Piper preload); still only Voice.kt names engines
    }

    @Test
    fun engineWithoutAnEndSignalStillSpeaksAndNeverCallsOnDone() {
        val out = FakeOutput()
        var done = 0
        out.speak("hello", { done++ })   // default method: speaks, cannot report the end
        assertEquals(listOf("hello"), out.spoken)
        assertEquals(0, done)
    }
}
