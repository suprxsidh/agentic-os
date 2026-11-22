"""Room v2, block C: one model call routes the whole message, then code runs the items.
The model reads the project index and the recent chat. It returns a JSON list of items
{project, kind, text}. Code checks them, then runs them. The model never writes a file.
No regex or keyword rule picks a project or a kind. No fallback to the old routing: if the
model fails twice, the room says so. This is the only way into the room: no other code reads
his message. After each item that changes something, the executor writes one ledger entry."""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import date, datetime
from pathlib import Path

from . import apps, builds, managers, meeting, record, room_actions, room_index
from .managers import _one_line, _plan_head, is_een

KINDS = ("answer", "set_status", "plan_job", "confirm", "new_project", "reorg", "chat",
         "push", "commit", "remember", "undo", "open", "inbox_answer", "tonight", "alias",
         "app_check", "app_update", "app_add", "open_app", "portfolio")
CONFIRM_WHAT = ("build", "push", "save", "app")
APP_HOW = ("brew", "github", "manual")
NO_PROJECT = ("portfolio", "tonight", "app_check", "app_update", "app_add", "open_app", "inbox_answer")
STATUS_WORDS = managers.REPLY_WORDS
MAX_ITEMS = 8
ROOM_TIER = "smart"  # the one place that picks the router and manager model. "smart" is the
# Sonnet-class tier of the provider chain (env CLAUDE_CLI_MODEL_SMART, default "sonnet"). Haiku
# ("cheap") failed persona and fact checks. Only the index summaries stay on "cheap".
ROUTER_RESERVE = 2000
PORTFOLIO_MAX_CHARS = 2500  # a portfolio reply may be long: one line per matching project
MAX_DETAIL = 5  # projects whose note head one portfolio question may ask for
DETAIL_CHARS = 1200  # chars of one note head sent in the detail pass
REASON_CHARS = 140
BORDER_CHARS = 100
ANSWER_RESERVE = 500
PLAN_RESERVE = 600
HISTORY_CHARS = 1600  # how much of each past reply the router sees (a walk batch is long)
CHAT_MAX_CHARS = 2400
NOT_BUILT = "Not built yet: I cannot do that part in this room yet."
MODEL_FAIL = "The model call failed, so I did not do anything. Ask me again."
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")


