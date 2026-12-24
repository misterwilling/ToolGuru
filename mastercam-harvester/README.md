# ToolGuru Mastercam harvester

A small add-in for **Mastercam 2022** that reads past part files and writes
down the tools they used. It is the Mastercam half of ToolGuru:

- It writes a **scan file** (`harvest.jsonl`) that ToolGuru imports with
  "Import scan file…", so Mastercam programs are tallied beside Fusion ones.
- It writes a **de-duplicated Mastercam tool library**
  (`ToolGuru Mastercam Library.tooldb`), one entry per cutter.

It is separate from the Fusion add-in in the rest of this repository. The two
never talk to each other; the scan file is the only link.

**It never saves a part file.** It opens each one, reads it, closes it without
saving, and then checks the file on disk is byte-for-byte what it was before.
If one has changed, the run stops.

## What is proven and what is not

| | State |
|---|---|
| Reading 52 real part files unattended, all left unchanged on disk | Proven (builds 3 and 4, 2026-11-27) |
| Answering Mastercam's pop-ups by itself | Proven (20 of 20 in the build 4 run) |
| The tool library: one entry per cutter, most-used holder and number | Proven (57 of 57 entries checked against the plan) |
| Build 5's narrowing-down of a failing setup sheet | Compiles and passes its offline checks. **Not yet run inside Mastercam.** |
| Metric part files | Never seen. Every part so far was an inch part. |
| Lathe and wire programs, other Mastercam versions | Not tested. |

## What you need

- Windows with **Mastercam 2022** installed in its usual place
  (`C:\Program Files\Mastercam 2022\Mastercam`). Another version or folder
  means editing the `MC` line in the `.cmd` files, and is untested.
- Nothing else. The add-in is built with the C# compiler that ships with
  Windows (.NET Framework 4, C# 5 syntax only).

## Build it

Double-click `build_harvester.cmd`. It writes
`ToolGuruMastercamHarvester<BUILD>.dll` next to itself.

Mastercam keeps a loaded add-in locked and cached until it exits. So **every
build needs a new file name**: raise `BUILD` in `build_harvester.cmd` each time
the source changes, and raise `Version` and `ReadLevel` in `src\Harvester.cs`
with it when the build reads something new (files read by an older build are
then read again instead of skipped).

## Run it

Nothing can drive Mastercam from outside. A person has to do this:

1. In Mastercam, save and close any real work. The harvester closes whatever
   is open **without saving**.
2. Make sure any network folders the parts refer to are reachable. A part that
   points at an unreachable folder still opens, but can take a minute or more.
3. Click the **Home** tab, then **Run Add-In** (keyboard: **Alt+C**).
4. Pick the `ToolGuruMastercamHarvester<BUILD>.dll` you built and click
   **Open**.
5. Choose the folder of part files, and say whether to look in the folders
   inside it.
6. If more than 50 files are waiting it asks whether to read only the first
   50. A last box says how many files it will read. Click **Yes** to start.
7. Leave Mastercam alone while it works. Parts flash open and closed, some of
   them twice.
8. When "Harvest finished" appears, read what it says and click **OK**.

Run it on the same folder, or a bigger one, at any time. Files already read
are skipped unless they have changed.

## What it writes

Everything goes in a `harvest_output` folder next to the DLL. **None of it
belongs in a public place:** it holds the shop's program, machine and tool
names. The repository's `.gitignore` keeps it out.

| File | What it is |
|---|---|
| `harvest.jsonl` | The scan file. One line of JSON per part file, each time it is read. ToolGuru imports this. |
| `ToolGuru Mastercam Library.tooldb` | The tool library. Open it in Mastercam's Tool Manager. |
| `harvest_log.txt` | A step-by-step log, with the time each file took and the wording of every pop-up. |
| `harvest_index.txt` | Which files are done, so a later run skips them. |
| `harvest_usage.txt` | Which tools each file used, for planning the library. |
| `library_plan.txt` | What the library was last built to hold. |

To start over from nothing, delete the `harvest_output` folder.

## The tool library

One entry for each cutter:

- Two tools are the same cutter when they have the **same name or the same
  dimensions**.
- The entry is written in the **holder and at the stickout most operations
  used**.
- It gets the **tool number most operations gave it**. Length and diameter
  offsets that matched the old number follow it; offsets that had been set
  apart are left alone.
- Every tool an operation used is covered. Tools that sit in a file unused
  are not.
- A tool whose programs only ever ran it in Mastercam's default holder is
  written as a tool on its own, with no holder.

"Most used" is not known until every file has been read. So the library is
planned after reading (`LibraryPlan` in the source, pure logic with offline
tests) and rebuilt from nothing whenever the plan has changed. To copy the
chosen tools the harvester reopens some part files a second time, with the
same safeguards.

The only way that works to put a tool in a `.tooldb` is to add a **whole tool
assembly** to an open library. Adding holder and cutter separately breaks it,
and Mastercam's own copy call reports success and copies nothing.

## Pop-ups

The harvester watches for pop-ups while it works and writes the wording of
every one into the log.

- **"Errors or Warnings"** (where "The active level is not visible!" appears
  when a part opens): no Mastercam setting turns this off, so the harvester
  presses its **OK**. It only does that while OK is the box's one button.
- **"Include these operations in setup sheet?"** (ghosted operations): it does
  not select ghosted operations, and answers **Yes** when a transform pulls
  one in anyway. That only affects setup-sheet data, which is read and then
  deleted.
- **Parts saved by a newer Mastercam** are skipped without being opened.
- **Any other pop-up** is left for the person at the keyboard. If one ever
  asks whether to save, the answer is **No**.

## The scan file format

`harvest.jsonl` is UTF-8, one JSON object per line. A part file that has been
read more than once has several lines; **the last line for a path is the one
that counts**. This is what ToolGuru's import (`code/toolguru_lib/scan_file.py`
and `mastercam.py`) relies on:

