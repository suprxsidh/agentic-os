# Gemini review leftovers (2026-11-30)

Goal: close 5 findings from the Gemini review that the last build did not cover. All in `src/agentic_os/phone_link.py` except block 4. One file, so one builder.

Evidence: after a night, agentd logged `fresh_clients 100 calls 146`. The Mac opens a new client for 2 of every 3 calls. The keep-alive is not holding. Block 1 finds out why.

## Block 1: say why a client was reset
- Add a reason to every client reset: the exception class and the call path. Log one line per reset: `phone relay reset: <reason> path=<path>`.
- Count resets per reason in a dict. Print the dict in the existing slow-call log line.
- Test: a fake transport that raises ReadTimeout then ConnectError. The log has both reasons.

## Block 2: retry counters in `_relay_request`
- Today `range(1, CONNECT_TRIES + 2)` mixes connect retries and read retries. A ReadTimeout on try 1 followed by ConnectErrors gets only 2 connect tries.
- Use two counters: up to 3 connect tries and up to 1 read retry.
- Make `_calls += 1` and the fresh-client counter thread safe (under `_client_lock`).
- Test: ReadTimeout, then 2 ConnectErrors, then success. The call succeeds.

## Block 3: long polls retry
- A poll with `wait>0` (35 s read timeout) hangs 35 s on a dead socket. On a read timeout or connection error, retry once on a fresh client. Keep the 35 s timeout for the first try.
- Test: first long poll hangs (fake transport), second returns. Total time is the fake clock plus one retry, no third try.

## Block 4: websocket and pairing calls
- `listen_forever`: the websocket connect waits about 75 s. Give the connect step a 5 s timeout without changing the read timeout. If the library cannot separate them, set the socket option for the connect only, and say so in the commit message.
- `pair_begin`, `pair_wait`, `_post_revoke` use one-shot `httpx.post(timeout=15)`. Route them through `_relay_request` so they get the shared client and the retries.
- Test: a fake that fails the first connect, then succeeds, for `pair_begin`.

## Block 5: Android long poll
- `Relay.kt` `get`: on an IOException, drop the pool and retry once on a fresh pool (same pattern as `post`, no 409 case). Keep 40 s timeouts for the first try.
- Test in `RelayLatencyTest.kt`: first get hangs, second returns.

## Do not
- Do not touch `ui/scheduler.py`, the message format, crypto or the relay server.
- Do not run Gradle for the APK.

## Done when
- `python -m pytest tests/test_phone_link_relay.py tests/phone/test_phone_wake.py -q` passes (main checkout's environment).
- `:protocol:test` passes.
