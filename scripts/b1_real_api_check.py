"""Real-API behavior checks for B1. Run: .venv/bin/python scripts/b1_real_api_check.py
Verifies against the live provider chain that the model (1) emits valid
create_event JSON from casual phrasing, (2) PROPOSES (not executes) edits.
Costs a few smart-tier calls. Requires .env keys. No calendar writes happen:
calendar_write is stubbed out below."""
from datetime import date, datetime
from unittest.mock import patch

from agentic_os import calendar_write
from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.chat import handle_chat_message
from agentic_os.config import brain_root, load_env
from agentic_os.providers.chain import ProviderChain
from agentic_os.providers.config import provider_chain_config

load_env()
chain = ProviderChain(provider_chain_config())
store = BrainStore(brain_root())
today = date.today()
events = [CalendarEvent("Team standup",
                        datetime.combine(today, datetime.min.time()).replace(hour=9, minute=30),
                        datetime.combine(today, datetime.min.time()).replace(hour=10),
                        "Work")]

one = calendar_write.MatchResult(
    [("Team standup", events[0].start, "'Team standup' (Work)", None)]
)
with patch.object(calendar_write, "create_event", return_value="created (stub)") as create, \
     patch.object(calendar_write, "find_event", return_value=one), \
     patch.object(calendar_write, "update_event", return_value="SHOULD NOT RUN") as update:

    print("== check 1: casual create phrasing emits valid create_event ==")
    r1 = handle_chat_message(store, brain_root(), chain, events,
                             "grab me a dentist slot tomorrow at 3pm", today)
    print("reply:", r1.reply)
    print("actions:", r1.actions_taken)
    assert create.called, "FAIL: model did not emit a create_event action"
    print("create_event called with:", create.call_args)

    print("\n== check 2: edit request is PROPOSED, never executed ==")
    r2 = handle_chat_message(store, brain_root(), chain, events,
                             "push my standup to 2pm", today)
    print("reply:", r2.reply)
    print("actions:", r2.actions_taken)
    print("pending:", [(p.id, p.description) for p in r2.pending])
    assert not update.called, "FAIL: update_event executed inline — confirm policy broken"
    assert r2.pending, "FAIL: no pending proposal produced"

print("\nALL REAL-API CHECKS PASSED")
