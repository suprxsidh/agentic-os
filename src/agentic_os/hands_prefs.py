"""One defaults store for Kai hands: ~/brain/kai/prefs.json (env HANDS_PREFS overrides).

Shape (keys are site hosts or app names):
  {"incognito_space": "IITM",
   "netflix.com": {"space": "...", "account": "...", "profile": "...", "profiles": {name: id},
                   "profile_url": "https://www.netflix.com/SwitchProfile?tkn={id}"},
   "mail.google.com": {"space": "..."}}
The old shape {"netflix": {"default_profile", "profiles"}} is read as the new one.
A missing or broken file means no defaults plus one warning. Profile ids never leave this module
except inside a profile URL; the model sees names only (see context()).
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from .config import brain_root
from .hands_store import HandsError, _write_json

log = logging.getLogger(__name__)
_KEYS = ("space", "account", "profile", "profiles", "profile_url")
_LEGACY_NETFLIX = {"profile_url": "https://www.netflix.com/SwitchProfile?tkn={id}"}


def path() -> Path:
    return Path(os.environ.get("HANDS_PREFS") or Path(brain_root()) / "kai" / "prefs.json").expanduser()


def _clean(entry) -> dict:
    """Keep only known keys with the right type."""
    if not isinstance(entry, dict):
        return {}
    out: dict = {}
    for k in _KEYS:
        v = entry.get(k)
        if k == "profiles":
            v = {str(n): str(i) for n, i in v.items()} if isinstance(v, dict) and v else None
        elif not isinstance(v, str) or not v.strip():
            v = None
        if v:
            out[k] = v
    return out


def _legacy(entry: dict) -> dict:
    """Old Netflix entry {default_profile, profiles} to the new site entry."""
    out = _clean({**entry, "profile": entry.get("default_profile"), **_LEGACY_NETFLIX})
    return out if out.get("profiles") else {}


def load() -> dict:
    """{"incognito_space": str | None, "sites": {key: entry}}. Never raises."""
    empty: dict = {"incognito_space": None, "sites": {}}
    try:
        data = json.loads(path().read_text())
    except FileNotFoundError:
        return empty
    except (OSError, ValueError):
        log.warning("prefs file %s is unreadable; using no defaults", path())
        return empty
    if not isinstance(data, dict):
        log.warning("prefs file %s is not an object; using no defaults", path())
        return empty
    sites: dict = {}
    for key, val in data.items():
        if key == "incognito_space" or not isinstance(val, dict):
            continue
        if key == "netflix" and "default_profile" in val:  # old shape: keyed by name, not host
            key, entry = "netflix.com", _legacy(val)
        else:
            entry = _clean(val)
        if entry:
            sites[key.lower()] = entry
    inc = data.get("incognito_space")
    return {"incognito_space": inc.strip() if isinstance(inc, str) else None, "sites": sites}


def incognito_space() -> str | None:
    """The Space for incognito windows. None = not set (the caller picks its own default). "" = no Space."""
    return load()["incognito_space"]


def site(url_or_host: str) -> dict:
    """Defaults for a site: its host, or any parent domain, matches a key. {} when none."""
    host = (urlparse(url_or_host).hostname if "//" in url_or_host else url_or_host) or ""
    host = host.lower()
    sites = load()["sites"]
    for key, entry in sorted(sites.items(), key=lambda kv: -len(kv[0])):
        if host == key or host.endswith("." + key) or host.removeprefix("www.") == key:
            return entry
    return {}


def profile_url(url_or_host: str, want: str) -> tuple[str, str] | None:
    """(url, profile name) for a site with a profile_url. None when the site has none."""
    entry = site(url_or_host)
    template, profiles = entry.get("profile_url"), entry.get("profiles")
    if not template or not profiles:
        return None
    name = (want or "").strip() or entry.get("profile") or ""
    hit = [n for n in profiles if n.lower() == name.lower()]
    if not hit:
        raise HandsError(f"not found: no profile {name!r} on this site (have {', '.join(sorted(profiles))})")
    return template.replace("{id}", quote_plus(profiles[hit[0]])), hit[0]


def context() -> dict:
    """What the model may see: site names with default space and profile names. No ids, no URLs."""
    out = {}
    for key, e in load()["sites"].items():
        row = {k: e[k] for k in ("space", "account", "profile") if k in e}
        if "profiles" in e:
            row["profiles"] = sorted(e["profiles"])
        if row:
            out[key] = row
    ctx: dict = {"defaults": out}
    inc = load()["incognito_space"]
    if inc:
        ctx["incognito_space"] = inc
    return ctx


def migrate_file(src: Path, backup: Path, space: str = "", extra: dict | None = None,
                 incognito_space: str = "") -> None:
    """Back up `src` to `backup`, then rewrite it in the new shape. Never prints ids."""
    raw = src.read_text()
    backup.write_text(raw)
    data = json.loads(raw)
    new: dict = {}
    if incognito_space:
        new["incognito_space"] = incognito_space
    for key, val in data.items():
        if key == "incognito_space":
            continue
        if key == "netflix" and "default_profile" in val:
            entry = _legacy(val)
            if space:
                entry = {"space": space, **entry}
            new["netflix.com"] = entry
        else:
            new[key] = val
    for k, v in (extra or {}).items():
        new.setdefault(k, v)
    _write_json(src, new)