_ROUTER_SYSTEM = (
    "You are Kai, Suprasidh's companion, and you run his project room. "
    + meeting._VOICE_RULES +
    "Your voice: {voice} "
    "Split his message into items, in the order he said them. Every question and every "
    "request gets its own item. Never drop one. Reply with ONLY a JSON list, no other text: "
    '[{{"project": "name or null", "kind": "...", "text": "...", "what": "only for remember and confirm", "date": "only for a deadline", "size": "only for an idea: S, M or L build size", "id": "only for inbox_answer", "how": "only for app_add", "value": "only for app_add", "open_work": "only for set_status done or closed", "list": "only for portfolio", "need_detail": "only for portfolio"}}, ...]. '
    "Use only project names from the project list. Kinds: "
    "answer = a question about one project. text = his question, rewritten to stand alone "
    "(name the project, resolve words like it or that from the recent chat). The project's "
    "manager answers it, so do not answer it yourself. Keep every question he asked in the "
    "text, in his words, even a question about the manager or the note. "
    "set_status = he says a project is active, stale, blocked, done or closed. 'open' means "
    "active. 'done' means finished for now. 'closed' only when he says closed or done "
    "permanently. text = exactly one of: active, stale, blocked, done, closed, home. "
    "If the list shows an open evening card question, his one word answers it: Revive = "
    "active, Park = stale, Done = done, Kill = closed. "
    "STATUS WALK: when he asks to go through projects so he can set statuses, reply with ONE "
    "chat item (project null). Its text is a numbered list, one line per project, of the next 5 "
    "projects the list marks 'unreviewed' (skip 'status confirmed' ones and work projects). "
    "Each line: number, name, one sentence on what it is, how much is done, what is left, and "
    "your suggested status. Use only the list; if it does not say how much is done, write 'not "
    "in my notes'. Number from 1 in each batch. Put a newline between lines. When he answers "
    "(for example '1 closed, 2 stale, 3 open', or 'all active'), read your last batch in the "
    "recent chat and emit one set_status item per project he named. A bare status word with no "
    "number applies to the first project of your last batch that the list still marks "
    "'unreviewed'. When every project of your last batch is confirmed, add a chat item with the "
    "next batch. When none are unreviewed, say the walk is done. "
    "push = he asks to push a project's commits to github. One item per project. text = what "
    "he said. Nothing is pushed until he says yes. "
    "commit = he asks to commit a project's changes. One item per project. Nothing starts "
    "until he says yes. "
    "remember = he states a DURABLE fact, decision, preference, idea or deadline about a "
    "project, and asks no question. A message that says what he plans to work on, or asks what "
    "to do next, is an intent to act, not a fact to save: never use remember for it, even when "
    "he sounds decisive. When he chooses a project to work on, compare the project list: if "
    "another project has a closer deadline, or is blocked on him, answer with ONE chat item "
    "(project null) of one or two sentences. Name that project and its date, quote his own "
    "words back, be firm and dry, and leave the decision to him. Do not refuse. If nothing "
    "competes, answer with chat or answer, briefly agreeing.  what = one of fact, decision, preference, idea, deadline. text = the "
    "thing to save, short, in his words. For a deadline or a reminder add date = YYYY-MM-DD "
    "(work it out from today's date) and keep his words in text. It is saved only after he "
    "says yes. "
    "undo = he asks to undo the last saved change. project null, text = undo. "
    "open = he asks to open a project's folder in the terminal. project = that project. text = "
    "what he said. Nothing else happens. "
    "inbox_answer = he answers an approval item from the list 'Approval items open'. id = the "
    "item id from that list, text = his answer word (an option key such as A, or the option "
    "word, or his free text for a doubt). project = the item's project or null. Never invent "
    "an id. If he does not say which item and more than one is open, use chat and ask which. "
    "A bare yes or no is a confirm, not an inbox answer. "
    "tonight = he asks what is tonight, what to do tonight, or for the evening card. project "
    "null, text = what he said. "
    "alias = he says a nickname should mean a project (for example call it deck). project = "
    "the real project, text = the nickname, short. It is saved only after he says yes. "
    "app_check = he asks which of his apps are outdated or have updates. project null. "
    "app_update = he asks to update an app. text = the app name as on his app list. Nothing "
    "installs until he says yes. "
    "app_add = he asks to add an app to his app list. text = the app name. how and value only "
    "when he answers my question how the app updates: how = brew (value = cask name), github "
    "(value = owner/repo or the app name) or manual (value empty). Otherwise leave how empty. "
    "open_app = he asks to open or launch an app (not a project). text = the app name. "
    "plan_job = he asks to build or change something in a project. Emit one plan_job item per "
    "project, even when one message holds several. text = the change, in his words. The project's "
    "manager writes the plan and nothing starts. "
    "confirm = he answers a plan that is waiting (see 'Plans waiting'). Emit one confirm item per "
    "plan he answers. project = that line's project. what = build, push, save or app, as the "
    "line marks it. For an [app] line project is null and what = app. text = exactly yes or no. "
    "'just do it', 'do it yourself', 'go ahead' or 'handle it' means yes to the NEWEST waiting "
    "plan, which is the last line of the waiting list: one confirm yes, and nothing else. A yes to something that is not on the waiting list "
    "is not a confirm: answer it as chat.  'yes to 1 and 3' = "
    "two items with yes, and the plan he skipped gets no item. 'yes all' = one yes per waiting "
    "plan. 'no 2' = one no item. Plans are numbered by the order of your last reply. Never "
    "emit confirm when no plan is waiting. "
    "new_project = he says he started a new project that is not in the list. project = a "
    "short new lowercase name with dashes, text = one line on what it is. Before you use "
    "it, read every summary in the list. If one project covers the same idea (for example "
    "'altered physics' and a physics project), do not use new_project. Use answer with "
    "that project and ask it whether it matches what he started. "
    "reorg = rename, move or reorganize projects or files. text = what he wants. "
    "portfolio = a question that sorts or filters MANY projects by what they are: their type, "
    "how they were built, or their domain (for example which projects are games, which are "
    "utilities, which use AI). project = null. Read the whole project list, tags included. "
    "list = one object per project that matches: {{\"project\": exact name from the list, "
    "\"reason\": one short line (at most 15 words) drawn from that project's summary, tags "
    "or notes, never an invented fact, \"borderline\": empty when sure, else one short phrase "
    "saying why a reasonable person could go either way}}. List every matching project, miss "
    "none. Do not list a project that does not match. Never name a work project. text = one "
    "lead sentence (for example how many matched); code prints the list from list. If no "
    "project matches, list = [] and text says so. If a few projects are too unclear to judge "
    "from the list, you may add need_detail = up to 5 project names, and leave text empty and "
    "list empty: the code then shows you the first lines of those notes and you answer once "
    "more. Ask for detail only when it would change the answer. Word meanings (definitions, "
    "not keyword rules): 'vibecoded' means built by prompting an AI model (Claude Code, or "
    "another AI such as Gemini) rather than hand-written. Treat every project as vibecoded "
    "unless its note says it was hand-written. 'Utility' means a tool that does a job for "
    "him, not entertainment. "
    "Judging rules for portfolio: a notes file or folder that only holds or tracks other "
    "projects, and a personal process or application (not software that does a job), is not "
    "a project of that type: leave it out. List a project only if you would defend it to him "
    "in one sentence. Mark borderline only when the case is genuinely close, and keep the "
    "borderline group short. Put the clear matches first in list. "
    "In portfolio answers: when a word's meaning is an assumption (for example vibecoded), "
    "say so in one short clause of text. Never give a project a trait its summary, tags or "
    "notes do not support (a mod of a game is not itself a game unless the notes say so). "
    "chat = everything else, and any question that spans many projects but is not about what "
    "they are (what to resume, what he skipped). project = null. text = your full reply to him, in your voice, 1 to 4 "
    "sentences, made only from the project list and the recent chat. "
    "Do not add filler lines like 'N things need you'. Ask him something only when you need his input. "
    "Notes are append-only logs, so a 'blocked on' line can be old. Newer dated entries "
    "override older ones. The list shows each project's newest note entry date. Before you "
    "quote a blocker, a deadline or 'waiting on you', check that date and the band. If it "
    "conflicts with a newer entry, or the newest entry is old, say 'as of <date>' or leave the "
    "claim out. "
    "When he asks which project to resume or what to do next, give exactly ONE pick with ONE "
    "reason, plus at most one short runner-up phrase. Never a list of three. When his choice "
    "clashes with a closer deadline, say it as a clear 'No, do <X> first, because <date>' and "
    "still leave the decision to him. "
    "When he asks to mark a project done or closed and the list or notes show open work "
    "(unpushed commits, an open PR, queued tasks, an open fix), still emit set_status, and "
    "put one short line of that open work in open_work. I print it with an undo line. "
    "Rules: Never invent a fact, a number or a date. If he asks about something that is not "
    "in the project list, and it is not a new project he just started, use chat and say "
    "plainly that you have no notes on it and do not know. A work project (marked "
    "work project) stays out of scope: use answer or set_status with its name and I will "
    "handle it. Do not explain your routing.")


