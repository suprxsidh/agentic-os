#!/usr/bin/env python3
"""Backfill ~/brain/kai/about/<project>.md. Usage: show <start> <n> | write <json-file>."""
import json, os, re, sys, glob
B = os.path.expanduser("~/brain")
SKIP = {"blue-ocean", "emergein-ainvcf-app", "eagle-eye-networks", "videosearch",
        "yt-automator-2-0", "brain", "claude-code-setup", "opencode-portfolio", "coding-projects", "opencode-projects", "usage", "markers"}
WORK = re.compile(r"eagle eye|\bEEN\b|Intern Projects|emergein", re.I)

def projects():
    names = sorted(os.path.basename(p)[:-3] for p in glob.glob(f"{B}/kai/managers/*.md"))
    return [n for n in names if n not in SKIP]

def readp(n, lim=22):
    p = f"{B}/projects/{n}.md"
    if not os.path.exists(p):
        return "(no project note)"
    lines = open(p, errors="replace").read().splitlines()[:lim]
    return "\n".join(l[:200] for l in lines)

def show(start, n):
    for p in projects()[start:start+n]:
        print(f"\n######## {p}")
        m = open(f"{B}/kai/managers/{p}.md").read()
        notes = m.split("## Notes")[-1].strip()
        print("MANAGER NOTES:", notes[:300] or "(empty)")
        print(readp(p))

def write(js):
    d = json.load(open(js))
    os.makedirs(f"{B}/kai/about", exist_ok=True)
    for k, v in d.items():
        assert k in projects(), k
        open(f"{B}/kai/about/{k}.md", "w").write(f"# {k}\n\n{v.strip()}\n")

if __name__ == "__main__":
    c = sys.argv[1]
    if c == "list": print(len(projects()), projects())
    elif c == "show": show(int(sys.argv[2]), int(sys.argv[3]))
    else: write(sys.argv[2])
