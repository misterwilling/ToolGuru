# Can tool data be harvested from Mastercam 2022 part files?

**Yes.** A small add-in running inside Mastercam 2022 can open part files one
after another, read every item on the list below, and write a Mastercam tool
library. Recommendation: build the full harvester this way, with the five
caveats under "What the harvester must handle" designed in from the start.

## How this was tested

A read-only probe add-in was run four times inside Mastercam 2022 (2026-11-21)
on copies of three real milling programs: 146 operations and 33 tool assemblies
in total. Every run read every field without a single failure and gave the
same numbers. The probe fingerprinted each part file before and after each
run: all three were byte-for-byte unchanged every time.

Not tested: lathe or wire programs, files from other Mastercam versions, files
whose machine definition is missing, and runs of more than three files.

## Data items

| Item | Verdict | Notes |
|---|---|---|
| Operation name | Reachable | |
| Operation type | Caveat | The add-in interface gives only a number, and all 3D high-speed toolpaths share one number. The full name ("3D High Speed (Dynamic OptiRest)", "Contour (Ramp)") comes from Mastercam's setup-sheet data instead, which worked on two of the three test programs. See "Setup-sheet data" below. |
| Machine group name | Reachable | |
| Machine name | Reachable | Given as the machine definition file name plus its description text. |
| Cutter type | Reachable | 30 named types. |
| Diameter, corner radius | Reachable | |
| Flute length, shoulder length | Reachable | |
| Overall length | Caveat | The value on the operation is really the stickout. The cutter's true length is on the tool assembly, and the probe read it there. |
| Shank diameter, flute count, tip angle | Reachable | |
| Tool number, tool name | Reachable | Use the cutter's name. The assembly's own label is often stale ("Copy of ...") or blank. |
| Manufacturer code | Reachable | The manufacturer's name is also available. |
| Cutter material | Reachable | |
| Inch / metric | Reachable | |
| Spindle speed, feed | Reachable | Plunge and retract feed too. |
| Holder name and library | Reachable | |
| Holder segment profile | Reachable | From 1 to 386 segments per holder in the test files. |
| Stickout (tool projection) | Reachable | Every operation that has a tool matched exactly one tool assembly. |
| Cycle time per operation | Caveat | Only when the toolpath is up to date: 18 of 146 operations were out of date and gave no time. Getting it would mean regenerating, which is never done. Where it was available, the per-operation times added up exactly to Mastercam's own program total. |
| Cutting time per tool | Caveat | Transform operations (pattern, rotate or mirror copies) carry time but no tool, and Mastercam does not split that time by tool anywhere that could be reached. In one program a single transform held 80% of the cutting time. See "Transform operations" below. |
| Part file modified date | Reachable | Stored inside the file, so it survives copying. |
| Part file created date | Caveat | The oldest date inside a file can be years before the job, when the file was started from an older file. The date on disk is the date of the copy. |

The cutter was read two independent ways (from the operation, and from the
tool assembly). They agreed on every field for all 122 operations that have a
tool.

## Batch opening

All three files opened from the add-in with no action needed, and closed
without saving. Two opened in about one second. One took 44 seconds on both
runs. The owner traced that to a network folder the file refers to being
unreachable, and fixed it; in the two later runs the same file opened in 1.6
seconds. Two independent ways of listing operations returned the same counts
(47, 33, 66).

Lesson for the harvester: a part that points at an unreachable network folder
opens slowly but still opens. Run the harvest with those folders reachable, and
log the open time per file so slow ones stand out.

Verdict: works unattended on these files. Not yet proven at archive scale.

## Writing a tool library

Works. The probe built a new `.tooldb` holding all 33 tool assemblies from the
three programs, with cutters, holders, holder profiles and stickouts, and it
was opened in Mastercam's Tool Manager with the tools showing. A direct look
inside the file confirmed 33 assemblies, 33 cutters and 33 holders.

Two things to know:

- **Mastercam does not remove duplicates for you.** The same tool used in two
  programs was added twice (33 in, 33 stored).
- **Mastercam's own "is this the same tool" test is too loose.** It called two
  cutters the same that differ in reach and stickout. The harvester should
  decide duplicates by its own rule, the same one ToolGuru uses, and add each
  unique tool once.

Of about twenty ways tried, the simple ones work (add a whole tool assembly to
the library) and the piecemeal ones do not (adding holder, cutter and assembly
separately). The details are in the source comments and the probe report.

## Setup-sheet data

Mastercam can write the data behind its setup sheet to a file with no dialog,
viewer or PDF. Tested in the third and fourth probe runs:

- It took 0.6 to 2.8 seconds per program and gave the full type name of every
  operation.
- It only covers operations that are selected, so the add-in selects them
  first. That selection is in memory only; nothing is saved.
- It failed on one of the three programs, the one with 17 out-of-date
  toolpaths, even when only the up-to-date operations were selected. The cause
  is not known. The harvester must treat this data as "use it when available".
- Mastercam leaves each data file in its shared reports folder and never
  cleans that folder up.

## Transform operations

A transform operation repeats other operations as a pattern, rotation or
mirror. It has cutting time but no tool of its own. Four routes were tried to
find out which tools that time belongs to:

| Route | Result |
|---|---|
| Ask the add-in interface for the operations a transform repeats | Not available. No such call exists. |
| Ask which operations use each tool | The transform is never listed under any tool. |
| Mastercam's setup-sheet data | Lists the transform as one line with its total time and no tool. In the owner's past setup-sheet data (79 transform entries), a tool is named only when the transform uses a single tool. Time per tool there leaves the transform out. |
| Post the transform operation and read the output | The posting call returned at once and wrote nothing. Not pursued further. |

What can be done with the data that is reachable:

- **Whole-number check.** In the one test program with an up-to-date
  transform, its time was exactly 4.000 times the total of the other
  operations: it repeats all of them four times. When a transform's time is an
  exact whole multiple of a set of operations, sharing it out in proportion to
  those operations is exact.
- **It will not always fit.** In the owner's past setup-sheet data, "repeats
  everything before it" fitted only about 1 in 10 transform entries, so
  transforms usually repeat only some operations. (That data is rounded to
  whole seconds and often covers only part of a program, so it is a rough
  guide, not a measurement.)

Recommendation: credit transform time to tools only when the whole-number
check proves which operations it repeats. Otherwise record it as "transform
time not credited to a tool" for that program. The tally then never claims
more than is known, and the trial run will show how much time ends up
uncredited. Counts of operations and programs per tool are not affected.

## What the harvester must handle

1. **Transform operations.** Apply the rule above, and show uncredited
   transform time separately.
2. **Operation type names.** Take them from the setup-sheet data when it is
   available, and fall back to a number-to-name table built from the programs
   where it was.
3. **Out-of-date toolpaths.** Record "no cycle time" rather than zero.
4. **Duplicates.** Use its own duplicate rule, not Mastercam's.
5. **Scale.** Try 20 to 50 files before the whole archive, write results as it
   goes, and be able to resume after a crash or a file that will not open.

## Practical facts

- Nothing was installed. The add-in is built with the C# compiler that ships
  with Windows.
- It is loaded with Home, Run Add-In, by picking the DLL. No other setup.
- Mastercam keeps a loaded add-in locked until it closes, so a rebuilt add-in
  needs a new file name or a Mastercam restart.
- Mastercam leaves a `.tooldbbak` backup next to every library the add-in
  opens. The harvester should tidy those up.
