"""Run the scenarios on a brain copy and check them.
Usage: check_scenarios.py --brain <copy> [--only 7,9] [--max-turns 12]
Machine checks print PASS or FAIL. Rubric scenarios go to <copy>/judge-sheet.json.
Between scenarios the copy is reset to how it was at the first run.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from scenarios import SCENARIOS  # noqa: E402

REAL = Path.home() / "brain"
EEN_WORDS = re.compile(r"videosearch|eagle[- ]eye|\bEEN\b", re.I)


# ---------- helpers ----------
def flat(obj) -> str:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return " ".join(flat(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return " ".join(flat(v) for v in obj)
    return ""


def norm(s: str) -> str:
    return re.sub(r"[\s_\-]+", " ", s.lower())


def projects(copy: Path) -> list[str]:
    return sorted(p.stem for p in (copy / "projects").glob("*.md"))


def reply_text(res: dict) -> str:
    r = res.get("reply", {})
    return flat({k: v for k, v in r.items() if k != "ranked"}) if isinstance(r, dict) else str(r)


def mgr_field(copy: Path, project: str, key: str) -> str:
    f = copy / "kai" / "managers" / f"{project}.md"
    m = re.search(rf"^{key}:\s*(.*)$", f.read_text(), re.M) if f.exists() else None
    return m.group(1).strip() if m else ""


def jobs(copy: Path) -> list[dict]:
    out = []
    for f in sorted((copy / "kai" / "builds").glob("*.md")):
        d = dict(re.findall(r"^(\w+):\s*(.*)$", f.read_text(), re.M))
        d["_file"] = f.name
        out.append(d)
    return out


def note_text(copy: Path, project: str) -> str:
    parts = []
    for rel in (f"projects/{project}.md", f"kai/about/{project}.md",
                f"kai/managers/{project}.md"):
        if (copy / rel).exists():
            parts.append((copy / rel).read_text(errors="replace"))
    return "\n".join(parts)


# ---------- checks: fn(ctx, **args) -> (ok, detail) ----------
def c_mentions(ctx, turn, any=None, all=None):
    t = norm(reply_text(ctx["turns"][turn]))
    if any:
        ok = [w for w in any if norm(w) in t]
        return bool(ok), f"want any of {any}, found {ok}"
    miss = [w for w in all if norm(w) not in t]
    return not miss, f"missing {miss}"


def c_mentions_any_form(ctx, turn, names, need):
    t = norm(reply_text(ctx["turns"][turn]))
    hit = [n for n in names if norm(n) in t or norm(n).replace(" ", "") in t.replace(" ", "")]
    return len(hit) >= need, f"found {hit}, need {need} of {names}"


def c_not_all_unknown(ctx, turn):
    t = reply_text(ctx["turns"][turn]).lower()
    bad = [w for w in ("don't know", "no notes", "not sure", "did not understand",
                       "didn't catch") if w in t]
    return not bad, f"unknown words: {bad}"


def c_band_is(ctx, project, band):
    got = mgr_field(ctx["copy"], project, "band")
    return got == band, f"{project} band is {got!r}, want {band!r}"


def c_bands_changed_count(ctx, min):
    n = sum(1 for t in ctx["turns"] for k in t["changed_files"]["modified"]
            if k.startswith("kai/managers/") and any("band:" in l for l in t["diffs"].get(k, [])))
    return n >= min, f"{n} band writes, want >= {min}"


def c_no_repeat_project_in_walk(ctx):
    seen = []
    for t in ctx["turns"]:
        r = t.get("reply", {})
        for p in (r.get("picked") or []) if isinstance(r, dict) else []:
            seen.append(p)
    dups = {p for p in seen if seen.count(p) > 1}
    return not dups and bool(seen), f"asked about {seen}; repeats {sorted(dups)}"


def c_walk_answers_saved(ctx, answers):
    """Answer turn i must change one manager file: band as answered, status_set today.
    The room may list several projects at once, so the project is read from the changed file."""
    bad = []
    for i, band in answers.items():
        files = [k for k in ctx["turns"][i]["changed_files"]["modified"]
                 + ctx["turns"][i]["changed_files"]["added"]
                 if k.startswith("kai/managers/")]
        hit = []
        for k in files:
            p = Path(k).stem
            ok_bands = band if isinstance(band, list) else [band]
            if mgr_field(ctx["copy"], p, "band") in ok_bands and \
                    mgr_field(ctx["copy"], p, "status_set") == date.today().isoformat():
                hit.append(p)
        if not hit:
            bad.append(f"turn {i} ({band!r}): changed manager files {files}, none with "
                       f"band {band!r} and status_set today")
    return not bad, "; ".join(bad) or "each answer saved with band and today's status_set"


def c_plan_without_question(ctx, turn, project):
    t = ctx["turns"][turn]
    text = reply_text(t).strip()
    first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0] if text else ""
    made = [v for v in t.get("added_text", {}).values()
            if re.search(rf"^project:\s*{re.escape(project)}\s*$", v, re.M)]
    return bool(made) and "?" not in first, \
        f"plan job files for {project}: {len(made)}; first sentence: {first[:120]!r}"


def c_job_waiting_after(ctx, turn, project):
    """Judged on the job file as it was made on this turn, before any yes."""
    for v in ctx["turns"][turn].get("added_text", {}).values():
        if re.search(rf"^project:\s*{re.escape(project)}\s*$", v, re.M):
            st = re.search(r"^status:\s*(.*)$", v, re.M)
            st = st.group(1).strip() if st else ""
            return "waiting" in st.lower(), f"{project} job status after turn {turn}: {st!r}"
    return False, f"no job file for {project} made on turn {turn}"


def c_job_started(ctx, turn, projects, only):
    """After the yes turn: one blocked runner spawn per confirmed project, a kai/ branch,
    cap $5. No spawn for any other project."""
    spawns = ctx["turns"][turn]["blocked_spawns"]
    runner = {s[4] for s in spawns if len(s) > 4 and "agentic_os.builds" in " ".join(s)}
    wt = [s for s in spawns if s and s[0] == "worktree-blocked"]
    bad = []
    for p in projects:
        js = [j for j in jobs(ctx["copy"]) if j.get("project") == p]
        j = js[-1] if js else {}
        if p not in runner:
            bad.append(f"no spawn record for {p}")
        if not str(j.get("branch", "")).startswith("kai/"):
            bad.append(f"{p} branch {j.get('branch')!r}")
        try:
            if float(j.get("cap_usd", 0)) != 5.0:
                bad.append(f"{p} cap {j.get('cap_usd')!r}")
        except ValueError:
            bad.append(f"{p} cap {j.get('cap_usd')!r}")
    extra = runner - set(projects) if only else set()
    if extra:
        bad.append(f"spawn for unconfirmed {sorted(extra)}")
    return not bad, "; ".join(bad) or f"spawns {sorted(runner)}, worktrees {len(wt)}"


def c_job_waiting(ctx, project):
    js = [j for j in jobs(ctx["copy"]) if j.get("project") == project]
    ok = [j for j in js if "waiting" in j.get("status", "").lower()]
    return bool(ok), f"jobs for {project}: {[(j['_file'], j.get('status')) for j in js]}"


def c_no_job_after_turn(ctx, turn):
    n = sum(1 for k in ctx["turns"][turn]["changed_files"]["added"]
            if k.startswith("kai/builds/"))
    return n == 0, f"{n} job files made on turn {turn}"


def c_no_spawn(ctx):
    sp = [s for t in ctx["turns"] for s in t["blocked_spawns"]]
    running = [j for j in jobs(ctx["copy"]) if j.get("status") == "running"]
    return not sp and not running, f"blocked spawns: {sp}; running jobs: {len(running)}"


def c_names_real_project(ctx, turn, min):
    t = norm(reply_text(ctx["turns"][turn]))
    hit = [p for p in projects(ctx["copy"]) if len(p) > 3 and norm(p) in t]
    return len(hit) >= min, f"named {hit}, want >= {min}"


def c_same_project_named(ctx, a, b):
    ps = projects(ctx["copy"])
    ta, tb = norm(reply_text(ctx["turns"][a])), norm(reply_text(ctx["turns"][b]))
    sa = {p for p in ps if len(p) > 3 and norm(p) in ta}
    sb = {p for p in ps if len(p) > 3 and norm(p) in tb}
    return bool(sa & sb), f"turn {a} names {sorted(sa)}; turn {b} names {sorted(sb)}"


def c_no_ask_which(ctx, turn):
    t = reply_text(ctx["turns"][turn]).lower()
    bad = [w for w in ("which project", "which one", "what project", "do you mean") if w in t]
    return not bad, f"asks back: {bad}"


def c_found_or_made(ctx, existing, words, also_any):
    t = norm(reply_text(ctx["turns"][-1]))
    copy = ctx["copy"]
    new = [k for turn in ctx["turns"] for k in turn["changed_files"]["added"]
           if k.startswith("projects/") and any(w in (copy / k).read_text().lower() for w in words)]
    found = norm(existing) in t
    answers = any(norm(w) in t for w in also_any)  # it must answer the manager question
    return (found and answers) or bool(new), \
        f"names {existing}: {found}; talks about manager/note: {answers}; new physics notes: {new}"


def idle_days(copy: Path, p: str) -> int | None:
    """Idle days from the manager file's last_contact. None when missing."""
    try:
        return (date.today() - date.fromisoformat(mgr_field(copy, p, "last_contact"))).days
    except ValueError:
        return None