| Field | Meaning |
|---|---|
| `source` | Always `"mastercam"`. |
| `path` | The part file's full path. It identifies the program. |
| `status` | `"ok"` when the file was read. Anything else (`not_opened`, `newer_version`, `crashed`, `read_failed`) is counted, not imported. |
| `part_is_metric` | The part's unit. Sizes and feeds are held in the part's unit, whatever unit a tool was defined in. Absent before build 4. |
| `history.oldest`, `history.newest` | Dates from inside the part file: first and last used. |
| `disk_modified`, `harvested_at` | Fallback for the dates, and when it was read. Local time, `YYYY-MM-DDTHH:MM:SS`. |
| `machine_groups[]` | `id`, `name`, `machine_name` (the machine definition file), `machine_description`. |
| `operations[]` | One per operation, in program order. See below. |
| `tool_assemblies[]` | Mastercam's fuller record of each tool assembly, by `slot`. ToolGuru reads `tool.true_physical_length` and `tool.manufacturer` from it. |

Each operation carries `name`, `type`, `type_name` (the full type name, when
the setup sheet gave it), `comment`, `is_transform`, `posting` (false when
ghosted; absent before build 2), `out_of_date`, `machine_group_id`,
`toolpath_group`, `spindle_speed`, `feed_rate`, `cycle_time_seconds` (null
when the toolpath is out of date), and, when it has a tool:

- `tool`: `type`, `name`, `number`, `slot`, `is_metric`, `diameter`,
  `corner_radius`, `flute_length`, `shoulder_length`,
  `length_as_set_in_holder`, `shank_diameter`, `tip_diameter`, `flute_count`,
  `tip_angle`, `threads`, `manufacturer_code`, `material`.
- `holder`: `name`, and `segments[]` of `height`, `dia_lower`, `dia_upper`,
  listed from the spindle down.
