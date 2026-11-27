"""Spoken phrases for the phone (Part 6, spec 2026-11-23-kai-stage2-parts-6-7-design.md).

Each tool turns its own args and result text into one short phrase. Code joins the phrases into one
sentence. There is no model call and no reading of his words. Empty means tone only.
The phone speaks `spoken` and shows `say`/text on screen as before."""

MAX_WORDS = 12
UNCONFIRMED_SEND = "I pressed send, but could not check it went"
TYPED_NOT_SENT = "I typed the message but did not send it"
ASK_FALLBACK = "I have a question, see the screen"
UNSURE_FALLBACK = "Not confirmed, see the screen"
FAIL_FALLBACK = "That did not work, see the screen"
SEND_TOOLS = ("whatsapp_send", "confirm")


def _clean(text: str) -> str:
    return " ".join(str(text).replace("\n", ", ").split()).strip(" .,;:")


def _first(text: str) -> str:
    return _clean(str(text).splitlines()[0]) if str(text).strip() else ""


def _out(args: dict, out: str) -> str:
    return _first(out)


def _before_paren(args: dict, out: str) -> str:
    return _clean(_first(out).split(" (")[0].removeprefix("asked: "))


def _before_colon(args: dict, out: str) -> str:
    return _clean(_first(out).split(":")[0])


def _next_event(args: dict, out: str) -> str:
    line = _first(out)
    return line if line.lower().startswith("no events") else "next is " + line


def _claude(args: dict, out: str) -> str:
    return "started Claude on " + _clean(args.get("project", "")) if args.get("project") else _first(out)


def _send(args: dict, out: str) -> str:
    low = str(out).lower()
    if "not confirmed" in low:
        return UNCONFIRMED_SEND
    if "did not send" in low or "press return yourself" in low:
        return TYPED_NOT_SENT
    if low.startswith("okay, nothing sent"):
        return "nothing sent"
    return _first(out)


# One function per tool: (args, result text) -> phrase. A tool not listed uses its own result line.
# Plate is long, so its phrase is empty: it stays on screen and the phone plays a tone.
PHRASES = {
    "open_app": _out, "close_app": _out, "arc_open": _out, "open_url": _out, "transport": _out,
    "web_search": lambda a, o: "searched",
    "play": _before_paren,
    "claude_in_wezterm": _claude,
    "antigravity_open": lambda a, o: "opened Antigravity",
    "whatsapp_send": lambda a, o: "message is ready",
    "confirm": _send,
    "plate": lambda a, o: "",
    "add_task": lambda a, o: "task added",
    "note_to_kai": lambda a, o: "noted",
    "end_call": lambda a, o: "",
    "remember_name": _out,
    "next_event": _next_event,
    "add_event": _out,
    "mac_control": _out, "run_shortcut": _out, "timer": _out,
    "reminder": _before_colon,
    "find_file": _out,
}


def _sentence(parts: list[str]) -> str:
    text = ", ".join(p for p in parts if p)
    return text[:1].upper() + text[1:] if text else ""


def cap(text: str, fallback: str = "") -> str:
    """The sentence when it has at most 12 words, else the fallback (empty = screen only)."""
    text = _clean(text)
    return text if text and len(text.split()) <= MAX_WORDS else fallback


def for_words(say: str, fallback: str = FAIL_FALLBACK) -> str:
    """A reply that is already words (failure, question): spoken as is when short enough."""
    return cap(say, fallback)


def for_question(question: str) -> str:
    """A question that needs his answer: speak the question sentence, never the example after it.
    Cut to 12 words from the start when longer. Never the failure line."""
    q = _clean(question)
    if not q:
        return ASK_FALLBACK
    sentences = [s.strip() for s in q.replace("? ", "?\n").replace(". ", ".\n").replace("! ", "!\n").split("\n") if s.strip()]
    pick = next((s for s in sentences if s.endswith("?")), sentences[0])
    words = _clean(pick).split()
    return " ".join(words[:MAX_WORDS]) if words else ASK_FALLBACK


def for_steps(ran: list[tuple], partial: bool = False, extra: str = "") -> str:
    """Spoken sentence for the steps that ran. Caller handles the tone-only case first."""
    parts = []
    for tool, args, out in ran:
        if tool == "none":
            continue
        phrase = PHRASES.get(tool, _out)(args or {}, str(out))
        parts.append(phrase)
    if extra and "opened " in extra:
        parts.append("also opened " + _clean(extra.split("opened ", 1)[1].split(" (not")[0]))
    if partial and any(t in SEND_TOOLS for t, _, _ in ran):  # a send that is not confirmed says only that
        sent = [p for p in parts if p in (UNCONFIRMED_SEND, TYPED_NOT_SENT)]
        return sent[0] if sent else UNCONFIRMED_SEND
    return cap(_sentence(parts), UNSURE_FALLBACK if partial else "")
