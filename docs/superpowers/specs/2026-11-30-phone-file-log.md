# Phone file log (2026-11-30)

Goal: the phone app writes its own timing log to a file, so the Mac can read it over adb. Logcat shows nothing from the app (cause unknown), so we cannot time the Mac to phone leg or debug voice capture.

## Block 1: the log writer (`app/src/main/kotlin/kai/phone/FileLog.kt`, new)
- `object FileLog { fun init(context); fun line(tag: String, text: String) }`.
- Appends `<epoch_ms> <tag> <text>` to `filesDir/kai-phone.log`. One line per call.
- Writes on a single background thread. Never blocks the caller. Never throws: any error is dropped.
- At 1 MB, rename the file to `kai-phone.log.1` (replace the old one) and start a new file.
- Call `FileLog.init` once at app start (the Application or `MainActivity` start).
- Test (JVM, plain file in a temp dir): 3 lines written in order; rotation at the size limit; a bad path does not throw.

## Block 2: connect it to the existing logs
- `Latency.kt` and `VoiceLevel.kt`: every line they send to logcat also goes to `FileLog.line` with the same tag.
- `Relay.kt` (module `protocol`, pure JVM): `defaultLatencyLog` keeps logcat by reflection. Add one settable hook `RelayClient.extraLatencySink: ((String) -> Unit)?`. The app sets it to `FileLog.line("KaiLatency", it)` at start. Do not make `protocol` depend on Android.
- Test in `RelayLatencyTest.kt`: with the hook set, a `post` calls it with the same line.

## Block 3: time the Mac to phone leg
- When the app receives a message from the relay, log one line: tag `KaiRecv`, text `seq=<seq> type=<type> mac_ts=<ts from the message, or none> got_ms=<epoch ms now>`.
- The phone and Mac clocks differ. The line carries both, so the Mac side can compute the offset later.
- When the app sends a message, log `KaiSend seq=<seq> type=<type> start_ms=<ms>` and, when the relay answers, `KaiSend seq=<seq> done_ms=<ms> result=<ok|duplicate_ok|fail>`.
- Test: a fake relay delivers one message. The file has one `KaiRecv` line with that seq.

## Block 4: voice capture
- In the voice path (`Voice.kt`, `AndroidSpeech.kt`, `PiperSpeech.kt`), log with tag `KaiVoice`: listen start, each partial result length, final result, each error code, and the end reason. No audio, no text of what was said (log only the character count).
- Test: where the code allows, a unit test on any new pure helper. Do not add Android mocks.

## Do not
- Do not log message text, keys or tokens.
- Do not touch the message format, crypto, pairing or `ui/scheduler.py`.
- Do not run Gradle for the APK. I build it.

## Done when
- `:protocol:test` passes.
- `:app:testDebugUnitTest` passes for the new and changed tests (run `--tests` filters for the changed files only).
- I read the file with: `adb shell run-as <package> cat files/kai-phone.log`.
