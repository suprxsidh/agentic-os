#!/usr/bin/env bash
# Safe private backup of ~/brain. Exports a filtered copy, scans it, commits to a fresh repo.
# Pushes only if remote "origin" exists AND BRAIN_BACKUP_PUSH=1. Never creates a repo.
set -euo pipefail

SRC="${BRAIN_SRC:-$HOME/brain}"
EXPORT="${BRAIN_EXPORT:-$HOME/brain-backup-export}"
EXCLUDES="$(cd "$(dirname "$0")" && pwd)/brain_backup_exclude.txt"
MAX_SIZE="2M"

STAGE="$(mktemp -d "$HOME/.brain-backup-stage.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

# Refuse to run with under 20 GB free.
free_kb=$(df -k "$HOME" | awk 'NR==2{print $4}')
if [ "$free_kb" -lt $((20*1024*1024)) ]; then echo "abort: under 20 GB free"; exit 1; fi

# 1. Export into a scratch stage, then sync the stage to the export dir (keeps export/.git).
rsync -a --max-size="$MAX_SIZE" --exclude-from="$EXCLUDES" "$SRC"/ "$STAGE"/

# 2. Scans (file names only, never matched text).
flag_secret="$STAGE/../.flag_secret.$$"; flag_work="$STAGE/../.flag_work.$$"
: > "$flag_secret"; : > "$flag_work"
trap 'rm -rf "$STAGE" "$flag_secret" "$flag_work"' EXIT

scan() { # class, flags, regex, outfile
  grep -rIl$2 -E -e "$3" "$STAGE" 2>/dev/null | sed "s|^$STAGE/||; s|\$|  [$1]|" >> "$4" || true
}
scan "key/secret/password/token assignment" i '(api[_-]?key|secret|passw(or)?d|token)[[:space:]]*[:=][[:space:]]*["'"'"']?[A-Za-z0-9_/+=.-]{8,}' "$flag_secret"
scan "sk- key"         "" '(^|[^A-Za-z])sk-[A-Za-z0-9]{20,}' "$flag_secret"
scan "JWT eyJ"         "" 'eyJ[A-Za-z0-9_-]{10,}\.' "$flag_secret"
scan "GitHub token"    "" 'gh[pousr]_[A-Za-z0-9]{20,}' "$flag_secret"
scan "AWS AKIA"        "" 'AKIA[0-9A-Z]{16}' "$flag_secret"
scan "private key"     "" '-----BEGIN [A-Z ]*PRIVATE KEY-----' "$flag_secret"
scan "long base64 blob" "" '[A-Za-z0-9+]{40,}={0,2}' "$flag_secret"
scan "work marker"     i 'videosearch|blue[ -]?ocean|eagle[ -]?eye' "$flag_work"
scan "work marker (EEN)" "" '\bEEN\b' "$flag_work"

sort -u "$flag_secret" -o "$flag_secret"; sort -u "$flag_work" -o "$flag_work"

# Secret-like files stay out of the export. Work-marker files only mention his employer
# (the real work files and private logs are in the exclude list), so they stay in but
# are written to a review list he skims before the first push (decision 2026-11-26, option A).
# Verified false positive (2026-11-26): 'testSamp...' test-name strings, no secret.
grep -v '^projects/poketokenbar-mod.md' "$flag_secret" > "$flag_secret.tmp" || true; mv "$flag_secret.tmp" "$flag_secret"
sed 's|  \[.*||' "$flag_secret" | while IFS= read -r p; do rm -f "$STAGE/$p"; done

mkdir -p "$EXPORT"
rsync -a --delete --exclude=/.git "$STAGE"/ "$EXPORT"/
echo "export: $(find "$EXPORT" -path "$EXPORT/.git" -prune -o -type f -print | wc -l | tr -d ' ') files, $(du -sh "$EXPORT" | cut -f1)"

cp "$flag_work" "$EXPORT/../brain-backup-review.txt" 2>/dev/null || true
echo "review list: $(wc -l < "$flag_work" | tr -d ' ') files mention employer markers (names in ~/brain-backup-review.txt)"
if [ -s "$flag_secret" ]; then
  echo "ABORT: secret-like files (names only, left out of export):"
  cat "$flag_secret"
  echo "Add to brain_backup_exclude.txt or edit the notes, then re-run."
  exit 2
fi

# 3. Fresh-history git repo in the export dir.
cd "$EXPORT"
[ -d .git ] || git init -q
git add -A
git commit -q -m "brain backup $(date +%F)" || echo "nothing to commit"

if git remote get-url origin >/dev/null 2>&1 && [ "${BRAIN_BACKUP_PUSH:-}" = "1" ]; then
  git push origin HEAD
else
  echo "dry run: not pushed"
fi
