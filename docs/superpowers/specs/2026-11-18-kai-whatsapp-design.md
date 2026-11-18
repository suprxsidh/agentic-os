# Kai WhatsApp send: design (v1, 2026-11-18)

**Answer:** You say "message Rahul saying I'm late". Kai finds the number in Contacts, asks "Send to Rahul: I'm late?", and sends only after your spoken "yes". Free tools only. No new background process.

## Spec card

| Field | Value |
|---|---|
| Trigger | Same Fn voice path as the other hands |
| Name to number | Mac Contacts (script), your learned aliases, Contacts Nickname field |
| Send | `open "whatsapp://send?phone=<digits>&text=<text>"`, then one Return key press through System Events |
| Safety | Two steps. The model never supplies the number or the final text |
| Idle RAM added | 0 MB |
| Scope | Send one text to one person. No reading, no groups, no media |

## Data flow

1. The model returns step `whatsapp_send(contact, text)`. Code only prepares it.
2. Code resolves `contact` (rules below) to one phone number. It saves `{number, text, name}` in the pending file and shows the banner "Send to Rahul: I'm late?". Nothing is sent.
3. Your next Fn hold answers. The model returns step `confirm(answer: yes|no)`.
4. On `yes`, code reads the saved number and text, opens the link, waits up to 5 s for WhatsApp to be in front, presses Return, and posts "Sent to Rahul".
5. On `no`, a different word, or 120 s of silence, the saved message is dropped.

`confirm` does nothing without a saved message. The model can not fill in a number, so a wrong model reply can not send to a stranger.

## Resolving a name

| Case | Kai does |
|---|---|
| Alias in `~/brain/kai/hands_aliases.json` | Uses that contact |
| Exact full name or Nickname field match | Uses that contact |
| One first-name match | Uses it, and the banner names the full name |
| Several matches | Asks "Rahul Sharma or Rahul Verma?" |
| No match | Asks "Who is Bunty?" Your answer names a contact. Kai saves Bunty as an alias |
| Contact has several numbers | Picks the mobile. Asks if two mobiles exist |

An alias belongs to one contact. One person can hold many aliases ("Bunty", "bro", "Rahul"). If two people match one alias, Kai asks each time until you pick one.

## Self-test

Contacts holds an entry "Suprasidh" with a mobile number. The first live send goes there. WhatsApp may refuse a chat with your own number. Then I test with a friend you name, and you tell them first.

## Failures

| Failure | Result |
|---|---|
| Accessibility blocked for the Return press | The text sits typed in the chat. Banner: "Typed, press Return yourself" |
| WhatsApp not signed in or not open in 5 s | Banner names the problem. Nothing is retried |
| Number missing | Banner "No number for Rahul". Kai asks you to say it once and saves it as an alias value |
| Link opens the wrong chat | Not detectable from the link. The self-test checks this |

## Privacy

`hands_log.jsonl` stores the name and the length of the message, never the message text or the number. The banner shows the text, since you must read it before you say yes.

## Build blocks

| # | Block | Check |
|---|---|---|
| 1 | Pending file holds a payload; `confirm` tool | Tests: no payload means no send; 120 s expiry |
| 2 | Contact resolver and aliases | Tests from a fake Contacts list: every row of the table above |
| 3 | Link and Return send, fakeable runner | Test guard blocks real `open` and `osascript` |
| 4 | Model prompt and 10 spoken-style strings | Dry run picks `whatsapp_send` with the right name and text |
| 5 | Live self-test | One real message arrives on your phone |

A different agent than the coder writes the tests for blocks 1 to 3, from this spec.

## Open questions

1. Should Kai say the text back on the banner only, or also speak it? Example: banner only is silent and fast. Recommended: banner only.
2. Should "yes" also accept "send it" and "go ahead"? Recommended: yes. The model maps them to `confirm yes`.

## Suggestions (not done)

Reading unread messages aloud. Group chats. Sending photos. A reply-to-last-message command.

## Sources

- Local: `/Applications/WhatsApp.app/Contents/Info.plist` registers the `whatsapp` scheme (version 26.46.15)
- Local: Contacts script read of 333 people, 315 with a phone number
- Search found no official page for the Mac link format, so block 5 proves it
