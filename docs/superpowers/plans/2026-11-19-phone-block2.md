# Phone block 2 plan: text commands (2026-11-19)

**Answer:** The phone sends typed text to Kai hands on the Mac, and the reply comes back. Tier 2 actions (WhatsApp send, Claude launch, answering a held question) are refused from the phone until block 3 adds signed taps. Spec: `docs/superpowers/specs/2026-11-19-kai-phone-app.md`.

## Scope

Fixed. Minimum demo: type "volume 30" on the phone; the Mac volume changes; the phone shows "Heard: volume 30. Did: ...".

## Design

| Part | Choice |
|---|---|
| Message | Phone sends `{"type":"command","text":...}`. Mac answers `{"type":"reply","ack":seq,"text":...,"ok":bool}` |
| Runner | Drain runs `agentic hands -- <text>` as a child process, env `HANDS_SOURCE=phone`, 90 s timeout. The reply is its last output line |
| Tier 2 guard | In `hands._run`, code (not the prompt) refuses `whatsapp_send`, `confirm` and `claude_in_wezterm` when the source is the phone, and never takes a pending Mac question |
| Banners | No Mac banner for phone commands; the reply goes to the phone |
| Queue | Commands sent while the Mac sleeps run on wake, as the spec says; expired ones are dropped |
| Log | Command text and reply go to `phone_log.jsonl` (0600) |
| App | Home gets a text box and Send; replies show in the list |

## Tests (written by a different agent from this plan)

1. A command message runs the runner once and sends one reply with the same `ack`.
2. A tier 2 request from the phone runs nothing and replies "needs a tap".
3. A phone command never answers a pending Mac question.
4. A runner timeout or crash still sends a reply with `ok` false.
5. An expired command does not run.
6. Kotlin: `command()` builds a signed sealed envelope of type command; a reply shows its text.

## Human proof

Type "volume 30" in the app; hear or see the change; read the reply on the phone.
