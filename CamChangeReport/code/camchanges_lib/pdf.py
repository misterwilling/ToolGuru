"""Print a web page to PDF with the Microsoft Edge that Windows ships with."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

_TIMEOUT_S = 90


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
            subprocess.run(command, timeout=_TIMEOUT_S, capture_output=True,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired):
            return False
    return target.exists() and target.stat().st_size > 0
