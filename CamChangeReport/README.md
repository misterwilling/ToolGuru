# CAM Change Report

A Fusion add-in that compares a CAM program with an older state of itself and
writes a PDF of at most six pages for the programmer. Page 1 has every changed
area in one table and what to check before reusing them. After it, each area has
its steps before and now with a picture of each one's toolpath, and the reasons
somebody typed. Holes get a drawing of each step instead, made from the tool and
hole sizes, and a picture of the part that shows where they are.

Operations are matched by where they cut, not by name or id, so a drill that
became a spot, a drill and a ream reads as one replaced hole. The rules are in
`code/camchanges_lib/areas.py`.

It never changes, regenerates or saves a program. Showing toolpaths marks a
document as modified, so the pictures are taken in copies that the add-in opens
itself and closes without saving. They show the last saved state.

## Install

1. Unzip `CamChangeReport-<version>.zip` somewhere it can stay. Keep the folder
   name `CamChangeReport`.
2. In Fusion press **Shift+S**, open the **Add-Ins** tab, press **+**, pick the
   folder, and press **Run**.
3. In the **Manufacture** workspace, open the **Change Report** tab.

## Use

1. Open your version of the program.
2. Name the older one in one of three ways:
   - pick it from the list of saved versions, by the date and time that Fusion's
     **History** shows for the programmer's last save;
   - open it from **History** (**More**, then **Open**) and compare with "The older
     version I have open"; or
   - type a date and time. The last version saved by then is opened.
3. Press **Compare**. Add a note or reasons, leave out what is not worth sending, and press
   **Make PDF report**.

## What it cannot do

- Show a picture of a toolpath that is out of date: it says so instead.
- Draw the depth of a hole to scale. Only the widths in those drawings are.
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
