# Hand-over: start here

This is for an AI coding agent (or a developer) picking this repository up with
no other context. It says what the software is, how to get it running from
nothing, how it is put together, what has been decided, and what is still
open. Read it once, top to bottom, before changing anything.

The person you will be working for runs a CNC shop and programs the machines.
They are not a software developer. Explain things in plain language, say
plainly what you have and have not checked, and do not ask them to read code.

## 1. What this is

Two programs and one file format, all in this repository:

| Part | Where | Runs in | What it does |
|---|---|---|---|
| **ToolGuru** | repo root (`ToolGuru.py`, `code/`, `webapp/`) | Autodesk Fusion, Manufacturing workspace | Scans past CAM programs, collects the tools they used, collapses duplicates, tallies usage, suggests near-duplicates, and writes a "holding" tool library. |
| **Mastercam harvester** | `mastercam-harvester/` | Mastercam 2022 | Reads past Mastercam part files and writes a scan file plus a de-duplicated Mastercam tool library. |
| **Scan file** | `harvest.jsonl` (never in the repo) | | What the harvester writes and ToolGuru's "Import scan file…" reads. The only link between the two. |

The purpose is to choose a standard tool library from evidence: which cutters
were really used, how often, for how long, in which holders.

ToolGuru is a Python backend plus a React/TypeScript palette (a web page shown
inside Fusion). The harvester is one C# file compiled with the compiler that
ships with Windows.

## 2. What to read, in order

1. This file.
2. `AGENTS.md`: the rules. Every rule has an id (PY-1, TEST-2, GIT-1…) so you
   can cite it. `CLAUDE.md` imports it. **These rules are binding.** They come
   from a general kit for Fusion add-ins, so a few cover things this add-in
   does not have (joints, secrets, a `.env.example`). Its "First run" audit
   was done when the add-in was started; do not repeat it unless asked.
3. `docs/SCOPE.md`: the original scope: what the tool is for and its
   read-only rule. It predates the Mastercam work; where it and this file
   differ, this file is current.
4. `docs/PROGRESS.md`: the detailed history, feature by feature, with what was
   measured in live Fusion. Long. Search it when you touch a feature. It is
   history: "not yet" in an old entry may no longer be true.
5. `mastercam-harvester/README.md`: only if you touch the harvester or the
   import.
6. `ARCHITECTURE.md` and `PRACTICES.md`: reference for Fusion add-in patterns
   and testing craft. Look things up; do not read them through. Parts of
   `ARCHITECTURE.md` (joints, picking, preview geometry) do not apply to this
   add-in.

## 3. From nothing to running

You need Windows or macOS for Fusion itself. The unit tests run anywhere.

| Tool | Version used | For |
|---|---|---|
| Git | any recent | |
| Python | 3.12 or newer (CI uses 3.12, development used 3.14) | unit tests. `requirements-dev.txt` installs pytest and coverage tools; pytest alone is enough to run the tests. |
| Node.js | 22 or newer (development used 24) | building and testing the palette |
| Autodesk Fusion | current | running the add-in and the in-Fusion tests |
| GitHub CLI (`gh`) | any recent | pull requests |
| Mastercam 2022 | | only for the harvester |

```
git clone https://github.com/misterwilling/ToolGuru.git
cd ToolGuru
git config core.hooksPath .githooks
python -m pip install -r requirements-dev.txt
python -m pytest code/toolguru_tests/ -q
cd webapp
npm ci
npm test
npm run build
```

What you should see: every pytest test passing, every Vitest test passing, and
a `webapp/dist/` folder. On 2026-12-24 that was 520 pytest tests and 153
Vitest tests; the numbers only grow, so far fewer means something was not
collected. `test_fusion_results.py` passes only while
`code/toolguru_tests/fusion_test_results.json` matches the source: after you
edit any `.py` under `code/`, expect exactly two failures there until the
in-Fusion tests have been re-run (section 6).

**The folder must be named `ToolGuru`.** Fusion requires the folder, the
`.py` launcher and the `.manifest` to share one name (PY-4). `git clone` does
this; GitHub's "Download ZIP" does not.

To load it in Fusion: **Utilities → Add-Ins → Scripts and Add-Ins** (Shift+S),
the **Add-Ins** tab, **+**, pick the `ToolGuru` folder, **Run**. A **ToolGuru**
tab appears in the **Manufacture** workspace; its button opens the palette.
The palette loads `webapp/dist/`, so it is blank until you have run
`npm run build` (BUILD-1).

