# Phone block 1b plan: Android app (2026-11-19)

**Answer:** Build a small Kotlin Android app that pairs with the Mac, sends "ping" and shows the signed "pong". The crypto lives in a plain Kotlin module, so it is tested on the Mac against the real relay before the phone is involved. Spec: `docs/superpowers/specs/2026-11-19-kai-phone-app.md`. Block 1a: `2026-11-19-phone-block1.md`.

## Scope

Fixed. Minimum demo: on the real phone, scan the Mac's pairing code, tap Ping, see "pong (signature ok)". Works when the Mac sleeps: the pong arrives after wake. Not in 1b: push alerts, text commands, files, tiers.

## Design

| Part | Choice | Why |
|---|---|---|
| Language, UI | Kotlin, Jetpack Compose, one Activity | Standard, small |
| Crypto | BouncyCastle: Ed25519, X25519, XSalsa20-Poly1305, BLAKE2b; sealed box written to match libsodium | Same code on JVM and Android; testable without a device |
| Key storage | Secret keys wrapped by an AES key in Android Keystore. Unlock needs fingerprint or PIN; it stays open 60 s | Spec: stolen-phone lock |
| Counters | `send_seq`, `last_seen` in app storage (not secret) | Same rules as the stand-in phone |
| Pairing | Google code scanner (no camera permission) for the QR. Paste text as fallback | Mac prints the QR with `qrencode` |
| Network | OkHttp. Long poll (25 s) only while the app is open | Push is block 3 |
| Fingerprint | Pair screen shows the phone fingerprint, same format as the Mac | You compare both screens |

Wire format: exactly block 1a (envelope fields, signature strings `pair-finish|...`, `poll|...`, `ack|...`). The Kotlin code must match `scripts/fake_phone.py` byte for byte.

## Layout

| Path | What |
|---|---|
| `phone/android/protocol/` | Pure Kotlin/JVM module: keys, seal/open, sign/verify, envelope, relay client |
| `phone/android/app/` | Android app: screens, Keystore wrap, scanner |
| `phone/android/protocol/src/test/` | JVM tests |
| `scripts/kotlin_phone_e2e.sh` | Runs the protocol module as a stand-in phone against `wrangler dev` and the real Mac CLI |

## Tests

Written by a different agent from this plan.

1. PyNaCl test vectors: Kotlin opens a Python sealed box and verifies a Python signature, and Python opens and verifies Kotlin's.
2. A tampered ciphertext or signature fails to open.
3. Fingerprint string equals Python's for the same keys.
4. End to end on JVM against local relay: pair, ping, Mac drain, pong verified.
5. Replay: Kotlin phone refuses a pong whose seq is not above `last_seen`.
6. App build: `./gradlew assembleDebug` succeeds; the debug APK is under 25 MB (ML Kit keep rules).

## Human steps (you)

1. Turn on USB debugging on the phone (Settings, About, tap Build number 7 times, then Developer options).
2. Plug the phone in and accept the "Allow USB debugging" prompt.
3. Scan the QR from `agentic phone pair`, compare fingerprints, type yes on the Mac.
4. Tap Ping with the Mac asleep, wake it, see the pong.

## Cost and risks

- Estimated 250k tokens: Sonnet implementer 150k, Sonnet test writer 60k, Sonnet reviewer 40k. One agent at a time.
- Disk: JDK 17 (about 300 MB), Android SDK platform and build tools (about 2 GB), Gradle cache (about 1 GB). 92 GB free.
- No emulator: its image is multi-GB and heavy on RAM. Device checks run on your phone.
- Risk: a homemade sealed box. Test 1 against PyNaCl is the guard; the reviewer checks it against libsodium's construction.
- The debug APK is signed with a debug key; release signing comes before real use.