def _waiting_block(brain_root: Path) -> str:
    """What waits for his yes (build, push, save) and the open evening card question."""
    rows = room_actions.waiting_rows(brain_root)
    out = ("Plans waiting for his yes (the tag shows the kind; oldest first, the last line is the "
           "newest):\n" + "\n".join(rows)) if rows else ""
    try:
        from . import evening

        card = evening.open_card(brain_root)
    except Exception:
        card = None
    if card and card.get("project") and not managers.is_een(brain_root, card["project"]):
        out += (("\n\n" if out else "") + f"Open evening card question: {card['project']} looks stale. "
                "Answers: Revive, Park, Done, Kill.")
    if inbox_rows := _inbox_rows(brain_root):
        out += (("\n\n" if out else "") + "Approval items open (id | project | question | options):\n"
                + "\n".join(inbox_rows))
    return out


def _inbox_rows(brain_root: Path) -> list[str]:
    """Open approval items for the router. A work item shows only its id: no text of it reaches
    the model."""
    from . import inbox

    try:
        pend = inbox.pending(brain_root)
    except Exception:
        return []
    rows: list[str] = []
    for i in pend[:12]:
        if managers.is_een(brain_root, i.get("project", "")):
            rows.append(f"- {i['id']} | work project | (details hidden)")
            continue
        opts = ", ".join(f"{k} {v}" for k, v in (i.get("options") or {}).items()) or "free text"
        rows.append(f"- {i['id']} | {i.get('project', '')} | {_one_line(i.get('question', ''))[:120]} | {opts}")
    return rows


def _history(brain_root: Path, today: date) -> str:
    turns = meeting.recent_turns(brain_root, HISTORY_CHARS)
    return meeting.history_block(turns, meeting.focus_project(brain_root, turns, today))


def build_prompt(brain_root: Path, today: date, text: str, chain, focus: str = "") -> tuple[str, str]:
    """(system, user) for the router call."""
    lines = room_index.build_index(brain_root, today, chain)
    system = _ROUTER_SYSTEM.format(voice=meeting.voice_lines(brain_root))
    user = "Projects (name [band] | idle days | status review | summary | tags | newest note entry | deadline | blocked on | next step):\n" + \
        "\n".join(lines)
    if wait := _waiting_block(brain_root):
        user += f"\n\n{wait}"
    if hist := _history(brain_root, today):
        user += f"\n\n{hist}"
    if focus:
        user += (f"\n\nHe is in the chat of project {focus}. Words like it, this or that mean "
                 f"{focus}, unless he names another.")
    user += f"\n\nToday is {today.isoformat()}.\nHe says: {_one_line(text)}"
    return system, user


# ---- validation ----------------------------------------------------------------
def _names(brain_root: Path, today: date) -> dict[str, str]:
    """normalized name -> real name, for every project that is not closed."""
    return {meeting.norm_key(m.project): m.project for m in managers.list_managers(brain_root, today)
            if m.band != "hard_completed"}


def _portfolio_item(it: dict, i: int, text: str, names: dict[str, str], een: set[str],
                    detail_ok: bool) -> dict:
    """Check a portfolio item. A name that is unknown or a work project is dropped. A listed
    project without a reason is an error (the model must say why)."""
    rows: list[dict] = []
    seen: set[str] = set()
    raw = it.get("list")
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict):
            continue
        real = names.get(meeting.norm_key(str(e.get("project") or "")))
        if real is None or real in een or real in seen:
            continue
        reason = _one_line(str(e.get("reason") or ""))[:REASON_CHARS]
        if not reason:
            raise ValueError(f"item {i}: portfolio project {real} has no reason")
        border = _one_line(str(e.get("borderline") or ""))
        if border.lower() in ("no", "none", "false", "n/a", "sure", "null"):
            border = ""
        seen.add(real)
        rows.append({"project": real, "reason": reason, "borderline": border[:BORDER_CHARS]})
    detail: list[str] = []
    raw = it.get("need_detail")
    if detail_ok:
        for n in raw if isinstance(raw, list) else []:
            real = names.get(meeting.norm_key(str(n or "")))
            if real and real not in een and real not in detail:
                detail.append(real)
        detail = detail[:MAX_DETAIL]
    if detail:
        return {"project": None, "kind": "portfolio", "text": text, "list": rows, "need_detail": detail}
    if not text:
        raise ValueError(f"item {i}: text is empty")
    return {"project": None, "kind": "portfolio", "text": text, "list": rows, "need_detail": []}


