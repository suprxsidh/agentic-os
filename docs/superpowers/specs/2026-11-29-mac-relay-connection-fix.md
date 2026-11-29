# Mac relay connection fix (2026-11-29)

Goal: the Mac never waits 15 s on a bad Cloudflare address. Today about 3 of 10 new connections to 104.21.42.88 time out. The Mac opens a new connection for every call, so it hits that address often. Replies to the phone stall 15-16 s.

## Evidence
- `~/brain/kai/phone_log.jsonl`: `sessions_reply` sent 16 s and 15 s after the request, scan itself 0.04 s.
- `curl --resolve` test: 172.67.204.38 connects 10 of 10; 104.21.42.88 times out about 3 of 10.
- `src/agentic_os/phone_link.py`: `_post` (line ~193) and the poll call (line ~319) use `httpx.post` and `httpx.get`. Each call opens a new TCP and TLS connection. `_post` waits up to 15 s.

## Block 1: reuse connections
- One module-level `httpx.Client` for relay calls, with keep-alive. Create it lazily. Use it in `_post`, in the poll, and in any other relay call in this file except the pairing calls.
- If the client raises a connect or read error, close it and make a new one before the retry.
- Test: two calls in a row use one client (count connects with a fake transport).

## Block 2: fast fail and retry
- Connect timeout 3 s. Read timeout stays as it is today for each call. Keep the long-poll read timeout.
- On a connect error or connect timeout, retry up to 2 more times on a new client. Same body. The phone drops a repeat by seq.
- Log one line to the existing agentd log for every try that takes over 2 s: path, ms, try number, result.
- Test: a fake transport that times out the connect twice, then succeeds. The call returns in under 8 s total and logs 2 slow lines.

## Do not
- Do not touch `ui/scheduler.py`, the message format, or the pairing calls.
- Do not change crypto or the relay server.

## Done when
- Changed-file tests pass: `python -m pytest tests/test_phone_link*.py`.
