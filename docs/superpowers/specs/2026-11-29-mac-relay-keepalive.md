# Mac relay keep-alive (2026-11-29)

Goal: the Mac's relay polls reuse one open connection, so a new connection to the bad Cloudflare address is rare. After the first connection fix, the agentd log still shows 29 slow `/poll` calls (3-7 s, 2 connect timeouts).

## Cause
`phone_link.py` `_make_client` sets `keepalive_expiry=20`. The Mac polls every 10 s while the relay socket is down and every 60 s while it is up (`ui/scheduler.py`). At 60 s the pooled connection has expired, so every poll opens a new connection.

## Block 1: keep the connection longer
- `keepalive_expiry` from 20 to 90 s. (Cloudflare closes idle connections at about 100 s.)
- Keep `max_keepalive_connections=2`.
- Test: a fake transport. Two calls 60 s apart (fake clock) use one connection. Two calls 120 s apart use two.

## Block 2: bound a dead pooled connection
- A pooled connection can die silently (sleep, Wi-Fi change). Today a `/poll` with `wait=0` can then hang for the 35 s read timeout.
- For polls with `wait=0` and for `/send` and `/ack`: read timeout 6 s. Polls with `wait>0` keep 35 s.
- On a read timeout or connection error, the existing retry runs on a fresh client (already built).
- Test: a fake transport that hangs on the first call. The poll returns in under 12 s total, and the retry used a new client.

## Block 3: count it
- Add two counters to the existing slow-call log line: `fresh_clients` (how many new clients since agentd start) and `calls` (total calls). Healthy: fresh_clients grows slowly, calls grows every poll.
- Test: counters increase as expected in the fake-transport tests.

## Do not
- Do not touch `ui/scheduler.py`, the message format, pairing, crypto or the relay server.
- Do not change the websocket listener.

## Done when
- `python -m pytest tests/test_phone_link_relay.py tests/phone/test_phone_wake.py -q` passes. Run the wake tests from the main checkout's environment: the worktree venv lacks EventKit.