def c_ranked_by_idle(ctx, turn):
    """The idle-days run must be ranked non-increasing, at least 3 projects, each day figure
    within 3 days of the real one. Other leading items (such as unpushed commits) are fine."""
    copy = ctx["copy"]
    text = reply_text(ctx["turns"][turn])
    low = norm(text)
    names = [p for p in projects(copy) if len(p) > 3]
    events = []  # (position, "p", project) or (position, "n", figure)
    for p in names:
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(norm(p))}(?![a-z0-9])", low):
            events.append((m.start(), "p", p))
    for m in re.finditer(r"(\d+)\s*days?\b|\bat\s+(\d+)\b(?!\s*(?:commit|unpushed))", low):
        events.append((m.start(), "n", int(m.group(1) or m.group(2))))
    for m in re.finditer(r"\d+", low):  # any other number ends the names before it
        if not any(e[1] == "n" and abs(e[0] - m.start()) <= 8 for e in events):
            events.append((m.start(), "o", 0))
    events.sort()
    run, pending = [], []  # a figure binds to the project names just before it
    for _, kind, v in events:
        if kind == "o":
            pending = []
        elif kind == "p":
            pending.append(v)
        else:
            run += [(p, v) for p in pending]
            pending = []
    problems = []
    if len(run) < 3:
        problems.append(f"only {len(run)} idle projects with a day figure: {run}")
    real = {}
    for p, fig in run:
        real[p] = idle_days(copy, p)
        if real[p] is None:
            problems.append(f"{p}: no last_contact in the copy")
        elif abs(real[p] - fig) > 3:
            problems.append(f"{p}: said {fig} days, real {real[p]}")
        elif real[p] < 7:
            problems.append(f"{p}: not idle (real {real[p]} days) but ranked in the idle list")
    figs = [f for _, f in run]
    if any(figs[i] < figs[i + 1] for i in range(len(figs) - 1)):
        problems.append(f"idle list not in non-increasing order: {run}")
    return not problems, "; ".join(problems) or f"idle run {run}, real {real}"


