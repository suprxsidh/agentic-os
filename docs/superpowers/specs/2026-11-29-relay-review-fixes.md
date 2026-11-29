# Relay review fixes (2026-11-29)

Goal: fix the 4 confirmed findings from today's Opus review of the relay latency work. Review text: this spec only. Work on the Mac files first; the Android block is small.

## Block 1: skip the bad address (Mac, `phone_link.py`)
- Cause: DNS lists 104.21.42.88 (bad, about 3 of 10 connects time out) before 172.67.204.38 (good). Python tries each address with the full 3 s connect timeout, so a new connection loses 3 s.
- Make the relay client try the last address that worked first. Keep the normal DNS order when no address is known.
- Learn the address from a successful response: `response.extensions["network_stream"].get_extra_info("server_addr")`. Fall back to doing nothing if it is missing.
- Apply it to the relay host only. Never change `socket.getaddrinfo` for other hosts.
- Log one line when the preferred address changes: old, new.
- Test: a fake resolver that lists a dead address first. The call returns in under 1 s once the good address is known, and the first call after a restart may take 3 s.

## Block 2: Mac thread safety (`phone_link.py`)
- `send()`: take a lock around "increment `send_seq`, post, record". A dead post must not let a later seq reach the relay first without a log line. When a 409 is treated as delivered, write one log line with the seq.
- `_reset_client`: do not close a client another thread still uses. Swap in a new client, and close the old one after its in-flight calls end, or catch the `RuntimeError` from a closed client and retry once on the new client.
- Catch `RuntimeError` in `tick()` so one bad call cannot abort a drain.
- Test: two threads send at once while a reset runs. No seq is lost, no unhandled exception.

## Block 3: Android 409 on retry (`phone/android/protocol/.../Relay.kt`)
- On attempt 2 of `post`, a 409 means the relay already stored attempt 1. Treat it as delivered and log result=duplicate_ok.
- Close the retry `ConnectionPool` after the call (`evictAll()` in a `finally`).
- Test in `RelayLatencyTest.kt`: the first call times out after the server stored it, the retry gets 409, `post` returns without throwing.

## Do not
- Do not touch `ui/scheduler.py`, the message format, pairing or crypto.
- Do not run the Android APK build. I run it.

## Done when
- `python -m pytest tests/test_phone_link_relay.py tests/phone/test_phone_wake.py -q` passes (run from the main checkout's environment: the worktree venv lacks EventKit).
- `:protocol:test` passes for block 3.
