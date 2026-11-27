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
        /** Live mic level in dB while listening (about -2 quiet to 10 loud). May not be called. */
        fun onLevel(rmsdB: Float) {}
        fun onError(message: String)
    }
}

/** Speaks to the user. One implementation per engine; `Voice` picks which. */
interface SpeechOutput {
    fun speak(text: String)
    /** Like [speak], and calls [onDone] on the main thread when the speech has played to its end (or failed).
     *  It is not called when a stop or a newer line cuts the speech. An engine that cannot tell keeps this default,
     *  which never calls it: the caller must keep its own timeout. */
    fun speak(text: String, onDone: (() -> Unit)?) { speak(text) }
    fun stop()
    fun shutdown()
}
