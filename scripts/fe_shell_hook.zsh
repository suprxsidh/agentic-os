# friction-engine shell hook: logs a SHA-256 hash of each command line and of its
# first word, never the text. Local only: it appends to the engine spool file on
# this Mac and nothing else. Inert until the engine data dir exists, and it stops
# when the kill switch file exists. Source it from ~/.zshrc.
zmodload zsh/datetime
_fe_preexec() {
  local d="$HOME/Library/Application Support/friction-engine/spool"
  [[ -d "$d" && ! -e "${d:h}/flags/KILL" ]] || return 0
  local cmd="$1"
  {
    local h c
    h=$(print -rn -- "$cmd" | /usr/bin/shasum -a 256); h=${h%% *}
    c=$(print -rn -- "${${(z)cmd}[1]}" | /usr/bin/shasum -a 256); c=${c%% *}
    print -r -- "{\"t\": $EPOCHREALTIME, \"h\": \"$h\", \"c\": \"$c\"}" >> "$d/shell.jsonl"
  } &!
}
autoload -Uz add-zsh-hook
add-zsh-hook preexec _fe_preexec
