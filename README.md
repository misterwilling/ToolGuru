# ToolGuru

**Find out which tools you really use, so you can build a standard tool
library from evidence instead of memory.**

ToolGuru is an add-in for Autodesk Fusion. It reads your past CAM programs,
collects every tool they used, collapses the duplicates, and shows how often
and for how long each one actually cut. A companion add-in does the same for
Mastercam 2022 part files.

![The tally: one line per cutter, with programs, operations and cutting time](docs/screenshot-tally.jpg)

_The screenshots use made-up tools and programs._

## What it does

- **Scans programs without changing them.** One open document, or a whole
  folder in your hub. Each program is opened, read and closed without saving.
- **Collapses duplicates.** The same cutter entered five times, under
  different tool numbers or in inches and millimetres, is one line.
- **Tallies real use.** Programs, operations and cutting time per cutter, with
  first and last use. Count by cutter, or by assembly (cutter + holder +
  stickout).
- **Shows each cutter's detail.** Geometry, the speeds and feeds it ran at,
  its cutting data, and the tool numbers, holders and machines it was used
  with.
- **Suggests near-duplicates.** Cutters with the same cutting end are shown
  side by side. You decide which are really one tool. Nothing merges by
  itself, and a merge can be split again.
- **Writes a holding library.** Tick the cutters you want and ToolGuru writes
  them to a tool library in Fusion, each in its usual holder with its usual
  tool number and all its cutting data.
- **Reads Mastercam too.** The [Mastercam harvester](mastercam-harvester/README.md)
  reads Mastercam 2022 part files. ToolGuru imports the result and lists those
  cutters beside the Fusion ones.

![One cutter's detail](docs/screenshot-detail.jpg)

## Before you rely on it

ToolGuru was built for one shop and has been used on one Windows PC. It is
shared in case it is useful to others.

- **Windows:** used daily. **macOS:** never tried.
- **Rotating tools only:** milling cutters, hole-making tools, probes and
  holders. Turning, waterjet, laser and plasma tools are left out.
- **Version 0.1.0.** Expect rough edges.
- It only ever writes its own data file and its own tool library. Your
  programs are read, never saved.

## Install

1. Download `ToolGuru-<version>.zip` from the
   [Releases page](https://github.com/misterwilling/ToolGuru/releases/latest).
2. Unzip it somewhere permanent. You get a folder named **ToolGuru**. Keep
   that name: Fusion will not load it under another one.
3. In Fusion, open **Utilities → Add-Ins → Scripts and Add-Ins** (or press
   **Shift+S**).
4. On the **Add-Ins** tab, click **+**, pick the **ToolGuru** folder, then
   select ToolGuru in the list and click **Run**.
5. Switch to the **Manufacture** workspace. A **ToolGuru** tab appears; its
   button opens the ToolGuru panel.

Tick **Run on Startup** in the Add-Ins list if you want it loaded every time.

"Download ZIP" on the GitHub page is the source code, not an installable
add-in: the panel has to be built first. Use the Releases page, or see
"For developers" below.

## First use

1. Open a program you know well and click **Scan active document**. Check the
   tally against the tools you remember using.
2. Click **Scan a folder…** to read a whole hub folder. ToolGuru counts the
   programs first and asks before it starts. You can stop and resume.
3. Click a line to see that cutter's detail.
4. Click **Similar…** to go through cutters that are probably one tool entered
   slightly differently.
5. Tick the cutters you want to keep and click **Write holding library**. They
   appear in Fusion's tool library under **Local → ToolGuru Holding**.

Scanning the same program twice does not double its counts, and a folder scan
skips programs it has already read.

## Your data

Everything ToolGuru knows is kept in one file on your own computer, in a
`.toolguru` folder inside your user folder. Nothing is sent anywhere and
nothing is stored in your Fusion documents.

- **Databases…** saves named copies, loads one back, or merges one in.
- **Reset data** empties the data after you type RESET. It saves a backup copy
  first, named `toolguru-backup-<date>-<time>.sqlite`, beside the data file in
  the `.toolguru` folder.

To get a reset back: copy that backup file into the `saved` folder inside
`.toolguru`. It then shows up under **Databases…**, where you can load it.

## Mastercam

To include Mastercam programs, build and run the
[Mastercam harvester](mastercam-harvester/README.md) inside Mastercam 2022,
then click **Import scan file…** in ToolGuru and pick the `harvest.jsonl` it
wrote.

- Mastercam cutters are listed on their own lines, marked **Mastercam**, even
  when a Fusion cutter has the same geometry. You can merge the two by hand.
- They cannot be ticked for the Fusion holding library. The harvester writes
  its own de-duplicated Mastercam tool library instead.

## For developers

ToolGuru is a Python backend with a React and TypeScript panel. To work on it:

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

Then load the `ToolGuru` folder in Fusion as described under Install.

- **[docs/HANDOFF.md](docs/HANDOFF.md)** is the place to start, for a person
  or an AI coding agent: how the code is laid out, how to test it, what has
  been decided and what is still open.
- **[AGENTS.md](AGENTS.md)** holds the rules the code follows.
- **[docs/SCOPE.md](docs/SCOPE.md)** says what the tool is for, and
  **[docs/PROGRESS.md](docs/PROGRESS.md)** is the detailed history.

There are three layers of tests: Python unit tests, panel unit tests, and
tests that run inside Fusion against the real API. A change to the Python code
is not finished until the in-Fusion tests have been re-run; the hand-over
document explains why and how.

## Licence

[MIT](LICENSE). Use it at your own risk: check a tool library against what you
know before you trust it on a machine.

Fusion and Mastercam are trademarks of their owners. ToolGuru is not made or
endorsed by Autodesk or by CNC Software. The tool pictures shown in the panel
are read from your own Fusion installation and are not part of this
repository.

The project's structure, rule set and test scaffolding come from the "Fusion
360 Add-In Bootstrap" kit (the `jgl-fusion` skills).
