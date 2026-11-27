# Kai automation decisions, 2026-11-27

Verdict: yes to offer 1 and fixes 6, 8, 9. No or later to the rest.
Offers run only after your yes. None costs money.

| # | Item | Does | Cost | If no | Pick | Build |
|---|---|---|---|---|---|---|
| 1 | Music offer | Asks "play Discover Weekly in Sonora?" when headphones connect at the office | Needs Sonora play state | You keep the 3-step command. Sonora opened after 36 of 98 connects (medium) | Yes: cheap, medium evidence | Small |
| 2 | Wrap offer | At 16:15 asks to run /wrapup, quit OpenVPN Connect and Antigravity IDE | Needs running-app names | You sometimes forget steps | Later: time fits 13 of 13 days, actions are guesses | Spec first |
| 3 | Hold WhatsApp | Offers 30 min mute after 10 switches an hour | New always-on watcher, some RAM | Switches continue | No: unknown if you want it | Spec first |
| 4 | Zulip at morning | Adds Zulip to office morning apps | None | You open it by hand | No: weak, 8 of 14 days | Small |
| 5 | Watch mode | One phrase opens Netflix, volume 80 | None | You say 2-3 commands | No: seen on 2 evenings | Small |
| 6 | Filler fix | Stops "yeah", "um" running as commands | None | 12 failed commands in 4 days continue | Yes: `hands.py` already lists filler words | Small |
| 7 | Correction fix | Gives Kai the last turn for "I meant X" | Few extra tokens | 5 asks in 1 day fail | Later: rare | Spec first |
| 8 | Short music words | "skip", "next", "pause" always work | None | About 4 of 60 music commands (7%) fail. | Yes | Small |
| 9 | Misheard app names | Asks "did you mean Sonora?" instead of failing | None | About 6 re-says in 4 days. audit: top class, 9 cases | Yes | Small |
| 10 | Create-then-build repeat | Fixes a command re-sent 6 times | None | One day only, maybe a test | No | Small |

Unverified: all event counts, and whether item 6 covers late confirms.

Reply like: "1 yes, 2 later, 3 no".
