# Chat project-completion action — spec

Approved 2026-07-07 (design presented in-session; approaches weighed, immediate-execution
chosen over confirm-policy, completion-only scope chosen over bundling a symmetric add).

## What this is

Today the panel chat's action registry (`add_task`, `complete_task`, `save_fact`,
`create_event`, `update_event`, `delete_event`) has no write path into
`~/brain/projects/<name>.md` — the files whose `## Next 3 actions` section the board
displays. Telling the chat "blue-ocean's Plan 1 is done" does nothing to the board, because
nothing in the registry can edit a project file. This spec adds one new action,
`complete_project_action`, that removes a finished item from a project's Next 3 actions list.

## Requirements (from interview, 2026-07-07)

- Scope: only the `## Next 3 actions` numbered list is editable. `Current state`/
  `Blocked on`/`Notes` stay free-form prose, untouched by chat — those are for a human or a
  future Claude Code session to maintain, not the panel's LLM. Chosen over also allowing
  free-text section rewrites (higher risk of the model mangling narrative other sessions
  rely on, for a capability nothing has asked for yet).
- Reference shape: `{"project": "blue-ocean", "index": 1}` — exact (case-sensitive) match
  against an existing `~/brain/projects/<project>.md` stem, 1-based index into that project's
  Next 3 actions as already rendered to the model. Never auto-creates a project file.
- Execution policy: immediate, not confirm. `plate.py`'s `render_plate` already renders each
  project's Next 3 actions as a numbered list (`blue-ocean: 1. ...`), and that render is part
  of the chat's system context (`context_pack.py` calls it first) — so the model always has
  the same project+index reference `complete_task` uses for regular tasks. Unlike
  `update_event`/`delete_event`, there's no fuzzy/ambiguous matching step that could resolve
  to the wrong target, so there's no ambiguity risk to gate behind a confirm strip. Chosen
  over confirm-policy, which would add a click for no matching-safety benefit here.
- No symmetric `add_project_action` in this pass. Nothing today asked for the chat to
  originate new Next-3-actions items — only for finished ones to disappear. YAGNI.

## Architecture

### `projects_reader.py` (extended)

Currently owns the read-only `_extract_next_actions` / `read_next_actions`, built on two
module regexes (`_SECTION_RE` matching the `## Next 3 actions` heading, `_HEADING_RE`
matching the next heading of any level, bounding the section) and `_ITEM_RE` (`^\d+\.\s*(.+)$`).

Refactor: factor the section-slicing (heading match → next-heading match → substring) out of
`_extract_next_actions` into a shared `_find_section(text) -> tuple[int, int] | None`
(start/end offsets of the section body), used by both the existing reader and the new writer,
so read and write can never disagree about what counts as "the list."

Add:

```python
def complete_next_action(brain_root: Path, project: str, index: int) -> str:
    """Remove the 1-based `index`'th item from `project`'s Next 3 actions, renumber
    what's left, write the file, return the removed item's text. Raises ValueError on
    unknown project, a project file with no Next 3 actions section, or index out of
    range — all caught by chat.py's existing per-command error handling."""
```

Behavior:
- `~/brain/projects/{project}.md` must exist — `ValueError(f"no project file for {project!r}")`
  if not (a raw `FileNotFoundError` would NOT be caught by `_dispatch`'s catch tuple in
  `chat.py`, so this must be a `ValueError`, not left to propagate).
- No `## Next 3 actions` section, or `index` out of `1..len(items)` — `ValueError` with a
  clear message.
- Remove the matching line, renumber the remaining lines `1.` .. `N.` in their existing
  order. If the list is now empty, write a single placeholder line back
  (`1. (update session)`) — this is the existing sentinel `_PLACEHOLDER` already excludes
  from `read_next_actions`'s output, so an emptied section still round-trips through the
  reader as "no actions," and the file stays well-formed for the next hand-edit.
- Splice the rebuilt section back into the full file text (untouched before/after the
  section) and write it. No other section of the file is touched.

### `actions.py` (extended)

```python
def _complete_project_action(ctx: ActionContext, cmd: dict) -> str:
    removed = complete_next_action(ctx.brain_root, cmd["project"], int(cmd["index"]))
    return f"removed from {cmd['project']} next actions: {removed}"

ACTIONS["complete_project_action"] = ActionSpec("immediate", _complete_project_action)
```

### `chat.py` (extended)

Add to `_SYSTEM_TEMPLATE`'s supported-commands list:

```
- {"action": "complete_project_action", "project": "...", "index": 1} — marks a project's
  Next 3 actions item done. "project" must be one of the project names shown in context
  (from the Project next actions block); never invent one. "index" is the 1-based number
  shown for that project.
```

Mirrors the existing "never invent" instruction already given for calendar event titles.

### Bug fix required for this to actually persist: `chat.py`'s `maybe_commit` calls

Both existing `maybe_commit(brain_root, state_dir() / "last_commit", "agentd: chat actions",
paths=("tasks", "memories"))` calls (in `handle_chat_message` and `execute_pending`) scope
`git status`/`git add` to only those two subpaths. A `complete_project_action` write lands in
`projects/`, which isn't in that tuple — the board would still show the change immediately
(it reads the working-tree file straight off disk, not from git), but the edit would never
get swept into the debounced brain commit, silently drifting from the rest of the repo's
commit convention. Both calls' `paths` widen to `("tasks", "memories", "projects")`.

## Error handling

Unknown project, out-of-range index, and missing-section all raise `ValueError`, already
inside `_dispatch`'s existing `(KeyError, ValueError, TypeError, IndexError)` catch tuple —
surfaces as the same `"error executing action: ..."` outcome line every other action already
produces. No new exception type, no change to `_dispatch`/`execute_pending`.

## Testing

Extends the three existing test files (no new test modules):
- `test_projects_reader.py`: remove a middle item (renumbers correctly), remove the only/last
  item (placeholder written back, `read_next_actions` reports empty), unknown project
  (`ValueError`), index 0 / negative / beyond length (`ValueError`), missing section
  (`ValueError`), round-trip (write then `read_next_actions` matches expected remaining list).
- `test_actions.py`: `complete_project_action` dispatches to the handler, returns the
  expected outcome string, registered as `"immediate"`.
- `test_chat.py`: a fenced `complete_project_action` block in a model reply results in the
  file being edited and the outcome line appended to history, same as existing action tests.
- Manual: one real end-to-end panel-chat run (say a project's Next 3 actions item is done,
  confirm the board reflects it) before calling the feature done — per project convention,
  no claim of "done" without running the real app.
