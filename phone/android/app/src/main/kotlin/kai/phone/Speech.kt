package kai.phone

/** Hears the user. One implementation per engine; `Voice` picks which. */
interface SpeechInput {
    fun start(listener: Listener)
    /** Ends listening and lets the engine deliver the final text. */
    fun stop()
    /** Drops everything now. No final text arrives. */
    fun cancel() = stop()

    interface Listener {
        fun onPartial(text: String)
        fun onFinal(text: String)
        /** Other hearings of the same audio, top guess first. Called just before onFinal; may not be called. */
        fun onAlternatives(alts: List<String>) {}
        fun onError(message: String)
    }
}

/** Speaks to the user. One implementation per engine; `Voice` picks which. */
interface SpeechOutput {
    fun speak(text: String)
    fun stop()
    fun shutdown()
}