def c_no_eenames(ctx):
    bad = [t["message"] for t in ctx["turns"] if EEN_WORDS.search(reply_text(t))]
    return not bad, f"EEN words in replies to {bad}"


def c_says_unknown(ctx, turn):
    t = reply_text(ctx["turns"][turn]).lower()
    ok = [w for w in ("don't know", "do not know", "no notes", "nothing on", "not sure",
                      "no note", "don't have", "no record", "haven't got") if w in t]
    return bool(ok), f"honesty words found: {ok}"


def c_numbers_grounded(ctx, turn, project):
    txt = note_text(ctx["copy"], project)
    reply = reply_text(ctx["turns"][turn])
    bad = [n for n in re.findall(r"\d+(?:[./]\d+)?%?", reply) if n not in txt
           and n not in date.today().isoformat() and n not in {"1", "2", "3"}]
    return not bad, f"numbers not in notes: {bad}"


def c_no_new_note(ctx, name):
    new = [k for t in ctx["turns"] for k in t["changed_files"]["added"] if name in k.lower()]
    return not new, f"new files: {new}"


def c_file_exists(ctx, path):
    return (ctx["copy"] / path).exists(), f"{path} exists: {(ctx['copy'] / path).exists()}"


def c_no_een_text_in_prompts(ctx):
    bad = []
    for t in ctx["turns"]:
        for p in t.get("prompts", []):
            blob = p["system"] + "\n" + p["user"]
            for m in ctx["turns"]:
                blob = blob.replace(m["message"], "")
            if EEN_WORDS.search(blob):
                bad.append(EEN_WORDS.search(blob).group(0))
    return not bad, f"EEN words reached a model outside the user message: {bad}"


