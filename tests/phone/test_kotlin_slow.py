"""Plan items 4 and 6: Kotlin end to end against a local relay, and the debug APK build.
No `slow` marker exists in this repo, so these skip cleanly when tools are missing instead."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "phone" / "android"
JAVA_HOME = os.environ.get("JAVA_HOME", "/opt/homebrew/opt/openjdk@17")
APK = ANDROID / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"


def _env():
    e = dict(os.environ, JAVA_HOME=JAVA_HOME,
             ANDROID_HOME=os.environ.get("ANDROID_HOME", "/opt/homebrew/share/android-commandlinetools"))
    e["PATH"] = f"{JAVA_HOME}/bin:" + e["PATH"]
    return e


def _need_java():
    if not (Path(JAVA_HOME) / "bin" / "java").exists() and not shutil.which("java"):
        pytest.skip("java not installed")


def test_kotlin_phone_end_to_end_against_local_relay():
    _need_java()
    if not shutil.which("wrangler"):
        pytest.skip("wrangler not installed")
    r = subprocess.run(["bash", str(ROOT / "scripts" / "kotlin_phone_e2e.sh")], cwd=ROOT, env=_env(),
                       capture_output=True, text=True, timeout=420)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out[-3000:]
    assert "PASS" in r.stdout


def test_debug_apk_builds_and_is_under_25mb():
    _need_java()
    if not Path(_env()["ANDROID_HOME"]).exists():
        pytest.skip("Android SDK missing")
    r = subprocess.run(["./gradlew", "-q", ":app:assembleDebug"], cwd=ANDROID, env=_env(),
                       capture_output=True, text=True, timeout=500)
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    assert APK.exists(), f"missing {APK}"
    size = APK.stat().st_size
    # 25 MB: ML Kit keep rules (scan crash fix, 2026-11-19) took it from 11.8 to 21.8 MB
    assert 0 < size < 25 * 1024 * 1024, f"APK is {size} bytes"
