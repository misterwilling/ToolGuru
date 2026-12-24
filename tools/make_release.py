"""Build the ready-to-install zip of the add-in.

    python tools/make_release.py

writes release/ToolGuru-<version>.zip. Unzipped, it is a folder named
ToolGuru that Fusion can load as it is: the add-in's own files with the
palette already built, and nothing a user does not need (tests, sources of
the palette, documents for developers, the Mastercam harvester).

Only files git knows about go in, plus the built palette, so nothing that
happens to be lying in the working folder can end up in a release. The
version comes from ToolGuru.manifest. Standard library only.

Publishing the zip is a separate, deliberate step (`gh release create`).
"""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ADDIN = 'ToolGuru'

# What the add-in needs to run, from the files git tracks.
_ROOT_FILES = {f'{ADDIN}.py', f'{ADDIN}.manifest', 'config.json', 'LICENSE', 'README.md'}
_CODE = 'code/'
# Tests are for developers. The "Run Tests" button is off unless config.json
# turns it on, and finds no tests when it is.
_LEFT_OUT = ('code/toolguru_tests/', 'code/toolguru_fusion_tests/', 'code/lib/coverage_pkg/')
# The README's pictures, so it still reads properly from inside the zip.
_PICTURES = ('docs/screenshot-',)
_DIST = 'webapp/dist/'


def plan(tracked: list[str], built: list[str]) -> list[tuple[str, str]]:
    """Which files go in the zip, as (path in the repo, path in the zip).

    `tracked` are the files git tracks and `built` the files of the built
    palette, all as forward-slash paths from the repo root."""
    chosen = []
    for path in tracked:
        wanted = (path in _ROOT_FILES
                  or (path.startswith(_CODE) and not path.startswith(_LEFT_OUT))
                  or path.startswith(_PICTURES))
        if wanted and '__pycache__' not in path and not path.endswith('.pyc'):
            chosen.append(path)
    chosen += [path for path in built if path.startswith(_DIST)]
    return [(path, f'{ADDIN}/{path}') for path in sorted(set(chosen))]


def missing(entries: list[tuple[str, str]]) -> list[str]:
    """What a zip made from `entries` would lack to load in Fusion."""
    names = {name for _, name in entries}
    needed = [f'{ADDIN}/{ADDIN}.py', f'{ADDIN}/{ADDIN}.manifest',
              f'{ADDIN}/code/toolguru_entry_point.py',
              f'{ADDIN}/code/toolguru_commands/commandPalette/entry.py',
              f'{ADDIN}/webapp/dist/index.html']
    return [name for name in needed if name not in names]


def stale(sources: list[Path], built_index: Path) -> list[Path]:
    """The palette sources that changed after the palette was last built."""
    if not built_index.exists():
        return sources
    built_at = built_index.stat().st_mtime
    return [path for path in sources if path.stat().st_mtime > built_at]


def version(root: Path) -> str:
    return json.loads((root / f'{ADDIN}.manifest').read_text(encoding='utf-8'))['version']


def build(root: Path, out_dir: Path) -> Path:
    tracked = subprocess.run(
        ['git', '-C', str(root), 'ls-files'], capture_output=True, text=True,
        check=True).stdout.splitlines()
    dist = root / 'webapp' / 'dist'
    built = [path.relative_to(root).as_posix() for path in dist.rglob('*') if path.is_file()]
    old = stale([root / path for path in tracked if path.startswith('webapp/src/')],
                dist / 'index.html')
    if old:
        raise SystemExit(
            'The palette is not built, or is older than its source '
            f'({len(old)} file(s) newer). Run:  cd webapp && npm ci && npm run build')
    entries = plan(tracked, built)
    lacking = missing(entries)
    if lacking:
        raise SystemExit('The zip would not load in Fusion. Missing: ' + ', '.join(lacking))

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f'{ADDIN}-{version(root)}.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for source, name in entries:
            archive.write(root / source, name)
    return target


if __name__ == '__main__':
    repo = Path(__file__).resolve().parent.parent
    made = build(repo, repo / 'release')
    with zipfile.ZipFile(made) as archive:
        count = len(archive.namelist())
    sys.stdout.write(f'{made}  ({count} files, {made.stat().st_size // 1024} KB)\n')