- `assembly`: `slot`, `stickout`.

The file holds more than this (setup-sheet results, pop-ups, offsets, the
fields that could not be read). Read `src\Harvester.cs` for the rest.

Things about Mastercam's data that are easy to get wrong:

- A tool's `is_metric` is **not** the unit of its numbers. A 6 mm cutter in an
  inch part is `0.2362`.
- `overall_length` on a tool assembly is only the part below the holder.
  `true_physical_length` is the whole tool.
- A ball end mill's corner radius is half its diameter.
- `threads` is threads per unit of length, not a pitch.
- A transform operation has cycle time but no tool, and Mastercam does not say
  which operations it repeats. The
  [feasibility report](docs/FEASIBILITY_REPORT.md) in this folder explains
  what was tried.

## Check it without Mastercam running

```
tests\run_tests.cmd
```

It compiles the harvester together with `tests\HarvesterTest.cs` and runs
about 80 checks of everything that does not need Mastercam: the JSON, the
bookkeeping, the library plan, the narrowing-down, and the pop-up watcher. A
few Windows message boxes flash up and close by themselves while it runs.

Everything Mastercam itself does can only be checked by running the add-in
inside Mastercam, which costs a person a round trip. So pack as much as
possible into one run, write results to the log, and read the log afterwards
instead of asking what happened. A `.tooldb` is an SQLite file: after a run,
open it read-only to check the library (tables `TlAssembly`, `TlTool`,
`TlHolder`).

## When a change to the harvester is done

GitHub's checks do not build or test the harvester: they have no Mastercam.
So a change is done when `tests\run_tests.cmd` passes on a PC with Mastercam
2022, `BUILD` has been raised, and, for anything that touches a Mastercam call,
a person has run the new build inside Mastercam and the log and library have
been read afterwards. Say plainly which of those happened.

## Rules for anyone changing the code

1. **Read-only for part files.** Never call `FileManager.Save`, `SaveAs`,
   `SaveSome` or `SaveMCamDataToFile`, `Entity.Commit` or `Delete`,
   `Operation.Regenerate`, `MarkDirty` or `Post`. Keep the unchanged-on-disk
   check after every file that is opened.
2. **Change a copy, never the open part.** Renumbering is done on
   `TlAssembly.Clone()`.
3. **C# 5 only.** No string interpolation, no `?.`, no expression-bodied
   members: the in-box compiler rejects them.
4. **A new build is a new file name** (see "Build it").
5. **Never commit output.** `harvest_output`, `.tooldb` files, test parts and
   probe reports hold real names.
6. Mastercam's API documentation leaves out property types and `ref`/`out`.
   To see real signatures, load its DLLs with `Assembly.ReflectionOnlyLoadFrom`.
   Its pop-up wording can be found in the string tables of
   `Mastercam\en\*Res.dll`.

## What is in this folder

| Path | What |
|---|---|
| `src\Harvester.cs` | The whole add-in: reading, the scan file, the library, the pop-up watcher. |
| `build_harvester.cmd` | Builds it. |
| `tests\` | The offline checks and the script that runs them. |
| `docs\FEASIBILITY_REPORT.md` | What was found out before the harvester was written, in plain language. |
| `probe\` | The feasibility probe that proved each Mastercam call. Kept as working examples of the API; not needed to use the harvester. |

## Known limits

- On one of 52 trial programs Mastercam fails while producing setup-sheet
  data, so its operations get no full type names. The cause is not known.
  Build 5 narrows it down and records which operation it is; that has not
  been run yet. Everything else about that program is read normally.
- A box with a progress bar (Mastercam's "Machine Simulation") is ignored.
  Any other pop-up the harvester does not know is left for a person, so a run
  is only unattended as long as no new kind of pop-up appears.
- Each library entry carries its own copy of its holder, so the Tool
  Manager's holder list shows a holder once per tool that uses it.
