"""SQLite storage for scan results.

One file in the user's home directory, never in the add-in folder. It is
emptied only by a reset, which writes a backup copy first.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from dataclasses import astuple, fields
from pathlib import Path

from toolguru_lib import assembly
from toolguru_lib.records import DocumentRecord, FileRef, ObservationRecord

DATA_FILE = 'toolguru.sqlite'

_DOCUMENT_COLUMNS = [f.name for f in fields(DocumentRecord)]
_OBSERVATION_COLUMNS = [f.name for f in fields(ObservationRecord)]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    file_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    name TEXT NOT NULL,
    project TEXT NOT NULL,
    date_created INTEGER NOT NULL,
    date_modified INTEGER NOT NULL,
    scanned_at INTEGER,
    scan_level INTEGER NOT NULL DEFAULT 1,
    uncredited_time_s REAL
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES documents(file_id) ON DELETE CASCADE,
    setup_name TEXT NOT NULL,
    machine TEXT NOT NULL,
    operation_name TEXT NOT NULL,
    strategy TEXT NOT NULL,
    cutter_key TEXT NOT NULL,
    tool_type TEXT NOT NULL,
    family TEXT NOT NULL,
    description TEXT NOT NULL,
    unit TEXT NOT NULL,
    tool_number INTEGER,
    holder TEXT NOT NULL,
    holder_product_id TEXT NOT NULL DEFAULT '',
    holder_shape TEXT NOT NULL DEFAULT '',
    stickout_mm REAL,
    spindle_speed TEXT NOT NULL,
    feed TEXT NOT NULL,
    spindle_rpm REAL,
    feed_mm_min REAL,
    preset TEXT NOT NULL,
    cutting_time_s REAL,
    cutter_fields TEXT NOT NULL,
    tool_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS observations_by_cutter ON observations(cutter_key);
CREATE TABLE IF NOT EXISTS merged_cutters (
    cutter_key TEXT PRIMARY KEY,
    merge_group TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS not_similar (
    signature TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS library_picks (
    cutter_key TEXT PRIMARY KEY,
    assembly_key TEXT
);
CREATE TABLE IF NOT EXISTS scan_job (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    folder TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_items (
    position INTEGER PRIMARY KEY,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    message TEXT NOT NULL DEFAULT ''
);
"""

# A folder scan's items. 'opening' is set just before Fusion opens the file, so
# a file that takes Fusion down is still marked when the add-in comes back.
PENDING, OPENING, SCANNED, SKIPPED, FAILED = (
    'pending', 'opening', 'scanned', 'skipped', 'failed')
# Not opened at all: the data already holds this version of the program.
UNCHANGED = 'unchanged'
INTERRUPTED = ('The scan stopped while this program was open. '
               'Scan it on its own to check it.')

# Columns added after data files already existed. An older file gains them on
# open. The holder columns are filled from each row's stored tool JSON. The
# speed and feed numbers cannot be: they stay empty until the program is
# scanned again.
_HOLDER_COLUMNS = {
    'holder_product_id': "TEXT NOT NULL DEFAULT ''",
    'holder_shape': "TEXT NOT NULL DEFAULT ''",
    'stickout_mm': 'REAL',
}
_ADDED_COLUMNS = {
    **_HOLDER_COLUMNS,
    'spindle_rpm': 'REAL',
    'feed_mm_min': 'REAL',
}


# Added to the documents table later. A program scanned before then has no
# scan time, and counts as scanned at the first level.
_ADDED_DOCUMENT_COLUMNS = {
    'scanned_at': 'INTEGER',
    'scan_level': 'INTEGER NOT NULL DEFAULT 1',
    'uncredited_time_s': 'REAL',
}


