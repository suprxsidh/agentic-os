"""agentic listen-only pull: copy phone clips to the Mac, match them with heard text."""
import json
from pathlib import Path

from agentic_os import voice_clips
from agentic_os.config import brain_root


class FakeAdb:
    """Stands in for adb. files = {name: bytes} on the phone."""
    def __init__(self, devices="List of devices attached\nABC123\tdevice\n", files=None, pull_ok=True):
        self.devices, self.files, self.pull_ok = devices, dict(files or {}), pull_ok
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        if args[0] == "devices":
            return 0, self.devices
        if args[0] == "shell" and args[1] == "ls":
            return 0, "\n".join(sorted(self.files)) + ("\n" if self.files else "")
        if args[0] == "pull":
            if not self.pull_ok:
                return 1, "error"
            dest = Path(args[-1])
            dest.mkdir(parents=True, exist_ok=True)
            for n, b in self.files.items():
                (dest / n).write_bytes(b)
            return 0, "pulled"
        if args[0] == "shell" and args[1] == "rm":
            self.files.pop(Path(args[-1]).name, None)
            return 0, ""
        return 1, "?"


def _log(rows):
    p = Path(brain_root()) / "kai" / "listen_only_log.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_no_device_never_pulls():
    adb = FakeAdb(devices="List of devices attached\n\n")
    rc, msg = voice_clips.pull(adb=adb, today="2026-12-08")
    assert rc == 1 and "no phone" in msg.lower()
    assert all(c[0] == "devices" for c in adb.calls)


def test_unauthorized_device_is_not_a_device():
    adb = FakeAdb(devices="List of devices attached\nABC\tunauthorized\n")
    rc, _ = voice_clips.pull(adb=adb, today="2026-12-08")
    assert rc == 1 and all(c[0] == "devices" for c in adb.calls)


def test_pull_names_by_order_and_matches_text_then_deletes_phone_copies():
    _log([{"heard": "open mail", "alts": ["open male"], "ts": "t1"}, {"heard": "play music", "alts": [], "ts": "t2"}])
    adb = FakeAdb(files={"clip-1700000002000-001.wav": b"B" * 50, "clip-1700000001000-000.wav": b"A" * 50})
    rc, msg = voice_clips.pull(adb=adb, today="2026-12-08")
    assert rc == 0
    d = Path(brain_root()) / "kai" / "voice_clips" / "2026-12-08"
    assert (d / "001.wav").read_bytes() == b"A" * 50 and (d / "002.wav").read_bytes() == b"B" * 50
    rows = [json.loads(x) for x in (d / "manifest.jsonl").read_text().splitlines()]
    assert [r["heard"] for r in rows] == ["open mail", "play music"]
    assert adb.files == {}


def test_failed_pull_keeps_phone_copies():
    adb = FakeAdb(files={"clip-1-000.wav": b"A" * 10}, pull_ok=False)
    rc, _ = voice_clips.pull(adb=adb, today="2026-12-08")
    assert rc == 1 and adb.files and not any(c[:2] == ["shell", "rm"] for c in adb.calls)


def test_short_pulled_file_is_not_deleted():
    class Short(FakeAdb):
        def __call__(self, args):
            r = super().__call__(args)
            if args[0] == "pull":
                for p in Path(args[-1]).glob("*.wav"):
                    p.write_bytes(b"x")
            return r
    adb = Short(files={"clip-1-000.wav": b"A" * 10})
    rc, _ = voice_clips.pull(adb=adb, today="2026-12-08")
    assert rc == 1 and "clip-1-000.wav" in adb.files


def test_second_pull_continues_numbers_and_log_rows():
    _log([{"heard": "one"}, {"heard": "two"}, {"heard": "three"}])
    voice_clips.pull(adb=FakeAdb(files={"clip-1-000.wav": b"A" * 50, "clip-2-001.wav": b"B" * 50}), today="2026-12-08")
    voice_clips.pull(adb=FakeAdb(files={"clip-3-000.wav": b"C" * 50}), today="2026-12-08")
    d = Path(brain_root()) / "kai" / "voice_clips" / "2026-12-08"
    rows = [json.loads(x) for x in (d / "manifest.jsonl").read_text().splitlines()]
    assert [r["file"] for r in rows] == ["001.wav", "002.wav", "003.wav"]
    assert [r["heard"] for r in rows] == ["one", "two", "three"]


def test_more_clips_than_log_rows_leaves_heard_empty():
    _log([{"heard": "only"}])
    voice_clips.pull(adb=FakeAdb(files={"clip-1-000.wav": b"A" * 50, "clip-2-001.wav": b"B" * 50}), today="2026-12-08")
    d = Path(brain_root()) / "kai" / "voice_clips" / "2026-12-08"
    rows = [json.loads(x) for x in (d / "manifest.jsonl").read_text().splitlines()]
    assert rows[0]["heard"] == "only" and rows[1]["heard"] is None


def test_nothing_on_phone():
    rc, msg = voice_clips.pull(adb=FakeAdb(files={}), today="2026-12-08")
    assert rc == 0 and "no clips" in msg.lower()
