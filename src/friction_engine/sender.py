"""Sender: the ONLY module that may ever hold network code.

GATE: in this phase it holds none. Cloud sending stays off until the audit
view is checked by the user and the cloud task is approved by the user.
Do not add network imports here before both approvals exist.
"""
from __future__ import annotations


class SenderDisabled(Exception):
    pass


def send_approved(outbox) -> None:
    raise SenderDisabled(
        "cloud sending is off until the audit view is checked and the cloud task is approved")
