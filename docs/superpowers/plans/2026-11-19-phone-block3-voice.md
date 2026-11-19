# Phone block 3 plan: voice (2026-11-19)

**Answer:** Tap a big button, speak, and Kai runs it on the Mac and speaks the reply. Speech uses Android's free built-in engines behind swappable interfaces. The Mac hears new messages in about 1 s through a hibernating WebSocket, so a spoken command round trip is about 4 to 6 s. Decisions: `records/decisions.md` (2026-11-19).

## Scope

Fixed. Minimum demo: tap, say "volume 30", the Mac changes volume, the phone speaks "volume 30, done". Not in this block: wake word, headphone button, custom Kai voice, tier 2 taps.

## Design

| Part | Choice | Why |
|---|---|---|
| Speech to text | `SpeechInput` interface; first engine is Android `SpeechRecognizer`, preferring on-device | Free, private, his choice |
| Text to speech | `SpeechOutput` interface; first engine is Android `TextToSpeech` | Free; a Kai voice swaps in later |
| Trigger | One large tap-to-talk button; partial words shown live; tap again to stop | His choice: no wake word |
| Spoken reply | The app speaks the reply's `say` text if present, else a short form of the reply line | Long "Heard: ... Did: ..." lines are for the screen |
| Mac pickup | Relay `GET /listen` upgrades to a WebSocket using the Durable Object hibernation API. On each new phone message the relay sends one signed-free nudge `{"t":"new"}` with no content. `agentd` drains on the nudge | Idle socket costs no Durable Object duration |
| Fallback | The 10 s timer drain stays, so a dropped socket only slows things | Nothing breaks if the socket dies |
| Reply text | Mac reply gains a `say` field: hands' short spoken line | Phone speaks it |
| Permission | `RECORD_AUDIO`, asked on first tap | Only new permission |

The nudge carries no data and needs no signature: it only triggers a normal signed drain. `/listen` still needs a signature from the Mac (`listen|pair_id|mac|ts`, 60 s window) so strangers cannot hold sockets open.

## Free plan check

[Durable Objects pricing](https://developers.cloudflare.com/durable-objects/platform/pricing/): 100,000 requests and 13,000 GB-s a day free. A hibernating socket is not billed while idle. The 10 s timer is 8,640 requests a day; nudges and commands add a few hundred.

## Tests (a different agent writes them from this plan)

1. `/listen` refuses a bad or old signature; accepts a good one.
2. A phone `/send` makes the relay push a nudge to a listening Mac within 2 s.
3. The nudge holds no message content.
4. `agentd`'s listener drains once per nudge and reconnects after the socket drops.
5. A reply includes `say`; the app speaks `say` when present.
6. Kotlin: `SpeechInput` and `SpeechOutput` are interfaces with a fake engine used in tests; swapping engines needs no change outside one factory.

## Human proof

Tap, say "volume 30", hear the reply. Time it.

## Cost

About 200k tokens: Sonnet implementer 120k, Sonnet test writer 50k, review 30k. New Mac dependency: `websocket-client` (pure Python, small).
