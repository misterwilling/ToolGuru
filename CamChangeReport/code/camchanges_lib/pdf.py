"""Print a web page to PDF with the Microsoft Edge that Windows ships with."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

_TIMEOUT_S = 90
_WRITING_S = 30   # Fusion stands still meanwhile, so no longer than this


def find_browser() -> Path | None:
    for variable in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        folder = os.environ.get(variable)
        if folder:
            candidate = Path(folder) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe'
            if candidate.exists():
                return candidate
    return None


def print_page(browser: Path, page: Path, target: Path) -> bool:
    """Whether the PDF was made. A profile of its own keeps this apart from
    the Edge windows the user has open, which would otherwise take the job
    over and print nothing."""
    target.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        command = [str(browser), '--headless', '--disable-gpu', '--no-first-run',
                   '--no-pdf-header-footer', f'--user-data-dir={profile}',
                   f'--print-to-pdf={target}', page.resolve().as_uri()]
        try:
            done = subprocess.run(command, timeout=_TIMEOUT_S, capture_output=True,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired):
            return False
        # Edge may leave the work to another process and return at once, so it
        # is the file that tells when it is done. The profile must stay till then.
        until = time.monotonic() + (_WRITING_S if done.returncode == 0 else 0)
        while not _finished(target) and time.monotonic() < until:
            time.sleep(0.2)
    return _finished(target)


def pages(target: Path) -> int:
    """How many pages Edge made. It writes each page's entry uncompressed."""
    return len(re.findall(rb'/Type\s*/Page\b(?!s)', target.read_bytes()))


def _finished(target: Path) -> bool:
    try:
        return target.read_bytes()[-1024:].rstrip().endswith(b'%%EOF')
    except OSError:   # not there yet, or still being written
        return False
