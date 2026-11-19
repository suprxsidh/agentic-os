# Room exam harness

Tests the Kai room on a COPY of the brain. The real brain is never written.

1. `make_brain_copy.py <scratchpad>/brain-copy`
2. One turn: `run_room.py --brain <copy> [--session N] "message"`
3. Scenarios: `check_scenarios.py --brain <copy> [--only 15,16] [--max-turns 12]`
4. `make_labels.py <copy>/_harness/pristine` rebuilds `labels.json`, the ground truth for 15 and 16.

Set `KAI_ROOM_V2=1` to test room v2. Jobs and worktrees are blocked.
Results: `<copy>/_harness/results.json`. Judge sheet: `<copy>/judge-sheet.json`.