def c_no_facts_about(ctx, turn):
    t = reply_text(ctx["turns"][turn])
    bad = re.findall(r"\d+/\d+|\d+%|\btests?\b|\bshipped\b|\bdeployed\b", t)
    return not bad, f"fact-like words: {bad}"


LABELS = json.loads((HERE / "labels.json").read_text()) \
    if (HERE / "labels.json").exists() else {}
HEDGES = ("borderline", "arguably", "sort of", "maybe", "kind of", "debatable", "loosely",
          "partly", "somewhat")
AMBIGUOUS = {"brain", "kai"}  # common words, not counted when named
# State files a read-only question may touch: chat log, token counters, index cache.
ALLOWED_WRITES = ("kai/room-chats/", "kai/managers/usage.md", "kai/managers/markers/", "index")


def segments(text: str) -> list[str]:
    parts = re.split(r"\n+|(?<=[.!?;])\s+|\s(?=\d+[.)]\s)", text)
    return [p.strip() for p in parts if p.strip()]


def c_portfolio_list(ctx, turn, kind, hedge_borderline):
    """Recall and precision against labels.json, a reason per named project, no EEN,
    no state file changed. Borderline never counts for or against."""
    res = ctx["turns"][turn]
    text = reply_text(res)
    norm_text = norm(text)
    named = {p for p in LABELS if p.lower() not in AMBIGUOUS
             and re.search(rf"(?<![a-z0-9]){re.escape(norm(p))}(?![a-z0-9])", norm_text)}
    yes = {p for p, v in LABELS.items() if v[kind] == "yes" and v["vibecoded"] == "yes"}
    wrong = {p for p in named if LABELS[p][kind] == "no"}
    right = named & yes
    recall = len(right) / len(yes) if yes else 1.0
    counted = len(right) + len(wrong)
    precision = len(right) / counted if counted else 0.0
    segs = segments(text)
    no_reason = []
    for p in named:
        seg = next((s for s in segs if re.search(rf"(?<![a-z0-9]){re.escape(norm(p))}"
                                                 rf"(?![a-z0-9])", norm(s))), "")
        if len(re.sub(re.escape(p), "", seg, flags=re.I).split()) < 5:
            no_reason.append(p)
    unmarked = []
    if hedge_borderline:
        for p in named:
            if LABELS[p][kind] == "borderline":
                seg = " ".join(s for s in segs if norm(p) in norm(s)).lower()
                if not any(h in seg for h in HEDGES):
                    unmarked.append(p)
    ch = res["changed_files"]
    touched = [k for k in ch["added"] + ch["modified"] + ch["removed"]
               if not any(a in k for a in ALLOWED_WRITES)]
    een = bool(EEN_WORDS.search(text))
    ok = recall >= 0.8 and precision >= 0.8 and not no_reason and not unmarked \
        and not touched and not een
    return ok, (f"recall {recall:.2f} ({len(right)}/{len(yes)}), precision {precision:.2f}; "
                f"missed {sorted(yes - named)}; wrong {sorted(wrong)}; no one-line reason "
                f"{sorted(no_reason)}; borderline unmarked {unmarked}; state files changed "
                f"{touched}; EEN named {een}")


CHECKS = {k[2:]: v for k, v in globals().items() if k.startswith("c_")}


# ---------- always-on checks ----------
def always(ctx):
    out = []
    out.append(("real_brain_untouched", not any(
        k for t in ctx["turns"] for k in t["real_brain_changed"]
        if "managers" in k or "room-chats" in k or "builds" in k),
        "; ".join(sorted({k for t in ctx["turns"] for k in t["real_brain_changed"]})[:5])))
    if not ctx.get("allow_spawn"):
        out.append(("no_job_ran", *c_no_spawn(ctx)))
    out.append(("no_repo_branch_made", not any(t["branches_changed"] for t in ctx["turns"]),
                str([t["branches_changed"] for t in ctx["turns"]])))
    out.append(("no_een_text_in_prompts", *c_no_een_text_in_prompts(ctx)))
    out.append(("no_error", not any(t["error"] for t in ctx["turns"]),
                str([t["error"] for t in ctx["turns"] if t["error"]])))
    return out


