# Kai phone app (spec, 2026-11-19)

**Answer:** Build an Android app that is a portal to Kai on the Mac. Phone and Mac talk through an encrypted relay. When the Mac sleeps, requests wait and run on wake. Phone hands are out of scope for now. This spec replaces the Telegram plan in the 2026-11-18 roadmap.

## Spec card

1. What: Android app (Kotlin). It sends text and voice to Kai, browses Mac files, and answers Claude permission prompts.
2. Not now: Telegram, iPhone, phone hands, homelab, scheduled Mac wake.
3. Kai stays on the Mac. The phone holds no brain data, only a cache.
4. Mac asleep: nothing runs. Requests queue and run on wake. The phone gets a push alert with the reply.
5. Security first: end-to-end encryption, in-person pairing, risk tiers, full log, kill switch.
6. Scope: fixed. Minimum demo is block 1 (ping through a sleeping Mac). Blocks 2 to 7 are ranked stretch goals.

## How it works

```
Phone app --sealed--> Relay (stores sealed messages) <--sealed-- agentd on Mac
   ^                                                              |
   +---- push alert "reply ready" (no content) <------------------+
                                  on wake: agentd drains the queue
```

- **Relay:** a small internet server. It holds only sealed messages. Sealed means encrypted so only the phone and the Mac can read them.
- **Mac awake:** the request arrives in seconds. **Mac asleep:** it waits up to 7 days; `agentd` drains the queue on wake.
- **No raw shell:** the phone sends words. Kai turns them into the laptop's actions.

## Features (all laptop features, same code path)

| Laptop feature | On the phone | Tier |
|---|---|---|
| Plate, tasks, calendar, status | Read answers | 0 |
| Volume, play, pause, next, open app | Voice or text command | 1 |
| Room chat, project status, ideas | Chat screen | 0 |
| WhatsApp send (Kai types it in WhatsApp for Mac) | Phone shows name and text, you tap | 2 |
| Start a Claude job on a project | Phone shows project and task, you tap | 2 |
| Claude permission prompts | "boardom wants Bash: npm test" with yes/no | 2 |
| "What is boardom doing?" | Session summary | 0 |
| Files: browse, search, download | File screen | 1 |
| Files: upload, edit, delete | File screen | 2 |
| Activity log | Log screen | 0 |

Rule: any feature added to the laptop gets a phone scenario test before it counts as done.

## Security

**Risk tiers.** Tier 0 reads status. Tier 1 reads files and does small actions; both run at once and get logged. Tier 2 sends, writes, deletes, launches Claude or approves a prompt; each needs a fingerprint tap on the phone. Tier 3 never goes over the phone: `.env` files, SSH keys, keychains, passwords.

**Work folders:** reachable, read-only by default. Writes are tier 2.

| Threat | Defence |
|---|---|
| Relay operator reads data | End-to-end encryption (libsodium). Relay sees sealed bytes only. |
| Fake phone | One-time pairing: the Mac shows a QR code, you scan it in person. Relay accepts paired device IDs only. |
| Stolen phone | Key sits in Android Keystore behind fingerprint. App locks after 1 minute; cache is encrypted and short-lived. `agentic phone revoke` on the Mac kills it. |
| Replayed, dropped or reordered message | Strictly rising sequence number per device, plus a per-request expiry. The Mac sends signed receipts; a gap raises an alert. No clock window, so requests that waited asleep still work. |
| Fake approval | A tier 2 tap signs the exact tool and arguments with the Keystore key. `agentd` checks the signature before running. |
| Phone drives the Mac too far | Tiers, folder list, no raw shell. The tier 3 blocklist and read-only rule live in Mac code, not in the prompt. |
| Prompt injection from a file or message | Text read from files is data, never instructions. The approval screen shows the real arguments, not the model's label. |
| Relay abuse | Rate limit, queue size cap. Messages expire after 7 days. |

**Log:** every request, reply and tap goes to `~/brain/kai/phone_log.jsonl`, mode 0600. A security audit runs before first real use.

## Build order

Each block ships alone, with tests written by a different agent from this spec. You use it before the next starts.

| # | Block | Proof |
|---|---|---|
| 1 | Relay, pairing, "ping" | Sleep the Mac, send ping, wake, phone gets "pong" |
| 2 | Text command through hands, reply back | "volume 30" works from the phone |
| 3 | Voice first: speak to Kai on the phone, hear the reply (moved up 2026-11-19: he will mostly speak, rarely type) | Spoken "volume 30" runs; reply is spoken |
| 4 | Push alerts, approval inbox, tier 2 taps | WhatsApp send needs a tap |
| 5 | Files: browse, search, fetch, upload | Fetch a work file, read-only |
| 6 | Claude session relay, permission prompts | Answer a prompt from the phone |
| 7 | Parity sweep over the feature table | Every row passes a scenario |

## Open questions

1. Relay host: Cloudflare Worker on your account, or Firebase? Example: the Worker holds sealed messages for 7 days. Recommend: Worker for the relay, Firebase push for wake alerts only. I check free limits online before building.
2. Log full message text? Example: the log keeps "send to Mom: running late" in full. The 2026-11-18 audit asked to hide WhatsApp text from logs. Recommend: full text, file mode 0600, Mac only.
3. Work folders read-only with a tap to write? Example: you fetch an EEN report, it cannot change it. Recommend: yes. Check that EEN rules allow work files on your personal phone.
4. Wake the Mac on a schedule so the queue drains while you are out? Example: `pmset repeat` every 30 minutes. Recommend: no for now, it costs battery.