To drive Fusion from an agent, register Autodesk's Fusion MCP server once
(`.mcp.json` already does this for tools that read it):

```
claude mcp add --transport http fusion http://127.0.0.1:27182/mcp
```

The `jgl-fusion-mcp` skill has the preflight. If the server is not reachable,
say so and use the "Run Tests" button instead (set `"enable_tests": true` in
`config.json` and restart the add-in). Never report a Fusion check as passed
when it did not run (MCP-1).

## 4. Map of the code

```
ToolGuru.py, ToolGuru.manifest   launcher and manifest (names must match the folder)
config.json                      debug and enable_tests switches
code/
  toolguru_entry_point.py        run() / stop()
  toolguru_commands/
    ids.py                       every UI and event id, in one place
    commandPalette/
      entry.py                   where the palette meets Fusion: opens the palette,
                                 routes palette actions, runs the scan loop
      actions.py                 what each action does. No Fusion imports: pure and tested
      state.py                   what the palette remembers between clicks
    testRunner/entry.py          runs the in-Fusion tests, writes the results file
    __init__.py                  adds and removes the toolbar tab, panel and commands
  toolguru_lib/                  the logic. Pure Python unless noted
    fusion360utils/              FUSION: add_handler (PY-2) and log (PY-1), as futil and gutil
    config_utils.py              reads config.json
    cutter.py                    which tools are "the same cutter" (the fingerprint)
    assembly.py                  holder and stickout of a tool
    records.py                   the two record types a scan produces; SCAN_LEVEL
    store.py                     the SQLite file: schema, upgrades, queries
    tally.py                     one line per cutter, or per assembly
    detail.py                    one cutter's detail screen
    presets.py                   cutting data (presets) read from a tool
    similar.py                   near-duplicate suggestions; applying merges
    holding.py                   which tools go in the holding library, and what is written
    saved.py                     named saved databases: save, load, merge
    settings.py                  the user's settings file
    scan_file.py, mastercam.py   reading a scan file; turning Mastercam data into records
    extract.py                   FUSION: reads a document's CAM data
    hub.py                       FUSION: lists hub folders, opens and closes documents
    library.py                   FUSION: writes and deletes ToolGuru's own tool library
    theme.py, tool_pictures.py   Fusion's light/dark theme; Fusion's own tool pictures
  toolguru_tests/                pytest. mock_adsk.py stands in for Fusion; factories.py makes made-up tools
  toolguru_fusion_tests/         tests that run inside Fusion against the real API
webapp/src/
  api/fusionBridge.ts            the only bridge to Python (TS-1)
  App.tsx, components/           thin screens
  utils.ts                       all the palette's logic, tested by utils.test.ts
                                 and scan.test.ts
  types/index.ts                 the shape of the state Python sends
mastercam-harvester/             the Mastercam add-in (see its README)
tools/
  make_release.py                builds the ready-to-install zip
  demo_preview.py                the palette in a browser, filled with made-up data
  time_refresh.py                times a refresh against made-up data of any size
docs/                            this file, SCOPE, PROGRESS, screenshots, the icon
```

How one click travels: the palette calls `sendToFusion(action, data)` →
`entry._on_html_event` looks the action up in `_handlers` → the handler does
any Fusion reading and calls a function in `actions.py` → `actions.view()`
rebuilds the **whole** state from the database → it goes back to the palette
as JSON → React redraws. There is no partial update.

That whole rebuild happens on Fusion's main thread, so its cost is how long
Fusion freezes per click. Keep `actions.view()` cheap, and measure it with
realistic amounts of data (thousands of operations) before and after a change
that touches it: `python tools/time_refresh.py --operations 6000`.

To look at the palette without Fusion, or to remake the README's screenshots,
run `python tools/demo_preview.py` after `npm run build` and open the address
it prints. Everything it shows is made up.

`config.json` is tracked and goes into the release zip, so commit it only with
`"enable_tests": false` and `"debug": false`. `debug` sends every log line to
Fusion's Text Commands window instead of only the forced ones.

## 5. The data

One SQLite file in the user's home folder, `~/.toolguru/toolguru.sqlite`,
with `settings.json` beside it and named copies in `~/.toolguru/saved/`.
Nothing is stored in the add-in folder, in Fusion documents, or in the repo.

