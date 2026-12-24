# MastercamHarvest probe - how to run it

This is a **feasibility probe**, not the finished tool. It opens a few Mastercam
2022 part files, reads the tool data out of them, and writes down what it could
and could not reach. It never saves a part file.

## Before you start

1. Pick two or three Mastercam part files you know well (ideally ones where you
   remember the tools, holders and stickouts).
2. **Copy** them (do not move them) into the `TestParts`
   folder that sits next to this file. The probe only ever looks in `TestParts`.

## Run it

1. Start **Mastercam 2022**. Leave it on the blank part it starts with. If you
   have real work open, save and close it first: the probe closes whatever is
   open **without saving**.
2. Click the **Home** tab, then **Run Add-In** (in the Add-Ins group at the
   right-hand end). Keyboard shortcut: **Alt+C**.
3. A file-open window appears. Click in the address bar at the top, paste the
   path of this folder, press Enter, then pick **MastercamHarvestProbe4.dll**
   and click **Open**.
4. A box asks "Continue?". Click **Yes**.
5. Watch while it works. If Mastercam shows any pop-up while a file is opening,
   note roughly what it said and which button you clicked. That is one of the
   things being tested.
6. When "Probe finished" appears, click **OK**.

## What version 4 tests

Version 4 looks at how much cutting time each tool gets when a program uses
transform (pattern) operations. It does two things:

1. Asks Mastercam to write its setup-sheet data for each part to a file, for
   the up-to-date operations only, with no dialog.
2. Optional, and it asks you first: posts ONE transform operation, to see
   exactly which tools it runs. The NC file goes into the probe's own
   `posting_test` folder. Your post processor may show its own prompts.

If Mastercam shows any pop-up during the run, note what it said. There is
nothing to check in Mastercam afterwards.

## What it leaves behind

None of it is meant to be shared (it contains your program and machine names):

- `probe_report_v4.json` - everything it read
- `probe_log_v4.txt` - a step-by-step log, useful if something went wrong
- `setup_sheet_xml/` - the setup-sheet data files
- `posting_test/` - the posted NC and NCI text from the optional test
- `tooldb_tests/` - test tool libraries from version 2

## If something goes wrong

- **Mastercam says it cannot load the add-in**: note the exact message.
- **Mastercam crashes or hangs**: nothing was saved. `probe_log_v4.txt` shows the
  last step it reached.

## Rebuilding (only needed if the source changes)

Close Mastercam, then double-click `build_probe.cmd`. It uses the C# compiler that
ships with Windows; nothing needs installing.
