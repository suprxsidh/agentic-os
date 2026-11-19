#!/usr/bin/env bash
# End to end: Kotlin stand-in phone <-> real Mac CLI <-> local `wrangler dev` relay.
# Never touches ~/.config/agentic-os/phone or the deployed relay. All state is in a temp dir.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17}"
export PATH="$JAVA_HOME/bin:$PATH"
export ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"

TMP="$(mktemp -d)"
RELAY_PID=""; PAIR_PID=""
cleanup() {
  [ -n "$PAIR_PID" ] && kill "$PAIR_PID" 2>/dev/null || true
  if [ -n "$RELAY_PID" ]; then kill -TERM -- "-$RELAY_PID" 2>/dev/null || kill "$RELAY_PID" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

echo "== build Kotlin phone CLI"
(cd "$ROOT/phone/android" && ./gradlew -q :protocol:installDist) || fail "gradle build"
PHONE="$ROOT/phone/android/protocol/build/install/protocol/bin/protocol"

echo "== start local relay"
PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
INSPECT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
(cd "$ROOT/phone/relay" && exec python3 -c '
import os,sys
os.setsid()
os.execvp("wrangler", ["wrangler","dev","--port",sys.argv[1],"--inspector-port",sys.argv[2],"--persist-to",sys.argv[3]])
' "$PORT" "$INSPECT" "$TMP/relay_state") >"$TMP/relay.log" 2>&1 &
RELAY_PID=$!
RELAY="http://127.0.0.1:$PORT"
for _ in $(seq 1 120); do
  curl -s -o /dev/null -m 2 "$RELAY/" && break
  sleep 0.5
done
curl -s -o /dev/null -m 2 "$RELAY/" || { cat "$TMP/relay.log"; fail "relay did not start"; }

export AGENTIC_PHONE_DIR="$TMP/mac" PHONE_LOG_PATH="$TMP/phone_log.jsonl" PHONE_RELAY_URL="$RELAY"
export KAI_PHONE_DIR="$TMP/kphone" PYTHONUNBUFFERED=1
mkdir -p "$AGENTIC_PHONE_DIR"
MAC() { (cd "$ROOT" && uv run agentic phone "$@"); }

echo "== Mac starts pairing"
( echo yes | MAC pair >"$TMP/pair.out" 2>&1 ) &
PAIR_PID=$!
PAYLOAD=""
for _ in $(seq 1 60); do
  PAYLOAD=$(grep -E '^\{.*"token".*\}$' "$TMP/pair.out" | tail -1 || true)
  [ -n "$PAYLOAD" ] && break
  sleep 0.5
done
[ -n "$PAYLOAD" ] || { cat "$TMP/pair.out"; fail "no pairing payload"; }

echo "== Kotlin phone pairs"
"$PHONE" pair --payload "$PAYLOAD" | tee "$TMP/kpair.out"
for _ in $(seq 1 40); do grep -q 'Paired\.' "$TMP/pair.out" && break; sleep 0.5; done
grep -q 'Paired\.' "$TMP/pair.out" || { cat "$TMP/pair.out"; fail "Mac did not finish pairing"; }
grep -q "$RELAY" "$AGENTIC_PHONE_DIR/pair.json" || fail "Mac pair file does not use the local relay"
PHONE_FP=$(sed -n 's/.*phone fingerprint: \([0-9a-f-]*\).*/\1/p' "$TMP/kpair.out")
grep -q "Phone key fingerprint: $PHONE_FP" "$TMP/pair.out" || fail "phone fingerprint differs between Kotlin and Mac"
echo "fingerprints match: $PHONE_FP"

echo "== Kotlin phone pings"
"$PHONE" ping --text ping
echo "== Mac drains"
MAC drain | tee "$TMP/drain.out"
grep -q "received 1" "$TMP/drain.out" || fail "Mac did not receive the ping"
echo "== Kotlin phone waits for the pong"
"$PHONE" wait --timeout 30 | tee "$TMP/wait.out"
grep -q "type=pong .*(signature ok)" "$TMP/wait.out" || fail "no verified pong"

echo "== replay: forced old seq must not get a second pong"
"$PHONE" ping --text again --seq 1 || true
MAC drain | tee "$TMP/drain2.out"
grep -q "received 0" "$TMP/drain2.out" || fail "Mac accepted a replayed seq"

echo "PASS: Kotlin phone paired, pinged, and verified the Mac's pong"