| Table | Holds |
|---|---|
| `documents` | one row per scanned program: id, version, name, project, dates, when and at what level it was scanned, transform time that could not be given to a tool |
| `observations` | one row per operation's use of a tool: setup, machine, operation, strategy, cutter key, holder, stickout, speed and feed, preset, cutting time, the cutter's normalized geometry (`cutter_fields`), and the whole tool as scanned (`tool_json`) |
| `merged_cutters` | the user's "treat these as the same" decisions |
| `not_similar` | suggestions the user answered "not the same" |
| `library_picks` | cutters ticked for the holding library, and the assembly chosen for each |
| `scan_job`, `scan_items` | the folder-scan queue, kept so a scan can resume |

Rules that follow from this design:

- **The raw tool is kept** (`tool_json`), so the duplicate rule can change
  without rescanning. It is also by far the largest thing in the file: do not
  load it for every row on every click (`Store.observation_rows(tools=False)`).
- **Rescanning replaces.** `replace_document` deletes a program's old rows
  first, so counts never double.
- **A new column needs an upgrade path**, because older data files must gain
  it on open. That is three edits and a test: the field on `DocumentRecord`
  or `ObservationRecord` in `records.py` (the column lists are taken from
  those dataclasses), the column in `_SCHEMA`, and an entry in
  `_ADDED_DOCUMENT_COLUMNS` or `_ADDED_COLUMNS` in `store.py`, which
  `_upgrade` applies. The test drops the column and reopens the file;
  `test_scan_file.py` and `test_rescan.py` have examples.
- **Raise `records.SCAN_LEVEL`** when a scan starts recording something new,
  so unchanged programs are read again.
- **Nothing merges by itself.** Merges are applied to rows on their way to
  the screen (`similar.apply_merges`); stored observations are never altered.

## 6. Testing: three layers

| Layer | Command | What it can prove |
|---|---|---|
| Python unit (pytest) | `python -m pytest code/toolguru_tests/ -v` | all logic, against a mocked Fusion |
| Palette unit (Vitest) | `cd webapp && npm test` | formatting, sorting, filtering |
| In Fusion | `run_and_save()` through the Fusion MCP server, or the "Run Tests" button | that the real Fusion API behaves as the code assumes |

A change is done when (DONE-1):

1. Both unit layers pass, and each new behaviour has a test that would fail
   without it. Assert specific values (TEST-2).
2. `webapp/` is rebuilt if anything under `webapp/src/` changed.
3. **If any `.py` file under `code/` changed** (other than `code/toolguru_tests/`):
   restart the add-in in Fusion, run the in-Fusion tests, and commit the
   updated `code/toolguru_tests/fusion_test_results.json`. That file carries a
   hash of the source. CI recomputes it and fails when it is stale. This
   cannot be done without a running Fusion; if you have none, say so plainly
   and leave the pull request unmerged.

On 2026-12-24 the in-Fusion suite was 38 tests. The results file records how
many ran.

Useful when driving Fusion through MCP:

- Fusion keeps old Python modules loaded, so after editing code the add-in
  must be restarted. **Do not** call the launcher's own `stop()` and `run()`:
  handlers registered from an MCP script die with the script and the button
  goes dead. Restart it through Fusion's own list of add-ins, as below.
- `import toolguru_commands.commandPalette.entry as x` fails, because the
  package rebinds that name. Use `importlib.import_module(...)`, or
  `from ... import name`.
- The in-Fusion tests open and close scratch documents. Do not run them, or
  any script that is not read-only, while the person has unsaved work open,
  unless they say to.

Three scripts, each one MCP call, in this order. They are written out because
improvising the restart is the easiest way to leave the add-in dead.

1. Look first (read-only). Stop if a document is modified or a scan is
   running.

```python
import adsk.core, sys

def run(_context: str):
    app = adsk.core.Application.get()
    docs = app.documents
    print('documents', docs.count, 'modified',
          sum(1 for i in range(docs.count) if docs.item(i).isModified))
    for i in range(app.scripts.count):
        s = app.scripts.item(i)
        if s.name == 'ToolGuru' and s.isAddIn:
            print('ToolGuru running', s.isRunning)
    mod = sys.modules.get('toolguru_commands.commandPalette.state')
    print('scan running', mod.state.scan_running if mod else None,
          'busy', mod.state.scan_busy if mod else None)
```

2. Restart the add-in on the new code.

```python
import adsk.core, sys

def run(_context: str):
    app = adsk.core.Application.get()
    found = None
    for i in range(app.scripts.count):
        s = app.scripts.item(i)
        if s.name == 'ToolGuru' and s.isAddIn:
            found = s
    if found is None:
        raise RuntimeError('ToolGuru is not in this Fusion: add it by hand first')
    mod = sys.modules.get('toolguru_commands.commandPalette.state')
    if mod is not None and (mod.state.scan_running or mod.state.scan_busy):
        raise RuntimeError('a folder scan is running; not restarting')
    if found.isRunning:
        print('stop returned', found.stop())
    print('run returned', found.run(False))
```

