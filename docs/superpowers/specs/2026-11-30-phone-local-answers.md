# Phone-local answers (2026-11-30)

Goal: "what time is it", "what's the date" and "battery level" get answered on the phone in under 0.2 s, with no trip to the Mac. Today they take 3 to 15 s, and Kai says "I can't do that" to the time.

User decision (2026-11-30): fixed matching is allowed here because it is faster than asking the model. Keep the list small and exact. Everything else goes to the Mac as today.

## Block 1: the matcher (`app/src/main/kotlin/kai/phone/LocalAnswer.kt`, new, pure Kotlin)
- `object LocalAnswer { fun answer(text: String, nowMs: Long, zone: java.time.ZoneId, batteryPct: Int?): String? }`.
- Returns null when the text is not one of the local questions.
- Normalise first: lowercase, trim, drop punctuation, collapse spaces.
- Match whole phrases only. Examples that match:
  - Time: "time", "what time is it", "whats the time", "current time", "tell me the time".
  - Date: "date", "what's the date", "what day is it", "today's date", "what is today".
  - Battery: "battery", "battery level", "how much battery", "what's my battery".
- Examples that must NOT match (return null): "set a timer for time", "what time is my flight", "remind me about the date", "open battery saver", any text with more than 6 words.
- Answers: "It is 3:07 PM." / "Monday, 30 November." / "Battery is 78 percent." If battery is null: return null (let the Mac answer).
- Test: a table of matching and non-matching phrases, with a fixed `nowMs` and zone.

## Block 2: wire it in
- Find where the app sends a typed or spoken command (HomeScreen / MainActivity). Before the relay send, call `LocalAnswer.answer`. If it returns text, show it as a Kai reply the same way a Mac reply shows, and speak it the same way a Mac reply is spoken. Do not send it to the Mac.
- Read the battery with `BatteryManager` (sticky `ACTION_BATTERY_CHANGED`). Keep that code in a small helper; the matcher stays pure.
- Log one line with `FileLog.line("KaiLocal", "answered kind=<time|date|battery> ms=<elapsed>")`. Never log the text.
- If the answer path fails for any reason, send the command to the Mac as normal.
- Test: a unit test on any new pure helper. No Android mocks.

## Do not
- Do not touch the relay, message format, crypto, pairing or `ui/scheduler.py`.
- Do not add more local phrases than listed. Extra phrases need my yes.
- Do not run Gradle for the APK. I build it.

## Done when
- `:app:testDebugUnitTest` passes for the new test (use a `--tests` filter) and `:protocol:test` still passes.
