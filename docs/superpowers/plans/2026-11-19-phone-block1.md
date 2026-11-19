# Phone app block 1 plan (2026-11-19)

**Answer:** Build block 1 in two parts. 1a is the relay, pairing and ping, tested with a Python stand-in phone. 1b is the Android app. 1a needs no Android tools. Spec: `docs/superpowers/specs/2026-11-19-kai-phone-app.md`.

## Scope

Fixed. Minimum demo: a stand-in phone sends "ping" while the Mac sleeps; after wake, "pong" comes back. No push alerts, files, tiers or Android UI yet.

## Protocol

- **Keys:** each device holds an Ed25519 signing key and an X25519 box key (libsodium). Mac uses PyNaCl. The relay verifies signatures only; it never decrypts.
- **Pairing:** `agentic phone pair` shows a QR with the relay URL, the Mac public keys and a one-time token (valid 2 minutes). The phone posts its public keys with the token. The Mac shows the phone's key fingerprint; you type yes.
- **Envelope:** `{pair_id, from, seq, expires, nonce, ciphertext, sig}`. The ciphertext is a sealed box; the signature covers every field.
- **Relay:** a Cloudflare Worker with one Durable Object per pair (SQLite storage). It keeps one mailbox per direction, rejects any `seq` not above the last, drops expired messages, caps 500 per mailbox and keeps 7 days.
- **Endpoints:** `POST /pair/start`, `POST /pair/finish`, `POST /send`, `GET /poll?after=<seq>` (long poll, 25 s), `POST /ack`.
- **Mac side:** `agentic phone pair|status|drain|revoke`. `agentd` drains on the wake event and every 60 s while awake. "ping" gets a signed "pong" receipt.
- **Log:** every message goes to `~/brain/kai/phone_log.jsonl`, mode 0600.

## Files

| Path | Part |
|---|---|
| `phone/relay/` | Worker, Durable Object, `wrangler.toml` |
| `src/agentic_os/phone_link.py` | keys, envelope, drain, revoke |
| `src/agentic_os/phone_cli.py` | `agentic phone ...` commands |
| `scripts/fake_phone.py` | stand-in phone for tests |
| `tests/phone/` | tests written by a different agent from this plan |

## Tests (written from this plan, not from the code)

1. A replayed or lower `seq` is rejected.
2. A tampered ciphertext or wrong signature is rejected.
3. An expired message is dropped on drain.
4. A sequence gap raises an alert.
5. The relay stores no plaintext.
6. Messages sent while the Mac is offline arrive in order on drain.
7. After `revoke`, the old phone is refused.

## Human proof

Sleep the Mac. Run `fake_phone.py ping`. Wake the Mac. The stand-in phone receives "pong" and the log shows both messages.

## Cost and risks

- Estimated 280k tokens: Sonnet implementer 150k, Sonnet test writer 80k, Sonnet reviewer 50k. One agent at a time.
- New Mac dependency: PyNaCl (small, no RAM concern against the 200 MB limit).
- Deploy needs your Cloudflare login (`wrangler login`). Local testing with `wrangler dev` does not.
- Free plan limits (Durable Objects 100,000 requests a day) are enough for one user. I checked [Cloudflare's pricing page](https://developers.cloudflare.com/workers/platform/pricing/).
- Block 1b (Android) needs the Android SDK, a multi-GB download, and USB debugging on your phone.