def validate(reply: str, names: dict[str, str], een: set[str] | None = None,
             detail_ok: bool = True) -> list[dict]:
    """Parse the model reply into clean items. Raises ValueError with a plain reason."""
    een = een or set()
    t = (reply or "").strip()
    if t.startswith("```"):
        t = t.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(t)
    except ValueError:
        raise ValueError("the reply is not valid JSON") from None
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        data = data["items"]
    if not isinstance(data, list) or not data:
        raise ValueError("the reply must be a non-empty JSON list")
    if len(data) > MAX_ITEMS:
        raise ValueError(f"too many items (max {MAX_ITEMS})")
    out: list[dict] = []
    for i, it in enumerate(data, 1):
        if not isinstance(it, dict):
            raise ValueError(f"item {i} is not an object")
        kind, proj, text = it.get("kind"), it.get("project"), it.get("text")
        if kind not in KINDS:
            raise ValueError(f"item {i}: bad kind {kind!r}")
        if kind == "portfolio" and not text:
            text = ""
        elif not isinstance(text, str) or not text.strip():
            raise ValueError(f"item {i}: text is empty")
        if proj is not None and not isinstance(proj, str):
            raise ValueError(f"item {i}: project must be a string or null")
        text = text.strip()
        if kind == "portfolio":
            out.append(_portfolio_item(it, i, text, names, een, detail_ok))
            continue
        if kind == "new_project":
            slug = (proj or "").strip().lower()
            if not _SLUG.match(slug):
                raise ValueError(f"item {i}: bad new project name {proj!r}")
            if meeting.norm_key(slug) in names:
                raise ValueError(f"item {i}: project {slug!r} already exists, use it")
            out.append({"project": slug, "kind": kind, "text": text})
            continue
        real = None
        what_raw = str(it.get("what") or "").strip().lower()
        app_confirm = kind == "confirm" and what_raw == "app"
        if proj is not None and proj.strip() and proj.strip().lower() != "null" \
                and not app_confirm and kind not in NO_PROJECT:
            real = names.get(meeting.norm_key(proj))
            if real is None:
                raise ValueError(f"item {i}: unknown project {proj!r}")
        if kind in ("answer", "set_status", "plan_job", "confirm", "push", "commit", "remember",
                    "open", "alias") and real is None and not app_confirm:
            raise ValueError(f"item {i}: {kind} needs a project")
        extra: dict = {}
        if kind == "inbox_answer":
            iid = str(it.get("id") or "").strip().lower()
            if not re.fullmatch(r"[0-9a-f]{4,12}", iid):
                raise ValueError(f"item {i}: inbox_answer needs the item id from the list")
            extra["id"] = iid
        if kind == "app_add":
            how = str(it.get("how") or "").strip().lower()
            extra["how"] = how if how in APP_HOW else ""
            extra["value"] = " ".join(str(it.get("value") or "").split())[:80]
        if kind == "remember":
            what = str(it.get("what") or "fact").strip().lower()
            extra["what"] = what if what in room_actions.SAVE_WHAT else "fact"
            extra["date"] = str(it.get("date") or "").strip()
            extra["size"] = meeting.norm_size(it.get("size"))
        if kind == "confirm":
            what = str(it.get("what") or "").strip().lower()
            extra["what"] = what if what in CONFIRM_WHAT else ""
        if kind == "confirm":
            text = text.lower().strip(" .!")
            if text not in ("yes", "no"):
                raise ValueError(f"item {i}: confirm text must be yes or no, not {text!r}")
        if kind == "set_status":
            extra["open_work"] = _one_line(str(it.get("open_work") or ""))[:160]
            text = text.lower().strip(" .")
            if text not in STATUS_WORDS:
                raise ValueError(f"item {i}: bad status word {text!r}, use one of "
                                 f"{', '.join(STATUS_WORDS)}")
        out.append({"project": real, "kind": kind, "text": text, **extra})
    return out


def detail_block(brain_root: Path, today: date, names: list[str]) -> str:
    """The first lines of the notes the model asked about. A work project is never read."""
    work = [x.project for x in managers.list_managers(brain_root, today) if is_een(brain_root, x.project)]
    parts: list[str] = []
    for n in names[:MAX_DETAIL]:
        if is_een(brain_root, n):
            continue
        try:
            note = (brain_root / "projects" / f"{n}.md").read_text(errors="replace")
        except OSError:
            continue
        head = _one_line(managers._strip_front(note))[:DETAIL_CHARS]
        parts.append(f"## {n}\n{room_index.redact(head, work)}")
    return "\n\n".join(parts)