def _upgrade(conn: sqlite3.Connection) -> None:
    documented = {row['name'] for row in
                  conn.execute('PRAGMA table_info(documents)')}
    for name, kind in _ADDED_DOCUMENT_COLUMNS.items():
        if name not in documented:
            conn.execute(f'ALTER TABLE documents ADD COLUMN {name} {kind}')
    present = {row['name'] for row in
               conn.execute('PRAGMA table_info(observations)')}
    missing = [name for name in _ADDED_COLUMNS if name not in present]
    if not missing:
        return
    for name in missing:
        conn.execute(
            f'ALTER TABLE observations ADD COLUMN {name} {_ADDED_COLUMNS[name]}')
    if not any(name in _HOLDER_COLUMNS for name in missing):
        return
    for row in conn.execute('SELECT id, tool_json FROM observations').fetchall():
        held = assembly.describe(json.loads(row['tool_json']))
        conn.execute(
            'UPDATE observations SET holder_product_id = ?, holder_shape = ?, '
            'stickout_mm = ? WHERE id = ?',
            (held.holder_product_id, held.holder_shape, held.stickout_mm,
             row['id']))


def data_dir() -> Path:
    return Path.home() / '.toolguru'


def data_path(base_dir: Path | None = None) -> Path:
    return (base_dir or data_dir()) / DATA_FILE


