# Kai build route gaps: design

Decision: fix the six gaps in 5 blocks, grouped by file, so no two blocks edit one file.
Per-gap blocks are not possible: G1 to G4 and G6 all need `hands.py` (the tool table).

Terms: a card is a phone prompt that only a signed tap answers. A tree id hashes the worktree HEAD plus its diff.

## Blocks

| Block | Gaps | Files edited | Order | Test file |
|---|---|---|---|---|
| B1 | G1, G2, G5 core | `src/agentic_os/builds.py` | 1 | `tests/test_build_route_core.py` (new) |
| B2 | G1 to G4 tool bodies, G6 entry | `src/agentic_os/hands_brain.py` | 2 | `tests/test_hands_build_route.py` (new) |
| B3 | G1 to G4 wiring, G6 entry | `src/agentic_os/hands.py` | 3 | `tests/test_hands_build_wiring.py` (new) |
| B4 | G6 build and install | `src/agentic_os/mac_gradle.py` (new) | 4 | `tests/test_mac_gradle.py` (new) |
| B5 | Phone card kinds | `phone/android/protocol/src/main/kotlin/kai/protocol/Phone.kt` | 5 | `phone/android/protocol/src/test/kotlin/kai/protocol/BuildCardTest.kt` |

No block touches another block's files. B5 runs its tests through B4.

## B1: builds core

Behavior:
1. `stop_job` also closes a job that waits for approval or an answer. It keeps the branch.
2. A failed job with round over 0 gets a new card kind `build_failed`. Dismiss (yes) calls `stop_job`. Keep (no) leaves it.
3. New `merge_job`: a `ready` job only, project folder on a clean `main`. It runs `git merge --no-ff --no-edit <branch>`, and `git merge --abort` on a conflict. It never pushes. Status becomes `merged`.
4. New card kind `build_merge` (Merge or Not now). Only a tap on it calls `merge_job`.
5. G5 guard: a passed command saves its hash and tree id. A repeat ask with the same pair makes no card; the build resumes with the saved output. A third repeat stops the job as failed.
6. `RULES` adds: never re-ask a passed command; for Gradle, end with `DOUBT:` asking for the Mac step.
7. `answer_card` refuses unknown kinds (today they fall into the Ready branch). It hands `apk_*` kinds to `mac_gradle.answer`, and `issue_cards` adds `mac_gradle.pending_cards`, both by lazy import.

Tests:
1. `stop_job` on a failed job frees the project for `build_propose`.
2. `merge_job` refuses a dirty `main`; on a clean one it makes a merge commit; no `git push` runs.
3. A conflict leaves `main` unchanged.
4. A passed command asked again at the same tree id makes no card; after a new commit, it does.
5. A card of kind `bogus` is refused.

## B2: tool bodies

Behavior:
1. New `build_stop(project?)` calls `stop_job`, with no hold.
2. New `build_ready(project?)` calls `mark_ready`. New `build_merge(project?)` marks a finished job ready and issues the `build_merge` card. It never merges.
3. G3: with no project, every `build_*` tool uses the only matching job. With 0 it says none waits. With 2 or more it names them and asks which.
4. New `build_answer(project?, answer)` calls `answer_question`.
5. New `apk_build(project, task)`, task `test` or `apk`, calls `mac_gradle.propose` by lazy import.

Tests:
1. One job waits; `build_approve` with no project answers its card.
2. Two jobs wait: the reply names both; nothing runs.
3. `build_stop` with no project stops the only failed job.
4. `build_merge` makes a card and leaves `main` unchanged.
5. `build_answer` with a blank answer raises `ArgError`.

## B3: wiring

Behavior:
1. `REGISTRY`, `MAY_LAUNCH` and the system prompt add the 5 new tools; `build_approve` gets an optional project.
2. `PHONE_HELD_TOOLS` adds `build_merge` and `apk_build`.
3. G4: line 1125 stops taking his text as the answer unread. `decide()` gets his text with the build question as the pending question. The model picks `build_answer` or any other tool.
4. On another tool, the question stays armed with its old deadline.

Tests:
1. A question is pending; "how is the agentic-os build going" makes the stub pick `build_status`; the job still waits.
2. The stub picks `build_answer` with "yes": the job resumes.
3. An expired question frees his words.
4. The 5 new tools have typed fields only.

## B4: Mac gradle (G6)

Behavior:
1. `propose` saves an `apk_build` card. Nothing runs before a tap.
2. On a yes, it stops under 20 GB free (`shutil.disk_usage`). It copies `phone/android/local.properties` into the job worktree.
3. It runs, from the worktree's `phone/android`, unsandboxed, no shell, 15 min limit: `./gradlew --no-daemon -Dorg.gradle.jvmargs=-Xmx2g -Pkotlin.compiler.execution.strategy=in-process testDebugUnitTest` (or `assembleDebug`). `JAVA_HOME` is `/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home`.
4. A watcher kills the process tree over 6 GB.
5. After `assembleDebug`, a separate `apk_install` card names `app/build/outputs/apk/debug/app-debug.apk`. A yes runs `adb install -r` with exactly one device. Each build and install needs its own tap.
6. After install, Skip or failure, it deletes the worktree's `build`, `app/build` and `.gradle` dirs.

Tests (fake runner):
1. Under 20 GB free, nothing runs.
2. An `apk_install` card appears only after `assembleDebug` passed.
3. A fake tree at 7 GB is killed.
4. Zero or two adb devices: no install.
5. Scratch dirs are gone after the run.

## B5: phone cards

Behavior: `CARD_KINDS` and the labels gain these kinds.

| Kind | Yes | No | Title |
|---|---|---|---|
| `build_failed` | Dismiss | Keep | Build failed: project |
| `build_merge` | Merge | Not now | Merge into main: project |
| `apk_build` | Build | Skip | Build app on Mac: project |
| `apk_install` | Install | Skip | Install on phone: project |

Tests:
1. Each new kind parses, with buttons.
2. Labels match the table.
3. An unknown kind gives no card.

## Open questions

1. Merge by Mac typing too? Example: "merge the agentic-os build" typed at the Mac. Recommend: card tap only.
2. Dirty `main` at merge: refuse or stash? Example: an uncommitted `CLAUDE.md` edit. Recommend: refuse.
3. G5 after a code change: ask again? Example: a fix commit, then the same `pytest` command. Recommend: yes, ask again.
4. Gradle time limit? Example: a cold `assembleDebug` takes 6 min. Recommend: 15 min.
5. Keep the APK after install? Example: a second sideload. Recommend: delete it; `~/.gradle` stays.

Suggestions (not done): show merged jobs in `build_status`.
