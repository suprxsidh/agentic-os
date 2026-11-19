"""Writes labels.json: hand-made ground truth for scenarios 15 and 16.
Labels come from reading the project notes in the brain copy (not from engine code).
Run once. It checks that every evidence quote is really in the note.
Usage: make_labels.py <brain copy>
"""
import json
import sys
from pathlib import Path

# name: (is_game, is_utility, game quote, utility quote)
L = {
 "agentic-os": ("no", "borderline", "", "Spotify (`operate_spotify`) and iTerm (`operate_terminal`) integrations are now real `actions.py` registry entries"),
 "ai-upscaler": ("no", "yes", "", "Math-only image upscaler"),
 "air-drums": ("borderline", "no", "Webcam hand-tracking drum kit", ""),
 "anilist-continue": ("no", "borderline", "", "Unified anime/manga tracker synced via AniList"),
 "ariana-world": ("yes", "no", "A solo birthday web game", ""),
 "batterylab": ("no", "yes", "", "Self-hosted, ambient Android battery analytics app"),
 "bedrock-universe": ("no", "no", "", ""),
 "binge-butler": ("no", "yes", "", "Auto Skip Chrome extension"),
 "blue-ocean": ("no", "no", "", ""),
 "boardom": ("no", "borderline", "", "Collaborative whiteboard"),
 "brain": ("no", "no", "", ""),
 "claude-code-setup": ("no", "yes", "", "statusline / hooks / MCP tooling"),
 "coding-projects": ("no", "no", "", ""),
 "deck": ("no", "yes", "", "Fleet dashboard for all Claude Code sessions on the machine"),
 "dictation-agent": ("no", "yes", "", "Wispr-Flow-style system-wide dictation tool for macOS"),
 "emergein-ainvcf-app": ("no", "no", "", ""),
 "FinTrack": ("no", "yes", "", "ICICI SMS -> notification -> FOOD tap -> categorized txn"),
 "gesturejam": ("no", "no", "", ""),
 "ghost-town": ("yes", "no", "you walk first-person (Three.js, no bundler, vendored + import-mapped) through a murder", ""),
 "gravbox": ("borderline", "no", "Universe Sandbox-lite (browser N-body + deep-time baking)", ""),
 "guitar-app": ("no", "borderline", "", "React/TypeScript/Vite guitar tab learner"),
 "house-party": ("yes", "no", "QR-join party games, 3js", ""),
 "interviewer": ("no", "borderline", "", "Local voice-based AI interview coach"),
 "junk-drawer": ("borderline", "yes", "File-cleanup tool disguised as a 3D physics toy", "Real filesystem tool, not a pure toy"),
 "kai": ("no", "borderline", "", "Rule: Kai is his hands"),
 "masters-27": ("no", "no", "", ""),
 "nasa-space-apps": ("no", "no", "", ""),
 "onestop": ("no", "yes", "", "All-in-one Android power-user utility app"),
 "opencode-portfolio": ("no", "no", "", ""),
 "opencode-projects": ("no", "no", "", ""),
 "outlier": ("yes", "no", "Offline Android party game (social deduction, undercover style)", ""),
 "pokemon-tcg": ("borderline", "no", "Pokemon TCG Kaggle Competition", ""),
 "poketokenbar-mod": ("borderline", "borderline", "shiny and non-shiny versions of a species should count as two separate", "PokeTokenBar token-scaling mod"),
 "portfolio-website": ("no", "no", "", ""),
 "receipts": ("yes", "no", "Party quiz game that turns a friend group's", ""),
 "stride": ("no", "borderline", "", "Stride — weight-loss tracker (Android)"),
 "the-legend-of": ("yes", "no", "Terminal RPG, 5 characters", ""),
 "vault-logic": ("yes", "no", "Daily noir-heist logic-deduction game (zebra-puzzle)", ""),
 "vlm-motion-perception": ("no", "no", "", ""),
 "vyoma": ("no", "no", "", ""),
 "worlds-game": ("yes", "no", "sphere game at ~/coding-projects/worlds-game", ""),
 "yt-automator-2-0": ("no", "yes", "", "active hobby: AI channel tool"),
 "zoomed": ("yes", "no", "Party game: extreme close-up photo un-zooms over 20s", ""),
}
# vibecoded: every note is AI-built; none says hand-written. Two use a Gemini model "Argon", not Claude Code.
USER_DECIDED = {"deck", "claude-code-setup", "yt-automator-2-0"}
ARGON = {"worlds-game": "Argon wrote all code", "ariana-world": "fires parallel Gemini 4 Argon calls"}


def main(copy: Path) -> int:
    notes = {p.stem: p.read_text() for p in (copy / "projects").glob("*.md")}
    missing = set(notes) - set(L)
    extra = set(L) - set(notes)
    bad = []
    out = {}
    for name, (g, u, gq, uq) in L.items():
        for q in (gq, uq):
            if q and q not in notes.get(name, ""):
                bad.append((name, q))
        ev = {}
        if gq:
            ev["game"] = gq
        if uq:
            ev["utility"] = uq
        out[name] = {"is_game": g, "is_utility": u, "vibecoded": "yes", "evidence": ev}
        if name in USER_DECIDED:
            out[name]["user_decided"] = "Suprasidh set is_utility = yes on 2026-11-15 (was borderline)"
        if name in ARGON:
            out[name]["vibecoded_note"] = "AI-built, but with Gemini Argon, not Claude Code: " + ARGON[name]
    print("unlabeled:", sorted(missing), "no note:", sorted(extra), "quotes not found:", bad)
    if missing or extra or bad:
        return 1
    Path(__file__).with_name("labels.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for k in ("is_game", "is_utility"):
        print(k, {v: sum(1 for x in out.values() if x[k] == v) for v in ("yes", "borderline", "no")})
    print(len(out), "projects labeled")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
