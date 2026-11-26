# Kai automation findings, 2026-11-26

Answer: 2 proposals have medium support: a music offer on headphones at the office, and a leaving-office wrap offer.
The rest are weak. Five Kai-miss classes are bugs to fix first.

Sources: 23 days of activity events (13.9k), 9 days of Kai commands. Every proposal is an offer; it runs only after his yes.

## (a) Proposals

| # | What runs | Trigger | Observations | Confidence | Saves | Size |
|---|---|---|---|---|---|---|
| 1 | Offer "play Discover Weekly in Sonora?" | Headphones connect at office, once per half-day | Sonora opened within 10 min of 36 of 98 connects, 13 days. Voice Sonora command: 5 runs, 4 days, 2 re-says. | Medium | A 3-step command and retries | S |
| 2 | Offer: /wrapup, quit OpenVPN Connect and Antigravity IDE | 16:15 at office, workday | He left 15:35-16:53 on 13 of 13 office days. What he closes is unknown. | Medium (time), low (actions) | Forgotten end-of-day steps | M |
| 3 | Offer "hold WhatsApp 30 min?" | 10+ WhatsApp switches in one office hour | 30 of 66 office hours, 13 days. Median 9 per hour. | Medium (pattern), unknown (want) | Context switches | M |
| 4 | Add Zulip to office morning | Office morning | In first 5 apps on 8 of 14 office days | Weak | One app open | S |
| 5 | "Watch mode": Netflix on his profile, volume 80 | His phrase, at home | 15 Netflix/YouTube commands, 4 volume sets, 2 evenings | Weak | 2-3 commands | S |

## (b) Kai-miss classes (bugs, not automations)

1. Filler or late confirms ("yeah", "um") reach the router as commands: 12 not_understood, 4 days.
2. Corrections lack the last turn ("I meant X"): 5 asks, 1 day.
3. Short music words fail ("skip", "next", misheard "pause"): 4 of about 60 music commands.
4. Speech-to-text mishears app names (Sonora, OpenVPN): about 6 re-says within 60 s, 4 days.
5. "Create project, then build" re-sent 6 times in 12 min: 1 day, maybe a test.

## (c) Data gaps

Needs his yes: running-app names (proposal 2), Sonora play state (proposal 1), a shared id joining the two command record types.
