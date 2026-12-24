"""The palette is made once and then reused.

Opening it used to delete the palette and make a new one, and each new one
cost Fusion a browser process and a batch of threads it never gave back.
These tests show ToolGuru's own palette and put it back the way it was.
"""

import importlib
import unittest

import adsk.core

from toolguru_commands.ids import PALETTE_ID


class TestPaletteIsReused(unittest.TestCase):

    def setUp(self):
        # `import ... as` fails here: the package rebinds the name to the module.
        self.entry = importlib.import_module('toolguru_commands.commandPalette.entry')
        self.ui = adsk.core.Application.get().userInterface
        before = self.ui.palettes.itemById(PALETTE_ID)
        self.was_visible = before.isVisible if before else False

    def tearDown(self):
        palette = self.ui.palettes.itemById(PALETTE_ID)
        if palette:
            palette.isVisible = self.was_visible

    def test_showing_it_again_keeps_the_same_palette(self):
        first = self.entry.show_palette(self.ui)
        listeners = len(self.entry._local_handlers)

        second = self.entry.show_palette(self.ui)

        # A palette that had been deleted and remade would leave `first` dead.
        self.assertTrue(first.isValid)
        self.assertEqual(second.id, PALETTE_ID)
        self.assertEqual(listeners, 1)
        self.assertEqual(len(self.entry._local_handlers), 1)

    def test_a_closed_palette_comes_back_when_shown(self):
        palette = self.entry.show_palette(self.ui)
        palette.isVisible = False   # what the palette's close button does

        again = self.entry.show_palette(self.ui)

        self.assertTrue(palette.isValid)
        self.assertTrue(again.isVisible)
        self.assertEqual(len(self.entry._local_handlers), 1)