class Store:
    """The data file. Opens a connection per call so no file handle is held
    between palette events."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.executescript(_SCHEMA)
            _upgrade(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        return conn

    def replace_document(self, document: DocumentRecord,
                         observations: list[ObservationRecord]) -> None:
        """Store a scan of one document, replacing any earlier scan of it so
        rescanning never doubles the counts."""
        doc_sql = 'INSERT INTO documents ({}) VALUES ({})'.format(
            ', '.join(_DOCUMENT_COLUMNS), ', '.join('?' * len(_DOCUMENT_COLUMNS)))
        obs_sql = 'INSERT INTO observations ({}) VALUES ({})'.format(
            ', '.join(_OBSERVATION_COLUMNS),
            ', '.join('?' * len(_OBSERVATION_COLUMNS)))
        with closing(self._connect()) as conn, conn:
            conn.execute('DELETE FROM documents WHERE file_id = ?',
                         (document.file_id,))
            conn.execute(doc_sql, astuple(document))
            conn.executemany(obs_sql, [astuple(o) for o in observations])

    def replace_documents(
            self, programs: list[tuple[DocumentRecord, list[ObservationRecord]]]) -> None:
        """Store many programs at once, each replacing any earlier scan of
        it: all of them, or none if anything goes wrong. A program with no
        observations is only removed."""
        doc_sql = 'INSERT INTO documents ({}) VALUES ({})'.format(
            ', '.join(_DOCUMENT_COLUMNS), ', '.join('?' * len(_DOCUMENT_COLUMNS)))
        obs_sql = 'INSERT INTO observations ({}) VALUES ({})'.format(
            ', '.join(_OBSERVATION_COLUMNS),
            ', '.join('?' * len(_OBSERVATION_COLUMNS)))
        with closing(self._connect()) as conn, conn:
            for document, observations in programs:
                conn.execute('DELETE FROM documents WHERE file_id = ?',
                             (document.file_id,))
                if observations:
                    conn.execute(doc_sql, astuple(document))
                    conn.executemany(obs_sql, [astuple(o) for o in observations])

    def remove_document(self, file_id: str) -> None:
        """Forget one document and its observations."""
        with closing(self._connect()) as conn, conn:
            conn.execute('DELETE FROM documents WHERE file_id = ?', (file_id,))

    def uncredited_time_s(self) -> float:
        """Cutting time, over every program, that could not be given to any
        tool (see DocumentRecord.uncredited_time_s)."""
        with closing(self._connect()) as conn:
            total = conn.execute(
                'SELECT SUM(uncredited_time_s) FROM documents').fetchone()[0]
        return round(total or 0.0, 3)

    def counts(self) -> dict[str, int]:
        with closing(self._connect()) as conn:
            documents = conn.execute('SELECT COUNT(*) FROM documents').fetchone()[0]
            observations, cutters = conn.execute(
                'SELECT COUNT(*), COUNT(DISTINCT cutter_key) FROM observations'
            ).fetchone()
        return {'documents': documents, 'observations': observations,
                'cutters': cutters}

    def observation_rows(self, tools: bool = True) -> list[dict]:
        """Every observation joined with its document's name and dates.

        A row's `tool_json` is the whole tool as it was scanned, and is by
        far the largest thing in the file. With `tools` off it is left out:
        the tally, the similar-cutters screen and the ticks do not read it,
        and loading it for every row was most of the cost of a refresh. Use
        `with_tools` to add it back for the few rows that need it."""
        columns = 'o.*' if tools else ', '.join(
            ['o.id', *(f'o.{name}' for name in _OBSERVATION_COLUMNS
                       if name != 'tool_json')])
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f'SELECT {columns}, d.name AS document_name, d.date_created, '
                'd.date_modified '
                'FROM observations o JOIN documents d USING (file_id) '
                'ORDER BY o.id').fetchall()
        return [dict(row) for row in rows]

    def with_tools(self, rows: list[dict]) -> list[dict]:
        """Copies of these observation rows with each one's `tool_json`
        added (see `observation_rows`). The rows keep their order and
        anything else they carry."""
        ids = [row['id'] for row in rows]
        found: dict[int, str] = {}
        with closing(self._connect()) as conn:
            # SQLite limits how many values one query may name.
            for start in range(0, len(ids), 500):
                part = ids[start:start + 500]
                found.update(conn.execute(
                    'SELECT id, tool_json FROM observations WHERE id IN ({})'.format(
                        ', '.join('?' * len(part))), part))
        return [dict(row, tool_json=found[row['id']]) for row in rows]

    def clear(self) -> None:
        """Remove everything; the file is as it was on first run."""
        with closing(self._connect()) as conn, conn:
            conn.execute('DELETE FROM observations')
            conn.execute('DELETE FROM documents')
            conn.execute('DELETE FROM merged_cutters')
            conn.execute('DELETE FROM not_similar')
            conn.execute('DELETE FROM library_picks')
            conn.execute('DELETE FROM scan_items')
            conn.execute('DELETE FROM scan_job')

    def backup_and_clear(self, stamp: str) -> Path:
        """Copy the file to `<name>-backup-<stamp>.sqlite`, then clear.
        The copy is written and verified before anything is removed."""
        backup = self.path.with_name(f'{self.path.stem}-backup-{stamp}.sqlite')
        if backup.exists():
            raise FileExistsError(f'Backup already exists: {backup.name}')
        shutil.copy2(self.path, backup)
        if backup.stat().st_size != self.path.stat().st_size:
            raise OSError(f'Backup is incomplete: {backup.name}')
        self.clear()
        return backup

    # --- Cutters treated as the same -----------------------------------------
    # The user's decisions only. The observations keep the cutter each was
    # scanned as; similar.apply_merges combines them on the way to the tally.

    def merged_cutters(self) -> dict[str, str]:
        """Each merged cutter's key with the group it was put in."""
        with closing(self._connect()) as conn:
            return {row['cutter_key']: row['merge_group'] for row in conn.execute(
                'SELECT cutter_key, merge_group FROM merged_cutters')}

    def merge_cutters(self, cutter_keys: list[str]) -> None:
        """Treat these cutters as one tool. Any group one of them is already
        in joins too, so groups never overlap."""
        keys = sorted(set(cutter_keys))
        if len(keys) < 2:
            return
        marks = ', '.join('?' * len(keys))
        with closing(self._connect()) as conn, conn:
            joined = [row['merge_group'] for row in conn.execute(
                f'SELECT DISTINCT merge_group FROM merged_cutters '
                f'WHERE cutter_key IN ({marks})', keys)]
            group = min(joined) if joined else keys[0]
            for other in joined:
                conn.execute('UPDATE merged_cutters SET merge_group = ? '
                             'WHERE merge_group = ?', (group, other))
            conn.executemany(
                'INSERT INTO merged_cutters (cutter_key, merge_group) VALUES (?, ?) '
                'ON CONFLICT(cutter_key) DO UPDATE SET merge_group = excluded.merge_group',
                [(key, group) for key in keys])

    def split_cutters(self, cutter_key: str) -> int:
        """Undo the merge this cutter is part of. Returns how many cutters
        were in it; 0 when it was not merged."""
        with closing(self._connect()) as conn, conn:
            return conn.execute(
                'DELETE FROM merged_cutters WHERE merge_group = '
                '(SELECT merge_group FROM merged_cutters WHERE cutter_key = ?)',
                (cutter_key,)).rowcount

    def not_similar(self) -> set[str]:
        """The suggestions answered "not the same" (see similar.signature)."""
        with closing(self._connect()) as conn:
            return {row['signature'] for row in
                    conn.execute('SELECT signature FROM not_similar')}

    def mark_not_similar(self, signature: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute('INSERT OR IGNORE INTO not_similar (signature) VALUES (?)',
                         (signature,))

    # --- Cutters picked for the holding library -------------------------------

    def library_picks(self) -> dict[str, str | None]:
        """Each picked cutter's key with the assembly chosen for it; None
        means the usual one (see holding.entries)."""
        with closing(self._connect()) as conn:
            return {row['cutter_key']: row['assembly_key'] for row in conn.execute(
                'SELECT cutter_key, assembly_key FROM library_picks')}

    def pick_for_library(self, cutter_keys: list[str],
                         assembly_key: str | None) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executemany(
                'INSERT INTO library_picks (cutter_key, assembly_key) VALUES (?, ?) '
                'ON CONFLICT(cutter_key) DO UPDATE SET assembly_key = excluded.assembly_key',
                [(key, assembly_key) for key in cutter_keys])

    def unpick_for_library(self, cutter_keys: list[str]) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executemany('DELETE FROM library_picks WHERE cutter_key = ?',
                             [(key,) for key in cutter_keys])

    def merge_from(self, other: Path) -> dict[str, int]:
        """Add another data file's programs to this one.

        A program that is in both keeps this file's scan, unless the other
        file scanned it more recently: then the other's scan takes its
        place. Scans from before the time was recorded count as the oldest,
        and between two of those the later version of the program wins.
        Returns how many programs were added, how many were updated, and how
        many were kept as they were.
        """
        documents = ', '.join(_DOCUMENT_COLUMNS)
        observations = ', '.join(_OBSERVATION_COLUMNS)
        with closing(self._connect()) as conn:
            conn.execute('ATTACH DATABASE ? AS other', (str(other),))
            with conn:
                shared = conn.execute(
                    'SELECT COUNT(*) FROM other.documents o '
                    'JOIN documents d ON d.file_id = o.file_id').fetchone()[0]
                conn.execute(
                    'CREATE TEMP TABLE incoming AS SELECT o.file_id FROM other.documents o '
                    'LEFT JOIN documents d ON d.file_id = o.file_id '
                    'WHERE d.file_id IS NULL '
                    'OR COALESCE(o.scanned_at, 0) > COALESCE(d.scanned_at, 0) '
                    'OR (COALESCE(o.scanned_at, 0) = COALESCE(d.scanned_at, 0) '
                    'AND o.version > d.version)')
                incoming = conn.execute('SELECT COUNT(*) FROM incoming').fetchone()[0]
                updated = conn.execute(
                    'DELETE FROM documents WHERE file_id IN '
                    '(SELECT file_id FROM incoming)').rowcount
                conn.execute(
                    f'INSERT INTO documents ({documents}) SELECT {documents} '
                    'FROM other.documents WHERE file_id IN (SELECT file_id FROM incoming)')
                conn.execute(
                    f'INSERT INTO observations ({observations}) SELECT {observations} '
                    'FROM other.observations WHERE file_id IN (SELECT file_id FROM incoming)')
                conn.execute('DROP TABLE incoming')
            conn.execute('DETACH DATABASE other')
        return {'added': incoming - updated, 'updated': updated,
                'kept': shared - updated}

    # --- Folder scan queue --------------------------------------------------
    # One folder scan at a time. It is kept in the file so a scan
    # can carry on after the palette, the add-in or Fusion was closed.

    def scan_marks(self) -> dict[str, tuple[int, int]]:
        """For each scanned program, the version that was read and what that
        scan recorded (see records.SCAN_LEVEL)."""
        with closing(self._connect()) as conn:
            return {row['file_id']: (row['version'], row['scan_level'])
                    for row in conn.execute(
                        'SELECT file_id, version, scan_level FROM documents')}

    def start_job(self, folder: str, files: list[FileRef],
                  unchanged: frozenset[str] | set[str] = frozenset()) -> None:
        """Queue a folder's files, replacing any earlier queue. Files named
        in `unchanged` are listed as such and never opened."""
        with closing(self._connect()) as conn, conn:
            conn.execute('DELETE FROM scan_items')
            conn.execute('DELETE FROM scan_job')
            conn.execute('INSERT INTO scan_job (id, folder) VALUES (1, ?)',
                         (folder,))
            conn.executemany(
                'INSERT INTO scan_items (position, file_id, name, status) '
                'VALUES (?, ?, ?, ?)',
                [(i, f.file_id, f.name,
                  UNCHANGED if f.file_id in unchanged else PENDING)
                 for i, f in enumerate(files)])

    def job(self) -> dict | None:
        """Progress of the folder scan, or None when there is none. A file left
        'opening' counts as pending until `fail_interrupted` settles it."""
        with closing(self._connect()) as conn:
            job = conn.execute('SELECT folder FROM scan_job').fetchone()
            if job is None:
                return None
            by_status = dict(conn.execute(
                'SELECT status, COUNT(*) FROM scan_items GROUP BY status'))
            problems = conn.execute(
                'SELECT name, status, message FROM scan_items '
                'WHERE status IN (?, ?) ORDER BY position',
                (SKIPPED, FAILED)).fetchall()
        return {
            'folder': job['folder'],
            'total': sum(by_status.values()),
            'pending': by_status.get(PENDING, 0) + by_status.get(OPENING, 0),
            'scanned': by_status.get(SCANNED, 0),
            'unchanged': by_status.get(UNCHANGED, 0),
            'skipped': by_status.get(SKIPPED, 0),
            'failed': by_status.get(FAILED, 0),
            'problems': [dict(row) for row in problems],
        }

    def next_pending(self) -> tuple[int, FileRef] | None:
        """The first file still waiting, with its place in the queue."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                'SELECT position, file_id, name FROM scan_items '
                'WHERE status = ? ORDER BY position LIMIT 1',
                (PENDING,)).fetchone()
        if row is None:
            return None
        return row['position'], FileRef(row['file_id'], row['name'])

    def mark_item(self, position: int, status: str, message: str = '') -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                'UPDATE scan_items SET status = ?, message = ? WHERE position = ?',
                (status, message, position))

    def fail_interrupted(self) -> int:
        """Mark files left 'opening' by a scan that never came back as failed,
        so resuming does not open the same file again. Returns how many."""
        with closing(self._connect()) as conn, conn:
            return conn.execute(
                'UPDATE scan_items SET status = ?, message = ? WHERE status = ?',
                (FAILED, INTERRUPTED, OPENING)).rowcount

    def end_job(self) -> None:
        """Forget the folder scan. Scanned data stays."""
        with closing(self._connect()) as conn, conn:
            conn.execute('DELETE FROM scan_items')
            conn.execute('DELETE FROM scan_job')