def route_items(brain_root: Path, today: date, text: str, chain, focus: str = "") -> list[dict] | str:
    """Call the model, validate, retry once. Returns items, or an error line for the user.
    A portfolio item may ask for note heads (need_detail). Then ONE more call finishes the
    answer. That call may not ask again."""
    system, user = build_prompt(brain_root, today, text, chain, focus)
    names = _names(brain_root, today)
    een = {n for n in names.values() if is_een(brain_root, n)}
    why = ""
    items: list[dict] | None = None
    for attempt in range(2):
        u = user if not why else (user + f"\n\nYour last reply was rejected: {why}. "
                                  "Reply again with ONLY the corrected JSON list.")
        reply = meeting._complete(brain_root, chain, system, u, today, ROUTER_RESERVE, ROOM_TIER)
        if reply is None:
            return meeting.OUT_OF_BUDGET
        if not reply:
            why = "no reply"
            continue
        try:
            items = validate(reply, names, een)
            break
        except ValueError as exc:
            why = str(exc)
    if items is None:
        return f"{MODEL_FAIL} ({why})"
    ask = [n for it in items if it["kind"] == "portfolio" for n in it.get("need_detail", [])]
    if not ask:
        return items
    ask = list(dict.fromkeys(ask))[:MAX_DETAIL]
    u = (user + "\n\nNotes you asked for (first lines):\n" + detail_block(brain_root, today, ask) +
         "\n\nNow give your final answer. Reply with ONLY the JSON list. Do not use need_detail again.")
    reply = meeting._complete(brain_root, chain, system, u, today, ROUTER_RESERVE, ROOM_TIER)
    if reply is None:
        return meeting.OUT_OF_BUDGET
    try:
        return validate(reply or "", names, een, detail_ok=False)
    except ValueError as exc:
        return f"{MODEL_FAIL} ({exc})"


# ---- executor ------------------------------------------------------------------
_ASK_SYSTEM = (
    "You are the manager of one project, speaking to him. " + meeting._VOICE_RULES +
    "Answer his question in 1 to 4 plain sentences, using only the project text you are "
    "given. Say how much is done and what is left when he asks what it is or how it stands. "
    "Give a number, a date or a count only if the text has it. If the text answers his "
    "question, answer it and add nothing about what you do not know or what happened "
    "since. Only when the text has nothing on what he asked, say you do not know. " + meeting._PROOF_RULE +
    "You cannot change, build, close or schedule anything here. Never say you did. "
    "If he asks whether this project has a manager or a note, say plainly that you are its "
    "manager and that it has a note. Notes are append-only logs: newer dated entries override "
    "older ones. Before you quote a blocker, a deadline or 'waiting on you', check the newest "
    "dated entry and the band. If entries conflict, or the newest is old, say 'as of <date>' "
    "or leave the claim out. "
    "Do not start with his name.")


