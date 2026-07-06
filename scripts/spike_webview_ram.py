"""RAM-gate spike: NSPanel + WKWebView with a representative board document.

Prints its own RSS once a minute (flushed — non-TTY stdout is block-buffered
otherwise and the evidence is lost if the process is killed). WebKit's
WebContent/Networking helpers are separate launchd-spawned processes that do
NOT show up in this number; the runner samples those separately with:

    ps axo rss,command | grep -i "WebKit" | grep -v grep

Run: uv run --extra ui python3 scripts/spike_webview_ram.py
Stop: Ctrl-C / kill.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject
from WebKit import WKWebView, WKWebViewConfiguration

SAMPLE_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
body { font: 13px -apple-system; margin: 0; display: flex; }
.col { flex: 1; padding: 12px; }
.block { border-radius: 8px; background: #d8e6f7; margin: 4px 0; padding: 8px; }
.free { background: #f0f0f0; color: #888; }
</style></head><body>
<div class="col">""" + "".join(
    f'<div class="block">event {i} 0{i}:00</div><div class="block free">(free)</div>'
    for i in range(9)
) + """</div><div class="col">""" + "".join(
    f'<div class="block"><input type="checkbox"> task number {i}</div>'
    for i in range(20)
) + """</div></body></html>"""


def _rss_kb(pid: int) -> int:
    out = subprocess.run(
        ["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return int(out) if out else -1


def _sampler() -> None:
    pid = os.getpid()
    while True:
        print(f"RSS {_rss_kb(pid)} KB", flush=True)
        time.sleep(60)


class SpikeDelegate(NSObject):
    def applicationDidFinishLaunching_(self, note):
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(200, 200, 680, 520),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("webview RAM spike")
        config = WKWebViewConfiguration.alloc().init()
        self.webview = WKWebView.alloc().initWithFrame_configuration_(
            NSMakeRect(0, 0, 680, 520), config
        )
        self.webview.loadHTMLString_baseURL_(SAMPLE_HTML, None)
        self.panel.contentView().addSubview_(self.webview)
        self.panel.orderFrontRegardless()
        threading.Thread(target=_sampler, daemon=True).start()


def main() -> None:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    delegate = SpikeDelegate.alloc().init()
    app.setDelegate_(delegate)
    app.run()


if __name__ == "__main__":
    main()