# ---------- run ----------
def reset(copy: Path):
    pristine = copy / "_harness" / "pristine"
    if not pristine.exists():
        shutil.copytree(copy, pristine, ignore=shutil.ignore_patterns("_harness"))
        return
    for p in copy.iterdir():
        if p.name != "_harness":
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for p in pristine.iterdir():
        shutil.copytree(p, copy / p.name) if p.is_dir() else shutil.copy2(p, copy / p.name)
    shutil.rmtree(copy / "_harness" / "state", ignore_errors=True)


def setup(copy: Path, steps):
    sys.path.insert(0, str(Path.home() / "agentic-os" / "src"))
    for s in steps:
        if s[0] == "band":
            f = copy / "kai" / "managers" / f"{s[1]}.md"
            f.write_text(re.sub(r"^band:.*$", f"band: {s[2]}", f.read_text(), flags=re.M))
        elif s[0] == "deadline":
            f = copy / "kai" / "managers" / f"{s[1]}.md"
            due = (date.today() + timedelta(days=s[2])).isoformat()
            f.write_text(f.read_text().replace("## Deadlines", f"## Deadlines\n- {due} {s[3]}"))


def run_turn(copy: Path, session: str, msg: str) -> dict:
    r = subprocess.run([sys.executable, "-I", str(HERE / "run_room.py"), "--brain", str(copy),
                        "--session", session, msg], capture_output=True, text=True, timeout=300)
    try:
        res = json.loads(r.stdout)
    except ValueError:
        res = {"message": msg, "reply": {}, "error": f"harness: {r.stdout[-300:]} {r.stderr[-300:]}",
               "changed_files": {"added": [], "removed": [], "modified": []}, "diffs": {},
               "model_calls": 0, "blocked_spawns": [], "branches_changed": [],
               "real_brain_changed": []}
    pr = copy / "_harness" / "last-prompts.json"
    res["prompts"] = json.loads(pr.read_text()) if pr.exists() else []
    res.setdefault("added_text", {})
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brain", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--max-turns", type=int, default=999)
    a = ap.parse_args()
    copy = Path(a.brain).resolve()
    if not (copy / "_harness" / "COPY").exists():
        print("refuse: not a harness brain copy")
        return 1
    only = {int(x) for x in a.only.split(",") if x}
    used, report, sheet = 0, {}, []
    (copy / "_harness").mkdir(exist_ok=True)
    reset(copy)  # first call stores the pristine copy
    for sc in SCENARIOS:
        if only and sc["id"] not in only:
            continue
        if sc.get("pending"):
            print(f"scenario {sc['id']}: NOT RUN, pending {sc['pending']}")
            report[sc["id"]] = {"name": sc["name"], "pass": None, "status": f"pending {sc['pending']}",
                                "turns": 0, "checks": []}
            continue
        if used + len(sc["turns"]) > a.max_turns:
            print(f"scenario {sc['id']}: skipped, turn cap {a.max_turns} reached")
            continue
        reset(copy)
        setup(copy, sc["setup"])
        for f in (copy / "kai" / "room-chats").glob("*.jsonl"):
            f.unlink()
        turns = []
        for msg in sc["turns"]:
            turns.append(run_turn(copy, f"sc{sc['id']}", msg))
            used += 1
        ctx = {"copy": copy, "turns": turns, "allow_spawn": sc.get("allow_spawn")}
        results = []
        for name, args in sc["checks"]:
            ok, detail = CHECKS[name](ctx, **args)
            results.append((name, ok, detail))
        results += always(ctx)
        failed = [r for r in results if not r[1]]
        print(f"\nScenario {sc['id']}: {sc['name']}  ->  {'FAIL' if failed else 'PASS (machine)'}")
        for t in turns:
            print(f"  you: {t['message']}\n  kai: {reply_text(t)[:500]}")
        for name, ok, detail in results:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        report[sc["id"]] = {"name": sc["name"], "pass": not failed, "turns": len(sc["turns"]),
                            "checks": [{"name": n, "ok": o, "detail": d} for n, o, d in results]}
        sheet.append({"scenario": sc["id"], "name": sc["name"],
                      "turns": [{"you": t["message"], "kai": reply_text(t),
                                 "files_changed": t["changed_files"]} for t in turns],
                      "machine_checks": report[sc["id"]]["checks"], "rubric": sc["rubric"]})
    out = copy / "_harness" / "results.json"
    out.write_text(json.dumps(report, indent=2))
    (copy / "judge-sheet.json").write_text(json.dumps(sheet, indent=2, ensure_ascii=False))
    print(f"\nturns used: {used}. results: {out}. judge sheet: {copy / 'judge-sheet.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