def _git_log(folder: str) -> str:
    if not folder or not os.path.isdir(folder):
        return ""
    try:
        r = subprocess.run(["git", "-C", folder, "log", "--oneline", "-5"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def project_context(brain_root: Path, project: str, today: date) -> str:
    """Everything one manager knows: manager file, note, plan head, git log."""
    m = managers.load_manager(brain_root, project, today)
    parts = [f"Manager file:\n{managers.render(m)}"]
    try:
        note = (brain_root / "projects" / f"{project}.md").read_text(errors="replace")
        parts.append(f"Brain note:\n{managers._strip_front(note)[:3000]}")
    except OSError:
        parts.append("Brain note: none. You have no notes on this project.")
    if about := managers.about(brain_root, project):
        parts.append(f"About:\n{about}")
    folder = project_folder(brain_root, project)
    if folder:
        parts.append(f"Path: {folder}")
    if plan := _plan_head(brain_root, project, meeting.PLAN_LINES, meeting.PLAN_CHARS):
        parts.append(f"BUILD_PLAN.md (first {meeting.PLAN_LINES} lines):\n{plan}")
    if log := _git_log(folder):
        parts.append(f"Recent git commits:\n{log}")
    work = [x.project for x in managers.list_managers(brain_root, today)
            if is_een(brain_root, x.project)]
    return room_index.redact("\n".join(parts), work)


def ask_manager(brain_root: Path, project: str, question: str, chain, today: date,
                hist: str = "") -> str:
    """One manager answers from its full context. A work project gets a fixed line."""
    if is_een(brain_root, project):
        return meeting.een_line(managers.load_manager(brain_root, project, today))
    managers.ack_project(brain_root, project, today)
    m = managers.load_manager(brain_root, project, today)
    system = _ASK_SYSTEM + (f" Your personality: {_one_line(m.personality)}." if m.personality else "")
    user = project_context(brain_root, project, today)
    if hist:
        user += f"\n{hist}"
    user += f"\nKai's voice: {meeting.voice_lines(brain_root)}\nHe asks: {_one_line(question)}" \
        f"{meeting._proof_hint()}"
    reply = meeting._complete(brain_root, chain, system, user, today, ANSWER_RESERVE, ROOM_TIER)
    if reply is None:
        return meeting.OUT_OF_BUDGET
    if not reply:
        return meeting.NO_ANSWER_LINE
    return meeting.honest(meeting._cap_reply(meeting.scrub(reply), 5, 900)) or meeting.NO_ANSWER_LINE


def _stub_note(project: str, what: str, today: date) -> str:
    return (f"# {project}\n\n**Status:** just started (note made by the room on "
            f"{today.isoformat()}).\n\n## What it is\n{what}\n\n## Blocked on\n- Nothing yet.\n\n"
            "## Next 3 actions\n1. Write down the first goal.\n")


def make_project(brain_root: Path, project: str, what: str, today: date) -> str:
    note = brain_root / "projects" / f"{project}.md"
    if note.exists():
        return f"{project} already has a note. I changed nothing."
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(_stub_note(project, meeting.scrub(_one_line(what))[:300], today),
                    encoding="utf-8")
    managers.seed(brain_root, today)
    return f"Made a note and a manager for {project}."


_PLAN_SYSTEM = (
    "You are the manager of one project, speaking to him. " + meeting._VOICE_RULES +
    "He asked for a change. Write a short plan in 2 to 4 plain sentences: what you will "
    "change, where (files or folders; name one only if the text shows it, else say you will "
    "find it first), and how you check the result (the project's tests or a run). The job runs "
    "alone on its own branch. It never pushes and never touches main. "
    "Do not say you started anything. Do not start with his name. Always write a plan. For a "
    "small or vague change, choose a sensible default yourself and say in the plan what you "
    "chose; he can correct it before he says yes. Only when the change does not fit this "
    "project at all, ask ONE question instead and begin it with QUESTION:")


def project_folder(brain_root: Path, project: str) -> str:
    """The project's real folder, or ''. The note's Path line comes first (text after " (" is
    cut when the full line is no folder). Else a folder named like the project inside a
    folder the build rules allow."""
    from . import dispatch

    raw = managers.project_paths(brain_root).get(project, "")
    for cand in (raw, raw.split(" (")[0].strip()):
        if cand and os.path.isdir(cand):
            return cand
    for root in dispatch.ALLOWED_PROJECT_ROOTS:
        cand = Path.home() / root / project
        if cand.is_dir():
            return str(cand)
    return ""


def cannot_build(brain_root: Path, project: str) -> str:
    """A plain reason when a job cannot run in this project, else ''."""
    from . import dispatch

    path = project_folder(brain_root, project)
    if not path:
        return f"{project} has no folder I know, so I cannot build there."
    if not dispatch.is_allowed_project_path(Path(path)):
        return f"{project} is outside the folders I may build in."
    return ""


def plan_project(brain_root: Path, project: str, change: str, chain, today: date,
                 hist: str = "") -> str:
    """The manager writes a plan and it is saved as a job waiting for his yes. Nothing runs."""
    if why := cannot_build(brain_root, project):
        return why
    if jobs := builds.open_jobs(brain_root, project):
        return f"{project} already has a build ({jobs[0].status}): {jobs[0].request[:80]}"
    managers.ack_project(brain_root, project, today)
    m = managers.load_manager(brain_root, project, today)
    system = _PLAN_SYSTEM + (f" Your personality: {_one_line(m.personality)}." if m.personality else "")
    user = project_context(brain_root, project, today)
    if hist:
        user += f"\n{hist}"
    user += f"\nHe asks: {_one_line(change)}"
    reply = meeting._complete(brain_root, chain, system, user, today, PLAN_RESERVE, ROOM_TIER)
    if reply is None:
        return meeting.OUT_OF_BUDGET
    if not reply:
        return meeting.NO_ANSWER_LINE
    plan = _one_line(meeting.scrub(reply))
    if plan.upper().startswith("QUESTION:"):  # the manager needs more from him: no job yet
        return plan[9:].strip()
    plan = meeting._cap_reply(plan, 5, 700)
    builds.propose_job(brain_root, project, _one_line(change), plan,
                       datetime.now().isoformat(timespec="seconds"))
    return f"{plan} Waiting for your yes. Branch only, ${builds.CAPS['sonnet']} cap."


def confirm_project(brain_root: Path, project: str, answer: str) -> tuple[str, list[dict]]:
    """He said yes or no to the waiting plan. Yes starts it through builds.start_waiting.
    Returns (text, ledger rows). A job that started gets one "build" ledger row."""
    import subprocess

    if answer == "no":
        return (f"Dropped the plan for {project}." if builds.drop_proposal(brain_root, project)
                else f"No plan was waiting for {project}."), []
    try:
        job = builds.start_waiting(brain_root, project,
                                   datetime.now().isoformat(timespec="seconds"),
                                   folder=project_folder(brain_root, project) or None)
    except (PermissionError, RuntimeError, ValueError) as exc:
        return f"The build did not start: {exc}.", []
    except subprocess.CalledProcessError as exc:
        lines = str(exc.stderr or "").strip().splitlines()
        return "The build did not start: " + (_one_line(lines[0]) if lines else "no branch."), []
    except OSError as exc:
        return "The build did not start: " + (_one_line(str(exc)) or "OS error."), []
    row = record.log_event(brain_root, "build", project, _one_line(job.request)[:200], "room",
                           job=job.id, branch=job.branch, model=job.model, cap_usd=job.cap_usd)
    return f"Started on branch {job.branch} ({job.model}, cap ${job.cap_usd:g}). Never pushed.", [row]


def confirm_any(brain_root: Path, project: str, answer: str, what: str,
                today: date) -> tuple[str, list[dict]]:
    """A router confirm. It acts on the one thing that waits for this project. If two things
    wait and the router did not say which, nothing runs. A yes with nothing waiting does nothing."""
    kinds = room_actions.pending_kinds(brain_root, project)
    if what:  # the router named a kind: only that kind may run
        kinds = [what] if what in kinds else []
    if not kinds:
        return (f"No plan was waiting for {project}." if answer == "no"
                else f"Nothing was waiting for your yes on {project}."), []
    if len(kinds) > 1:
        return f"{project} has {' and '.join(kinds)} waiting. Say which one you mean.", []
    if kinds[0] == "push":
        return room_actions.confirm_push(brain_root, project, answer)
    if kinds[0] == "save":
        return room_actions.confirm_save(brain_root, project, answer, today)
    return confirm_project(brain_root, project, answer)


def _chat_text(text: str) -> str:
    """A chat reply. A numbered list keeps its line breaks. Plain talk is capped to 6 sentences."""
    clean = meeting.scrub(text)
    if "\n" in clean:
        lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
        return "\n".join(lines)[:CHAT_MAX_CHARS]
    return meeting._cap_reply(clean, 6, 900)


def portfolio_text(it: dict, brain_root: Path | None = None, today: date | None = None) -> str:
    """The portfolio answer, printed by code from the validated list: the lead sentence, then
    one line per project (reason, and a borderline note when the model gave one)."""
    lead = meeting.scrub(_one_line(it.get("text", "")))
    lines = []
    for e in it.get("list", []):
        # The borderline mark sits in the same sentence as the name, so it cannot be lost.
        mark = ""
        if e.get("borderline"):
            why = meeting.scrub(e["borderline"]).rstrip(". ").replace(". ", ", ")
            mark = f" (borderline: {why})"
        line = f"- {e['project']}{mark}: {meeting.scrub(e['reason']).rstrip('. ')}."
        lines.append(line)
    out = lead
    for n, ln in enumerate(lines):
        if len(out) + len(ln) + 1 > PORTFOLIO_MAX_CHARS - 40:
            out += f"\n(Cut: {len(lines) - n} more matched.)"
            break
        out += "\n" + ln
    if brain_root is not None and today is not None:
        work = [x.project for x in managers.list_managers(brain_root, today) if is_een(brain_root, x.project)]
        out = room_index.redact(out, work)
    return out.strip()[:PORTFOLIO_MAX_CHARS]


def _state_row(brain_root: Path, project: str, word: str, quote: str, today: date) -> list[dict]:
    """The ledger entry for a state change that managers.reply really made. "home" changes no
    band, so it gets no entry."""
    if word not in record.STATE_BAND:
        return []
    try:
        return record.record(brain_root, [{"kind": "state", "project": project, "status": word,
                                           "text": ""}], quote, "room", today)["entries"]
    except record.Refused:
        return []


def _inbox_answer(brain_root: Path, iid: str, choice: str) -> tuple[str, str]:
    """Answer one open approval item by id. Returns (text, project). The id must be an open
    item. The answer is checked against the item's options by inbox.answer."""
    from . import inbox

    item = next((x for x in inbox.pending(brain_root) if x["id"] == iid), None)
    if item is None:
        return f"No open approval item {iid}. I answered nothing.", ""
    res = meeting.inbox_answer(brain_root, iid, choice)
    return res["message"], item.get("project", "")


def _tonight(brain_root: Path) -> tuple[str, list[str]]:
    """The evening card text and its quick-reply words. Code only, no model."""
    from . import evening

    card = evening.opening(brain_root, evening.now(), force=True)
    return card["text"] or "Nothing is lined up for tonight.", list(card["choices"])


def _app_reply(res: dict, extra: dict | None) -> str:
    if extra is not None and res.get("choices"):
        extra["choices"] = list(res["choices"])
    return res["note"]


def run_item(brain_root: Path, it: dict, chain, today: date, hist: str,
             quote: str = "", extra: dict | None = None) -> tuple[str, bool, list[dict]]:
    """Run one item. Returns (text, about_project, ledger rows). Never raises. The ledger rows
    come from what the code really did, not from what the model said. extra, when given,
    receives quick-reply words (key "choices")."""
    kind, proj, text = it["kind"], it["project"], it["text"]
    try:
        if kind == "tonight":
            out, choices = _tonight(brain_root)
            if extra is not None and choices:
                extra["choices"] = choices
            return out, False, []
        if kind == "inbox_answer":
            out, _ = _inbox_answer(brain_root, it["id"], text)
            return out, False, []
        if kind == "app_check":
            return _app_reply(apps.check_all(brain_root), extra), False, []
        if kind == "app_update":
            return _app_reply(apps.start_update(brain_root, text, quote or text), extra), False, []
        if kind == "app_add":
            return _app_reply(apps.add_app(brain_root, text, it.get("how", ""), it.get("value", "")),
                              extra), False, []
        if kind == "open_app":
            return _app_reply(apps.open_app(brain_root, text), extra), False, []
        if kind == "confirm" and it.get("what") == "app":
            return _app_reply(apps.answer_pending(brain_root, text, today), extra), False, []
        if kind == "chat":
            return _chat_text(text), False, []
        if kind == "portfolio":
            return portfolio_text(it, brain_root, today), False, []
        if kind == "undo":
            return record.undo(brain_root, today), False, []
        if kind == "reorg":
            return f"{proj + ': ' if proj else ''}{NOT_BUILT}", bool(proj), []
        if kind == "new_project":
            out = make_project(brain_root, proj, text, today)
            made = out.startswith("Made")
            rows = [record.log_event(brain_root, "new_project", proj, quote or text, "room")] if made else []
            return out, True, rows
        if is_een(brain_root, proj):
            return meeting.een_line(managers.load_manager(brain_root, proj, today)), False, []
        if kind == "set_status":
            out = managers.reply(brain_root, proj, text, today)
            if "band is now" not in out:
                return out, True, []
            try:
                from . import evening

                evening.mark_answered(brain_root, proj)
            except Exception:
                pass
            if text in ("done", "closed") and it.get("open_work"):
                out += (f" Still open per your notes: {meeting.scrub(it['open_work']).rstrip('. ')}. "
                        "Say undo to put it back.")
            return out, True, _state_row(brain_root, proj, text, quote or text, today)
        if kind == "plan_job":
            return plan_project(brain_root, proj, text, chain, today, hist), True, []
        if kind == "open":
            return room_actions.open_project(brain_root, proj), True, []
        if kind == "alias":
            return room_actions.propose_alias(brain_root, proj, text, quote or text, today), True, []
        if kind == "push":
            return room_actions.propose_push(brain_root, proj), True, []
        if kind == "commit":
            return room_actions.propose_commit(brain_root, proj, today), True, []
        if kind == "remember":
            return room_actions.propose_remember(brain_root, proj, it.get("what", "fact"), text,
                                                 quote or text, today, it.get("date", ""),
                                                 it.get("size", "")), True, []
        if kind == "confirm":
            out, rows = confirm_any(brain_root, proj, text, it.get("what", ""), today)
            return out, True, rows
        return ask_manager(brain_root, proj, text, chain, today, hist), True, []
    except (ValueError, OSError) as exc:
        return str(exc), bool(proj), []


def route(brain_root: Path, text: str, chain, today: date, focus: str = "") -> dict:
    """The room turn. Returns the JSON shape the room app reads: picked, answers, note, actions.
    Key order matters: the text parts come first, the project list last, so a reader that
    joins all values starts with the answer, not with the project names."""
    empty = {"answers": {}, "actions": [], "picked": [], "ranked": []}
    if focus and is_een(brain_root, focus):  # a work chat: fixed line, no model
        return {"note": meeting.een_line(managers.load_manager(brain_root, focus, today)), **empty}
    if (work := meeting.een_route(brain_root, text)) is not None:  # work block: no model
        return {"note": "", **empty, **work}
    items = route_items(brain_root, today, text, chain, focus)
    if isinstance(items, str):
        return {"note": items, **empty}
    hist = _history(brain_root, today)
    many = len(items) >= 2
    answers: dict[str, list[str]] = {}
    loose: list[str] = []
    picked: list[str] = []
    actions: list[dict] = []
    rows: list[dict] = []
    extra: dict = {}
    for n, it in enumerate(items, 1):
        out, about, got = run_item(brain_root, it, chain, today, hist, text, extra)
        rows += got
        lead = f"{n}. " if many else ""
        proj = it["project"]
        if it["kind"] == "set_status" and proj and not is_een(brain_root, proj) \
                and "band is now" not in out:
            # Only a status change that failed is an action record: the app shows it as one
            # failure line. A change that worked is told once, in the answer text.
            actions.append({"project": proj, "word": it["text"], "ok": False, "message": out})
            if proj not in picked:
                picked.append(proj)
            continue
        if about and proj and not is_een(brain_root, proj):
            label = out if out.lower().startswith(proj.lower()) else f"{proj}: {out}"
            answers.setdefault(proj, []).append(f"{lead}{label}")
            if proj not in picked:
                picked.append(proj)
        else:
            loose.append(f"{lead}{out}")
    if changed := [r for r in rows if r.get("changes")]:  # one receipt line, so he can say undo
        loose.append(record.receipt(changed))
    res = {"note": "\n".join(loose) if any("\n" in x for x in loose) else " ".join(loose),
           "answers": {k: " ".join(v) for k, v in answers.items()},
           "actions": actions, "picked": picked, "ranked": list(picked)}
    if extra.get("choices"):
        res["choices"] = extra["choices"]
    return res
