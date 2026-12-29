"""Build the ready-to-install zip: python tools/make_release.py

Writes release/CamChangeReport-<version>.zip, which unzips to a folder Fusion
can load. Takes only files git tracks, plus the built palette.
"""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ADDIN = 'CamChangeReport'
ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    tracked = subprocess.run(['git', '-C', str(ROOT), 'ls-files'], capture_output=True,
                             text=True, check=True).stdout.splitlines()
    dist = ROOT / 'webapp' / 'dist'
    index = dist / 'index.html'
    if not index.exists() or any(
            (ROOT / p).stat().st_mtime > index.stat().st_mtime
            for p in tracked if p.startswith('webapp/src/')):
        raise SystemExit('Build the palette first: cd webapp && npm ci && npm run build')
    files = [p for p in tracked if p in (f'{ADDIN}.py', f'{ADDIN}.manifest', 'README.md')
             or (p.startswith('code/') and not p.startswith('code/camchanges_tests/'))]
    files += [p.relative_to(ROOT).as_posix() for p in dist.rglob('*') if p.is_file()]
    version = json.loads((ROOT / f'{ADDIN}.manifest').read_text(encoding='utf-8'))['version']
    target = ROOT / 'release' / f'{ADDIN}-{version}.zip'
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(ROOT / path, f'{ADDIN}/{path}')
    sys.stdout.write(f'{target} ({len(files)} files)\n')


if __name__ == '__main__':
    main()
