from __future__ import annotations

import ctypes
import ctypes.util
from typing import Callable

# --- Carbon ctypes bindings (HIToolbox) ---------------------------------
# RegisterEventHotKey has no Accessibility-permission requirement, unlike
# NSEvent global monitors — this is why it's the primary path (see spec).

_carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))

_OSStatus = ctypes.c_int32
_OSType = ctypes.c_uint32
_EventTargetRef = ctypes.c_void_p
_EventHandlerRef = ctypes.c_void_p
_EventHotKeyRef = ctypes.c_void_p
_EventRef = ctypes.c_void_p


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", _OSType), ("id", ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", _OSType), ("eventKind", ctypes.c_uint32)]


_EVENT_HANDLER_PROC = ctypes.CFUNCTYPE(_OSStatus, _EventTargetRef, _EventRef, ctypes.c_void_p)

_kEventClassKeyboard = 0x6B657962  # 'keyb'
_kEventHotKeyPressed = 5
_kEventParamDirectObject = 0x2D2D2D2D  # '----'
_typeEventHotKeyID = 0x686B6964  # 'hkid'

_carbon.RegisterEventHotKey.restype = _OSStatus
_carbon.RegisterEventHotKey.argtypes = [
    ctypes.c_uint32, ctypes.c_uint32, _EventHotKeyID, _EventTargetRef, ctypes.c_uint32,
    ctypes.POINTER(_EventHotKeyRef),
]
_carbon.GetApplicationEventTarget.restype = _EventTargetRef
_carbon.GetApplicationEventTarget.argtypes = []
_carbon.InstallEventHandler.restype = _OSStatus
_carbon.InstallEventHandler.argtypes = [
    _EventTargetRef, _EVENT_HANDLER_PROC, ctypes.c_uint32,
    ctypes.POINTER(_EventTypeSpec), ctypes.c_void_p, ctypes.POINTER(_EventHandlerRef),
]
_carbon.GetEventParameter.restype = _OSStatus
_carbon.GetEventParameter.argtypes = [
    _EventRef, _OSType, _OSType, ctypes.POINTER(_OSType),
    ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
]

# --- Modifier flags (Carbon Events.h) ------------------------------------
MODIFIER_FLAGS = {
    "cmd": 0x0100,
    "shift": 0x0200,
    "opt": 0x0800,
    "option": 0x0800,
    "ctrl": 0x1000,
    "control": 0x1000,
}

# Virtual keycodes (kVK_*) — only Space is needed for v1's default hotkey.
KEYCODES = {
    "space": 0x31,
}

_SYMBOL_ALIASES = {"⌥": "opt", "⌘": "cmd", "⇧": "shift", "⌃": "ctrl"}


def parse_hotkey_spec(spec: str) -> tuple[int, int]:
    """Parse a spec like "⌥Space" or "opt+space" into (keycode, modifier_flags)."""
    raw = spec.strip()
    if not raw:
        raise ValueError(f"empty hotkey spec: {spec!r}")
    for symbol, name in _SYMBOL_ALIASES.items():
        raw = raw.replace(symbol, f"{name}+")
    parts = [p for p in raw.replace("-", "+").split("+") if p]
    if not parts:
        raise ValueError(f"empty hotkey spec: {spec!r}")
    key_name = parts[-1].strip().lower()
    if key_name not in KEYCODES:
        raise ValueError(f"unknown key {key_name!r} in hotkey spec: {spec!r}")
    modifiers = 0
    for mod in parts[:-1]:
        mod = mod.strip().lower()
        if mod not in MODIFIER_FLAGS:
            raise ValueError(f"unknown modifier {mod!r} in hotkey spec: {spec!r}")
        modifiers |= MODIFIER_FLAGS[mod]
    return KEYCODES[key_name], modifiers


class HotKeyManager:
    """Registers global hotkeys via Carbon RegisterEventHotKey.

    Runs entirely on the main thread inside the AppKit run loop that
    NSApplication.run() drives — Carbon events dispatch through the same
    loop, so callbacks may call AppKit methods directly.
    """

    _SIGNATURE = 0x41474E54  # 'AGNT'

    def __init__(self) -> None:
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_id = 1
        self._hotkey_refs: list[ctypes.c_void_p] = []
        # The CFUNCTYPE closure must be kept alive for as long as Carbon
        # might invoke it — storing it only as a local would let it be
        # garbage-collected and crash on the next hotkey press.
        self._proc = _EVENT_HANDLER_PROC(self._handle_event)
        self._handler_ref = _EventHandlerRef()
        spec = _EventTypeSpec(_kEventClassKeyboard, _kEventHotKeyPressed)
        target = _carbon.GetApplicationEventTarget()
        status = _carbon.InstallEventHandler(
            target, self._proc, 1, ctypes.byref(spec), None, ctypes.byref(self._handler_ref)
        )
        if status != 0:
            raise OSError(f"InstallEventHandler failed: OSStatus {status}")

    def register(self, spec: str, callback: Callable[[], None]) -> None:
        keycode, modifiers = parse_hotkey_spec(spec)
        hotkey_id = self._next_id
        self._next_id += 1
        self._callbacks[hotkey_id] = callback
        event_id = _EventHotKeyID(self._SIGNATURE, hotkey_id)
        target = _carbon.GetApplicationEventTarget()
        ref = _EventHotKeyRef()
        status = _carbon.RegisterEventHotKey(keycode, modifiers, event_id, target, 0, ctypes.byref(ref))
        if status != 0:
            raise OSError(f"RegisterEventHotKey failed: OSStatus {status} for spec {spec!r}")
        self._hotkey_refs.append(ref)

    def _handle_event(self, next_handler, event, user_data):
        hk_id = _EventHotKeyID()
        actual_size = ctypes.c_uint32()
        status = _carbon.GetEventParameter(
            event, _kEventParamDirectObject, _typeEventHotKeyID, None,
            ctypes.sizeof(_EventHotKeyID), ctypes.byref(actual_size), ctypes.byref(hk_id),
        )
        if status == 0:
            callback = self._callbacks.get(hk_id.id)
            if callback:
                callback()
        return 0
