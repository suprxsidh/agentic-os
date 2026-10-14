"""Office detection: the default gateway's MAC address, read from `arp`.
SSID is unreadable without Location permission and gateway IPs are common
home ranges, so only the MAC is used. Pure parsers plus one thin I/O wrapper."""
from __future__ import annotations

import re
import subprocess

_ARP_RE = re.compile(r"\((\d+\.\d+\.\d+\.\d+)\) at (\S+) on (\S+)")


def normalize_mac(raw: str) -> str | None:
    parts = raw.lower().split(":")
    if len(parts) != 6 or not all(re.fullmatch(r"[0-9a-f]{1,2}", p) for p in parts):
        return None
    return ":".join(p.zfill(2) for p in parts)


def parse_default_gateways(netstat_text: str) -> list[tuple[str, str]]:
    out = []
    for line in netstat_text.splitlines():
        cols = line.split()
        if len(cols) >= 4 and cols[0] == "default" and re.fullmatch(r"[\d.]+", cols[1]):
            out.append((cols[3], cols[1]))
    return out


def gateway_macs(arp_text: str, gateways: list[tuple[str, str]]) -> dict[str, str]:
    table = {}
    for ip, mac, iface in _ARP_RE.findall(arp_text):
        norm = normalize_mac(mac)
        if norm:
            table[(iface, ip)] = norm
    return {iface: table[(iface, ip)] for iface, ip in gateways if (iface, ip) in table}


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def current_gateway_macs() -> dict[str, str]:
    """{interface: gateway MAC}. Pings each gateway once so arp has an entry."""
    gws = parse_default_gateways(_run(["netstat", "-rn", "-f", "inet"]))
    for _iface, ip in gws:
        _run(["ping", "-c", "1", "-t", "1", ip])
    return gateway_macs(_run(["arp", "-an"]), gws)


def parse_dhcp_tag(summary: str) -> str | None:
    """Router serial from DHCP option 224 (a FortiGate prints FG...), as text.
    Backup signal: Python-spawned `arp` can return nothing on macOS 27."""
    m = re.search(r"option_224 \(opaque\):\s*\n((?:\d{4}\s.*\n)+)", summary)
    if not m:
        return None
    text = "".join(ln[56:72] if len(ln) > 56 else "" for ln in m.group(1).splitlines())
    text = "".join(ch for ch in text if ch.isalnum())
    return f"dhcp224:{text}" if text else None


def normalize_token(raw: str) -> str | None:
    raw = raw.strip()
    if raw.startswith("dhcp224:") and len(raw) > 8:
        return raw
    return normalize_mac(raw)


def current_fingerprints() -> dict[str, str]:
    """{label: token} for every default-gateway interface: MAC and DHCP tag."""
    out = current_gateway_macs()
    for iface, _ip in parse_default_gateways(_run(["netstat", "-rn", "-f", "inet"])):
        tag = parse_dhcp_tag(_run(["ipconfig", "getsummary", iface]))
        if tag:
            out[f"{iface}/dhcp"] = tag
    return out
