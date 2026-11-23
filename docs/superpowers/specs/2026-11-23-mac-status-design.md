# Mac status on the phone

**Answer:** The phone pings the Mac. The pong now says how long the Mac has been idle. No pong in 20 seconds means asleep or off.

## Found

- The relay keeps no last-seen time. Adding one means a server change. I skipped it.
- The Mac polls the relay every 10 seconds while awake and already answers each ping.
- A sleeping Mac answers nothing.

## Chosen

1. Mac: the pong adds `idle_s`, seconds since the last key or mouse input. One `ioreg` call per ping.
2. Phone: while open, it pings each 60 seconds. Each ping expires in 30 seconds, so none wait for a sleeping Mac.
3. Phone shows: "Mac: awake", "Mac: idle 12 min", or "Mac: no answer, asleep or off. Last seen 14:05".

No new server, process or relay route.
