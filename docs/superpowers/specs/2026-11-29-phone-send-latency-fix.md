# Phone send latency fix (2026-11-29)

Goal: a phone command never waits 20+ s on a dead connection. Today the first send after idle took 23.5 s and 32 s.

## Cause (likely)
`RelayClient.post` in `phone/android/protocol/src/main/kotlin/kai/protocol/Relay.kt` waits 12 s on a stale pooled connection. Then it retries once with a 12 s wait. `evictAll()` skips the HTTP/2 connection that the long poll holds.

## Block 1: timing log
- Time every `post` call in `Relay.kt`: path, duration in ms, attempt number (1 or 2), ok or error type.
- Write one line to logcat, tag `KaiLatency`, after each call.
- Test: a unit test with a fake server checks the line fields.

## Block 2: faster fail and real eviction
- First attempt waits 4 s (call and read timeout). The retry waits 12 s.
- Before the retry, drop the stale connection. A plain `evictAll()` is not enough. Call `close()` on idle connections too, or build the retry client with a fresh `ConnectionPool`.
- Keep the same envelope on retry. The Mac drops a repeat by seq.
- Test: a fake server that hangs on the first call and answers on the second. The post must return in under 6 s total. A second test: a normal call still succeeds on attempt 1.

## Do not
- Do not change the long poll timeouts (40 s).
- Do not touch `ui/scheduler.py`.
- Do not change the message format.

## Done when
- Unit tests for `protocol` pass.
- The APK builds with `assembleDebug`.