3. In a **separate** call (the add-in finishes starting only after the script
   above returns), run the tests and write the results file.

```python
import importlib

def run(_context: str):
    runner = importlib.import_module('toolguru_commands.testRunner.entry')
    result = runner.run_and_save()
    print({k: result[k] for k in ('tests_run', 'passed', 'failed', 'errors',
                                  'all_passed', 'codebase_hash')})
    for problem in result.get('failures', []) + result.get('error_details', []):
        print('PROBLEM', str(problem)[:1500])
```

Then run pytest again: `test_fusion_results.py` should pass, and the changed
`fusion_test_results.json` goes in the same commit.

**The harvester is not covered by any of this.** GitHub's checks do not build
or test it. A harvester change is done when
`mastercam-harvester\tests\run_tests.cmd` passes (80 checks on 2026-12-24),
`BUILD` has been raised, and a person has run the new build inside Mastercam.
See `mastercam-harvester/README.md`.

## 7. What has been decided

These were chosen by the owner, mostly after seeing real data. Do not
re-open them without being asked.

**Identity**

- Two tools are the same **cutter** when type, cutter material and geometry
  match after converting to millimetres and rounding to 0.001 mm. Holder,
  stickout, tool number, description and feeds are deliberately left out.
- An **assembly** is cutter + holder + stickout. The list can be counted
  either way. Holders match on product id or on profile shape; stickouts
  within a tolerance (default 0.5 mm) are one assembly.
- **Similar** means the same cutting end (type, diameter, flutes, corner
  radius, angles, thread pitch). The user merges; the merged line is named by
  its most-used cutter and can be split again.

**Scanning**

- Scanned programs are **read-only**: opened, read, closed without saving.
- Usage is counted from operations, never from a tool merely sitting in a
  program's tool list. Suppressed operations are skipped.
- Cutting time is read only from a saved, valid toolpath. Nothing is ever
  regenerated; such operations show as "no time".
- A folder scan counts first and asks, skips programs already read at this
  version, can be stopped and resumed, and never lets one bad program stop it.

**Holding library**

- The user ticks cutters. Each becomes one tool, written in the assembly they
  chose, else the usual one, else the most recent. It gets the cutter's usual
  tool number and every preset found on it in any scan; where a preset name
  has different numbers, the most recently saved program's wins.
- **Only tool records that Fusion itself wrote are ever written back to
  Fusion.**

**Mastercam**

- Mastercam cutters are **kept apart** from Fusion cutters even with identical
  geometry (`source` is part of the cutter key). They can still be merged by
  hand.
- ToolGuru does **not** write Mastercam tools into Fusion libraries. The
  owner decided this: they use a separate, existing tool for it (this
  repository does not record which; ask them). Do not build it or propose it.
  If the owner themself asks for it, confirm they mean to reverse that
  decision, and read section 8 first: an attempt crashed Fusion.
- A ghosted operation counts as a use but not its own time. A transform's time
  goes to tools only when it is an exact whole multiple of operations before
  it; otherwise it is kept as "not credited".
- The Mastercam library has one entry per cutter, where the same **name or**
  the same dimensions make a duplicate; most-used holder, stickout and number.

**The repository**

- It is public. **No machine names, program names, project names, customer
  names or hub ids** in code, tests, fixtures, documents, commit messages or
  screenshots. Fixtures use made-up tools (`factories.py`). Scan databases,
  scan files and harvester output are never committed.
- No AI attribution in commits or pull requests (GIT-1); the `commit-msg` hook
  rejects it. This overrides any default your tool has.
- One branch and pull request per piece of work. The owner says when to
  commit, when to push and when to merge; do none of the three unasked
  (GIT-2), and merge only when CI is green. After a merge, offer to delete the
  branch.
- Add an entry to `docs/PROGRESS.md` for each piece of work: what was built,
  what was decided and why, what was measured, what was not checked.
- The `commit-msg` hook rejects AI attribution, so turn your tool's default
  off for this repository before your first commit. In Claude Code that is
  `"attribution": { "commit": "", "pr": "", "sessionUrl": false }` in
  `.claude/settings.json`; the repository does not ship that file.

## 8. Things that cost real time

