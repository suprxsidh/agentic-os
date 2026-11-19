"""`agentic phone pair|status|drain|revoke`."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

import httpx

from . import phone_link as pl


def _qr_png_path():
    return pl.phone_dir() / "pair_qr.png"


def _show_qr(payload: str) -> None:
    """Show the pairing QR as a large image (cameras read it far better than terminal text)."""
    exe = shutil.which("qrencode")
    if exe and sys.stdout.isatty():  # tests and scripts capture output: no Preview window
        png = _qr_png_path()
        png.unlink(missing_ok=True)
        r = subprocess.run([exe, "-o", str(png), "-s", "12", "-m", "4", payload], check=False)
        if r.returncode == 0 and png.exists():
            png.chmod(0o600)  # it holds the one-time token; deleted after pairing
            subprocess.run(["open", "-a", "Preview", str(png)], check=False)
            print("The QR code is open in Preview.")
        else:
            subprocess.run([exe, "-t", "ANSIUTF8", payload], check=False)
    elif exe:
        subprocess.run([exe, "-t", "ANSIUTF8", payload], check=False)
    else:
        print("(no QR tool installed; give the phone this text instead)")
    print(payload)


def _forget_qr() -> None:
    _qr_png_path().unlink(missing_ok=True)


def _pair() -> int:
    info = pl.pair_begin()
    print("Scan this within 2 minutes. It works once.")
    _show_qr(json.dumps(info, separators=(",", ":")))
    print("Waiting for the phone...")
    try:
        keys = pl.pair_wait(timeout=120)
    finally:
        _forget_qr()
    if not keys:
        print("Timed out. Run `agentic phone pair` again.")
        pl.revoke()
        return 1
    print(f"Phone key fingerprint: {pl.fingerprint(*keys)}")
    print("Check that the phone shows the same fingerprint.")
    if input("Pair this phone? (yes/no) ").strip().lower() != "yes":
        pl.revoke()
        print("Pairing cancelled.")
        return 1
    pl.pair_confirm(*keys)
    print("Paired.")
    return 0


def run(args) -> int:
    try:
        if args.action == "pair":
            return _pair()
        if args.action == "status":
            for k, v in pl.status().items():
                print(f"{k}: {v}")
            return 0
        if args.action == "drain":
            r = pl.drain(wait=0)
            print(f"received {r['received']}, pongs {r['pongs']}, rejected {r['rejected']}, expired {r['expired']}")
            for a in r["alerts"]:
                print(f"ALERT: {a}")
            return 0
        if args.action == "revoke":
            ok = pl.revoke()
            print("Revoked." if ok else "Local pair deleted. The relay was not reached; try again online.")
            return 0
    except (pl.PhoneError, httpx.HTTPError) as e:
        print(f"phone: {e}", file=sys.stderr)
        return 1
    return 2
