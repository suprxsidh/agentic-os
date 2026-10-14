import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_LINE_RE = re.compile(r"^- \[( |m|x)\] (.+?) \| key=(\S+)(?:\s+surfaced=(\d{4}-\d{2}-\d{2}))?(?:\s+count=(\d+))?(?:\s+until=(\d{4}-\d{2}-\d{2}))?\s*$")
_STATUS = {" ": "open", "m": "muted", "x": "done"}
_MARK = {"open": " ", "muted": "m", "done": "x"}


@dataclass
class Loop:
    key: str
    text: str
    status: str = "open"
    surfaced: date | None = None
    count: int = 0
    until: date | None = None  # hard deadline; open loops past it expire


def _path(brain_root: Path) -> Path:
    return brain_root / "kai" / "loops.md"


def read_loops(brain_root: Path) -> list[Loop]:
    path = _path(brain_root)
    if not path.exists():
        return []
    loops = []
    for line in path.read_text().splitlines():
        m = _LINE_RE.match(line.strip())
        if not m:
            continue  # headers/blank/hand-scribbles fine, silently skip
        mark, text, key, surfaced, count, until = m.groups()
        loops.append(
            Loop(
                key=key,
                text=text.strip(),
                status=_STATUS[mark],
                surfaced=date.fromisoformat(surfaced) if surfaced else None,
                count=int(count) if count else 0,
                until=date.fromisoformat(until) if until else None,
            )
        )
    return loops


def write_loops(brain_root: Path, loops: list[Loop]) -> None:
    path = _path(brain_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Open loops\n"]
    for l in loops:
        meta = f" | key={l.key}"
        if l.surfaced:
            meta += f" surfaced={l.surfaced.isoformat()}"
        if l.count:
            meta += f" count={l.count}"
        if l.until:
            meta += f" until={l.until.isoformat()}"
        lines.append(f"- [{_MARK[l.status]}] {l.text}{meta}\n")
    path.write_text("".join(lines))


def sync_open_loops(brain_root: Path, items: list[tuple[str, str]]) -> None:
    loops = read_loops(brain_root)
    by_key = {l.key: l for l in loops}
    for key, text in items:
        if key in by_key:
            if by_key[key].status == "open":
                by_key[key].text = text
        else:
            by_key[key] = Loop(key, text)
    write_loops(brain_root, list(by_key.values()))


def expire_loops(brain_root: Path, today: date) -> list[str]:
    """Close open loops whose `until=` deadline is before today. Returns the
    expired keys. A dead date must never be nagged about."""
    loops = read_loops(brain_root)
    expired = [l for l in loops if l.status == "open" and l.until and l.until < today]
    for l in expired:
        l.status = "done"
    if expired:
        write_loops(brain_root, loops)
    return [l.key for l in expired]


def mute_loop(brain_root: Path, fragment: str) -> str:
    loops = read_loops(brain_root)
    frag = fragment.lower()
    matches = [l for l in loops if l.status == "open" and (frag in l.key.lower() or frag in l.text.lower())]
    if len(matches) != 1:
        raise ValueError(
            f"mute_loop expected 1 open loop matching {fragment!r}"
            + (f": {', '.join(l.key for l in matches)}" if matches else "")
        )
    matches[0].status = "muted"
    write_loops(brain_root, loops)
    return matches[0].text


def pick_for_brief(loops: list[Loop], scores: dict[str, float], k: int = 5) -> list[Loop]:
    eligible = [l for l in loops if l.status == "open"]
    eligible.sort(key=lambda l: (l.surfaced or date.min, -scores.get(l.key, 0.0)))
    return eligible[:k]


def mark_surfaced(brain_root: Path, keys: list[str], today: date) -> None:
    loops = read_loops(brain_root)
    for l in loops:
        if l.key in keys:
            l.surfaced = today
            l.count += 1
    write_loops(brain_root, loops)
