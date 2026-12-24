"""The ready-to-install zip holds what Fusion needs and nothing private or
only for developers."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def load():
    spec = importlib.util.spec_from_file_location(
        'make_release', REPO / 'tools' / 'make_release.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = load()

TRACKED = [
    'ToolGuru.py', 'ToolGuru.manifest', 'config.json', 'LICENSE', 'README.md',
    'AGENTS.md', 'ARCHITECTURE.md', '.github/workflows/tests.yml', '.mcp.json',
    'code/toolguru_entry_point.py',
    'code/toolguru_commands/commandPalette/entry.py',
    'code/toolguru_commands/commandPalette/resources/32x32.png',
    'code/toolguru_lib/store.py',
    'code/toolguru_tests/test_store.py', 'code/toolguru_tests/mock_adsk.py',
    'code/toolguru_fusion_tests/test_extract.py',
    'docs/HANDOFF.md', 'docs/screenshot-tally.jpg', 'docs/icon/toolguru.svg',
    'webapp/src/App.tsx', 'webapp/package.json',
    'mastercam-harvester/src/Harvester.cs', 'tools/make_release.py',
]
BUILT = ['webapp/dist/index.html', 'webapp/dist/assets/index-abc.js']


def names(tracked=TRACKED, built=BUILT) -> set[str]:
    return {name for _, name in release.plan(tracked, built)}


class TestPlan:
    def test_everything_sits_in_a_folder_named_for_the_add_in(self):
        # Fusion will not load the add-in from a folder of another name.
        assert all(name.startswith('ToolGuru/') for name in names())

    def test_it_holds_exactly_what_the_add_in_needs(self):
        assert names() == {
            'ToolGuru/ToolGuru.py', 'ToolGuru/ToolGuru.manifest', 'ToolGuru/config.json',
            'ToolGuru/LICENSE', 'ToolGuru/README.md',
            'ToolGuru/code/toolguru_entry_point.py',
            'ToolGuru/code/toolguru_commands/commandPalette/entry.py',
            'ToolGuru/code/toolguru_commands/commandPalette/resources/32x32.png',
            'ToolGuru/code/toolguru_lib/store.py',
            'ToolGuru/docs/screenshot-tally.jpg',
            'ToolGuru/webapp/dist/index.html', 'ToolGuru/webapp/dist/assets/index-abc.js',
        }

    def test_the_source_path_is_kept_beside_the_name_in_the_zip(self):
        assert ('code/toolguru_lib/store.py', 'ToolGuru/code/toolguru_lib/store.py') in \
            release.plan(TRACKED, BUILT)

    def test_compiled_python_never_goes_in(self):
        tracked = TRACKED + ['code/toolguru_lib/__pycache__/store.cpython-314.pyc',
                             'code/toolguru_lib/old.pyc']
        assert names(tracked) == names()

    def test_only_the_built_palette_is_taken_from_the_build_list(self):
        assert names(built=BUILT + ['webapp/node_modules/x.js', 'notes.txt']) == names()

    def test_a_complete_plan_lacks_nothing(self):
        assert release.missing(release.plan(TRACKED, BUILT)) == []

    def test_without_the_built_palette_it_would_not_load(self):
        assert release.missing(release.plan(TRACKED, [])) == ['ToolGuru/webapp/dist/index.html']

    def test_without_the_launcher_it_would_not_load(self):
        tracked = [path for path in TRACKED if path != 'ToolGuru.py']
        assert release.missing(release.plan(tracked, BUILT)) == ['ToolGuru/ToolGuru.py']


class TestStale:
    def test_a_palette_that_was_never_built_is_stale(self, tmp_path):
        source = tmp_path / 'App.tsx'
        source.write_text('x')
        assert release.stale([source], tmp_path / 'dist' / 'index.html') == [source]

    def test_a_source_changed_after_the_build_is_reported(self, tmp_path):
        old, new, built = tmp_path / 'old.ts', tmp_path / 'new.ts', tmp_path / 'index.html'
        for path in (old, built, new):
            path.write_text('x')
        os.utime(old, (1_000, 1_000))
        os.utime(built, (2_000, 2_000))
        os.utime(new, (3_000, 3_000))
        assert release.stale([old, new], built) == [new]


class TestThisRepository:
    def tracked(self) -> list[str]:
        return subprocess.run(['git', '-C', str(REPO), 'ls-files'], capture_output=True,
                              text=True, check=True).stdout.splitlines()

    def test_the_real_file_list_gives_a_loadable_add_in(self):
        entries = release.plan(self.tracked(), BUILT)
        assert release.missing(entries) == []
        got = {name for _, name in entries}
        # The parts a rename would silently drop.
        assert 'ToolGuru/code/toolguru_lib/holding.py' in got
        assert 'ToolGuru/code/toolguru_commands/ids.py' in got
        assert 'ToolGuru/code/toolguru_commands/commandPalette/resources/32x32.png' in got

    def test_nothing_for_developers_or_from_the_harvester_goes_in(self):
        got = {name for _, name in release.plan(self.tracked(), BUILT)}
        unwanted = [name for name in got if any(part in name for part in (
            'toolguru_tests', 'toolguru_fusion_tests', 'mastercam-harvester', 'webapp/src',
            '.github', '.claude', '.agents', 'AGENTS', 'HANDOFF', 'PROGRESS', 'tools/'))]
        assert unwanted == []

    def test_the_version_is_the_manifests(self):
        assert release.version(REPO) == '0.1.0'

    def test_a_zip_is_built_from_a_folder_like_this_one(self, tmp_path):
        root = tmp_path / 'ToolGuru'
        for path, text in {
            'ToolGuru.py': 'launcher', 'ToolGuru.manifest': '{"version": "9.9.9"}',
            'code/toolguru_entry_point.py': 'entry',
            'code/toolguru_commands/commandPalette/entry.py': 'palette',
            'code/toolguru_tests/test_x.py': 'test', 'webapp/src/App.tsx': 'source',
            'webapp/dist/index.html': 'built', 'notes.txt': 'not tracked',
        }.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding='utf-8')
        os.utime(root / 'webapp/src/App.tsx', (1_000, 1_000))
        git = ['git', '-C', str(root), '-c', 'user.name=t', '-c', 'user.email=t@example.com']
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(git + ['add', '--', 'ToolGuru.py', 'ToolGuru.manifest', 'code', 'webapp/src'], check=True)

        made = release.build(root, tmp_path / 'out')

        assert made.name == 'ToolGuru-9.9.9.zip'
        with zipfile.ZipFile(made) as archive:
            assert sorted(archive.namelist()) == [
                'ToolGuru/ToolGuru.manifest', 'ToolGuru/ToolGuru.py',
                'ToolGuru/code/toolguru_commands/commandPalette/entry.py',
                'ToolGuru/code/toolguru_entry_point.py', 'ToolGuru/webapp/dist/index.html']
            assert archive.read('ToolGuru/ToolGuru.py') == b'launcher'

    def test_a_stale_palette_stops_the_build(self, tmp_path):
        root = tmp_path / 'ToolGuru'
        for path in ('ToolGuru.py', 'ToolGuru.manifest', 'webapp/src/App.tsx'):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text('{"version": "1"}', encoding='utf-8')
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
        with pytest.raises(SystemExit, match='not built'):
            release.build(root, tmp_path / 'out')