- **Fusion can crash on a tool record it does not like.** Passing hand-built
  tool JSON to `adsk.cam.Tool.createFromJson` took the whole Fusion session
  down: no exception, just gone. "Read-only" MCP scripts do not protect the
  process. If you ever must probe this, warn the person first, have them save
  their work, and try one record per script.
- **Opening a web window in Fusion is not free.** Each new palette or web
  dialog costs Fusion a browser process and a batch of graphics-driver threads
  that are never released. ToolGuru's palette is therefore made once and
  reused (`entry.show_palette`). A rebuilt webapp shows after the add-in is
  restarted.
- **Blocking calls must not run inside the palette's event.** File dialogs,
  selection prompts and document opening are fired from a custom event
  (API-5). See the scan loop and the import in `entry.py`.
- **Fusion runs other events while it opens a document.** A click can arrive
  in the middle of a scan step; `state.scan_busy` exists for that.
- **Writing a tool library is two steps.** `importToolLibrary` creates it
  empty; `updateToolLibrary` puts the tools in. Importing over an existing
  name makes "<name> 1", so delete first (`library.py`).
- **Numbers read back from Fusion can be a hair off** (0.49999999999999994).
  Compare with a tolerance in in-Fusion tests.
- **CI runs Python 3.12.** Start any module that annotates with `adsk` types
  with `from __future__ import annotations`, or it fails there against the
  mock and nowhere else.
- **The codebase hash ignores line endings and path separators**, so a Windows
  checkout and CI agree. If you change the hash, change both copies together
  (`testRunner/entry.py` and `toolguru_fusion_tests/hash_utils.py`, TEST-4).
- **On Windows, shell here-documents mangle backslashes and quotes.** Write
  files with your file-writing tool, not with `cat <<EOF`.
- **Mastercam cannot be driven from outside.** Every harvester test is a
  person running the add-in. Read `mastercam-harvester/README.md` before
  asking them to.

## 9. Where it stands

Version 0.1.0. Built and used by one shop on one Windows PC, with a
pre-production Fusion build. macOS is listed in the manifest but has never
been tried.

Working: scan the active document; scan a hub folder; the tally by cutter or
by assembly; cutter detail with speeds, feeds and cutting data; similar
cutters with merge and split; the holding library; saved databases; reset with
backup; importing a Mastercam scan file; the Mastercam harvester and its
library.

Not started. These are the owner's to call for, and the first two wait on
them: there is no standard library in the Hub yet to compare against.

- Comparing a program against a standard library in the Hub (the original
  "milestone 5"). It also needs the per-job tool-number question in
  `docs/SCOPE.md` answered.
- An opt-in command that swaps a program's tools for standard ones
  ("milestone 6"). It would edit documents, so it must ask every time.
- Organising and naming the standard library.

Open. These can be picked up without waiting, in rough order of usefulness.
If you are not told what to do, ask which the owner wants rather than
choosing:

1. **A refresh still grows with the data.** It is about 0.16 s at 5,900
   operations. The next step is to keep the tally between actions instead of
   rebuilding it on every click.
2. **Harvester build 5 has not been run inside Mastercam.** It narrows down
   which operation breaks Mastercam's setup-sheet data on one program.
3. **A metric Mastercam part has never been seen.** The unit handling is
   covered by unit tests only.
4. **Mastercam's cycle time may include rapid moves**; Fusion's figure is feed
   time only. Never compared.
5. The smaller questions listed under "Open questions" in `docs/PROGRESS.md`
   and `docs/SCOPE.md`.
6. Whether Fusion's own tool pictures show in the palette inside Fusion has
   only been confirmed in a browser. An in-Fusion test checks the picture
   files exist.

## 10. Making a release

`python tools/make_release.py` builds `release/ToolGuru-<version>.zip`: the
add-in with the palette already built and the tests left out, in a folder
named `ToolGuru`. It takes **only files git tracks**, plus the built palette,
so `git add` a new file before building, and it refuses to run when the
palette is older than its source.

To make a new version:

1. Raise `version` in `ToolGuru.manifest` (the zip is named from it) and in
   `webapp/package.json`, and the version named in section 9 above.
2. `cd webapp && npm ci && npm run build`, then `python tools/make_release.py`
   from the repository root, on `main` after the work is merged.
3. Publishing is outward-facing: **ask first**, and show the owner what is in
   the zip. Then:
   `gh release create v<version> release/ToolGuru-<version>.zip --title "ToolGuru <version>" --notes "<what changed, in plain words>"`

`README.md` sends shop users to the latest release, so its install steps only
work while one exists.
