# CAM Change Report

A Fusion add-in that compares a CAM program with an older state of itself and
writes a PDF of at most four pages for the programmer: the main changes, what to
check before reusing them, and each area of the part with how it was cut before
and how it is cut now, with the reasons somebody typed.

Operations are matched by where they cut, not by name or id, so a drill that
became a spot, a drill and a ream reads as one replaced hole. The rules are in
`code/camchanges_lib/areas.py`.

It never changes, regenerates or saves a program.

## Install

1. Unzip `CamChangeReport-<version>.zip` somewhere it can stay. Keep the folder
   name `CamChangeReport`.
2. In Fusion press **Shift+S**, open the **Add-Ins** tab, press **+**, pick the
   folder, and press **Run**.
3. In the **Manufacture** workspace, open the **Change Report** tab.

## Use

1. Open your version of the program.
2. Name the older one in one of two ways:
   - open it from Fusion's **History** (**More**, then **Open**) and compare with
     "The older version I have open"; or
   - type the date and time of the programmer's last save, as History shows it.
     The last version saved by then is opened. This needs a hub that numbers its
     versions; where it does not, use History.
3. Press **Compare**. Add a note or reasons, leave out what is not worth sending, and press
   **Make PDF report**.

## What it cannot do

- Compare toolpaths move by move: Fusion does not give add-ins the moves. It
  compares cutting time and distance, and the settings behind them.
- Tell CAD features apart in an imported model such as a STEP file. It compares
  size, volume, area and number of faces instead.
- Compare NC program settings or edited G-code.

## For developers

Follows the repository's `AGENTS.md`. `code/camchanges_lib/` holds the logic;
the modules marked FUSION in their first line touch the Fusion API.

```
python -m pytest code/camchanges_tests/ -q
cd webapp && npm ci && npm test && npm run build
python tools/make_release.py
```

Fingerprints, notes and `last-run.txt` (timings, counts and whatever Fusion
refused) are kept in `~/.camchangereport`. They hold data from real jobs: never
commit them.

There are no in-Fusion tests yet, and the repository's CI does not run this
folder's tests. `fake_fusion.py` stands in for Fusion and follows Autodesk's
documentation, not a live check.
