# Kai MS applications: fill repeat fields, never submit

**Answer:** Kai fills repeat fields (name, address, education, scores) in a separate "apply browser" and highlights them. Suprasidh reviews each page before Next.
**Pick:** Approach B. The model sees field labels only; local code types the values.

## Spec card

1. What: a Kai hands tool, `apply_fill`, that fills one form page from a local profile file and lists gaps.
2. Not now: essays, recommender requests, uploads, fees, account creation, final submit.
3. Scope (fixed): minimum demo is one page of one real portal; stretch goals ranked in the build table.
4. Constraints: free tools, 0 new always-on processes, approval-gated build, safety rules below.
5. Cost: about 4k model tokens per new page; 0 tokens on a page shape Kai has seen.
6. Done: one real application filled to its review page, and the leak test passes.

## The real job

The work is finding each repeat field and picking the right option, once per school.

| Part | Automate? | Reason |
|---|---|---|
| Repeat personal, education, score fields | Yes | Same data each school |
| Next button | After his yes | He sees each page first |
| Accounts, passwords, logins | No | Safety rules 2 and 3 |
| Essays | No | His own words |
| Recommender requests | No | Emails third parties |
| Fees, certify box, signature, submit | No | Money and legal acts |

## Options

"CDP" (Chrome DevTools Protocol) lets a local script drive a Chromium browser.

| | A. Browser autofill + copy panel | B. Kai fills via CDP, labels-only model (**pick**) | C. General agent (Claude in Chrome, computer use) |
|---|---|---|---|
| Reliability | Name, address, passport only | Good on standard forms; saved maps make repeats exact | Good but slow; can misclick |
| His effort per school | High: most fields by hand | Low: review, say "next" | Low |
| Tokens per application | 0 | About 40k first time on a portal, under 10k after | About 200k to 500k (screenshots) |
| Safety | Best | Values never leave the Mac | Values and page text reach the model; injection risk |

Facts:
- Chrome enhanced autofill fills passport and license numbers, not degrees or scores. [TechCrunch](https://techcrunch.com/2025/11/03/chrome-can-now-autofill-your-passport-drivers-license-and-vehicle-registration-info)
- No autofill extension names Slate, CollegeNET or ApplyWeb ([example](https://chromewebstore.google.com/detail/mknolpkkollifcohabhdklnmbhojnjck)).
- Claude in Chrome blocks about 99% of tested injection attacks, not all. Anthropic advises against sensitive pages. Arc support is unconfirmed. [Anthropic](https://claude.com/blog/claude-in-chrome-generally-available), [guide](https://support.claude.com/en/articles/12902428-using-claude-in-chrome-safely)
- Chrome 136+ ignores the CDP flag on the default profile, to stop cookie theft. [Chrome blog](https://developer.chrome.com/blog/remote-debugging-port)
- Arc gets CDP only after a relaunch with a flag, which opens all his tabs to scripts. [arc-cdp-mcp](https://glama.ai/mcp/servers/chmodami/arc-cdp-mcp)
- Liaison (GradCAS) shows a reCAPTCHA when it suspects bots. [Liaison guide](https://help.liaisonedu.com/WebAdMIT_Help_Center/Documents_and_Reference_Guides/Applicant_Processing_Reference_Guide)

## How B works

The "apply browser" is Chromium with its own profile folder, `~/.config/agentic-os/apply/browser`. Kai drives it with `agent-browser` (installed) over localhost CDP. Arc stays untouched.

1. He says "Kai, open applications" and logs in himself.
2. On a page, he says "fill this page".
3. Kai reads each field's label, type and options.
4. One cheap model call maps labels to profile keys, for example "Permanent street address" to `address.line1`.
5. Local code types values, outlines filled fields green and unmapped fields orange.
6. The banner says, for example, "Filled 14 of 18 fields. 4 for you."
7. He checks, then clicks Next or says "next".
8. Kai saves the map (labels to keys, no values) in `~/brain/kai/apply_maps/`. The next school on that portal needs no model call.

## Safety rules (non-negotiable)

1. Kai never submits, pays, or ticks a certify or signature box.
2. Kai never makes, types, reads or stores passwords.
3. Kai never solves CAPTCHAs. On a CAPTCHA or login page, Kai stops and says why.
4. Code blocks clicks on buttons matching submit, pay, certify, sign, send, request or delete. The model cannot override it.
5. He reviews every page. Kai clicks Next only after his yes for that page.
6. Personal data lives in `~/.config/agentic-os/apply/profile.json`, mode 0600, outside git. Kai refuses it at any other mode.
7. Full log: `~/brain/kai/apply_log.jsonl` (time, school, URL, label, key, who clicked). Values show as length only, because `~/brain` is a git repo.

May reach the model: field labels, options and profile key names, to map fields. Country, university and degree names go only when local dropdown matching fails; they are public facts. Never sent: name, birth date, address, phone, email, passport number, scores, GPA, transcripts.

## Build order

| Block | What | Proof he can check |
|---|---|---|
| 1 (demo) | Profile file, apply browser, `apply_fill` on one page of one real portal; he clicks Next | Correct green fields; model request log has 0 hits for a canary passport number |
| 2 | Spoken "next", button block, stop on CAPTCHA or login | Kai refuses a test "Submit" button; log shows it |
| 3 | Saved page maps | Second school, same portal: filled with 0 model calls in the log |
| 4 (stretch 1) | Repeat sections ("add another degree") | Two degrees filled in order |
| 5 (stretch 2) | Second portal type | Block 1 proof on a different portal |
| 6 (stretch 3) | Transcript upload after his yes per file | File shows attached |

## Open questions

1. Which portal for block 1? Example: a Slate school's "Personal Information" page. Recommended: nearest deadline.
2. Apply browser or Arc? Example: Arc relaunched with a CDP flag. Recommended: apply browser; Arc exposes every tab.
3. May spoken "next" click Next? Recommended: yes, one yes per page.
4. Who fills `profile.json`? Example: Kai drafts education from his CV locally. Recommended: he types sensitive fields; Kai drafts the rest.
5. Should Kai fill free-text fields like "explain a gap"? Recommended: no; orange outline only.

Suggestions (not done): a deadline tracker per school.
