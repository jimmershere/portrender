"""Chroma matte for no-alpha models (portrender/matte.py). Offline; the keying test
runs only where ImageMagick is installed."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from portrender import matte

STICKER = "Die-cut vinyl sticker design isolated on a transparent background.\nSubject: a hen."


class MatteCase(unittest.TestCase):
    def test_which_models_need_it(self):
        self.assertTrue(matte.needed("black-forest-labs/flux-3-1-image", "transparent", "x"))
        self.assertTrue(matte.needed("black-forest-labs/flux-3-1-image", "auto", STICKER))   # free-form says it
        self.assertFalse(matte.needed("black-forest-labs/flux-3-1-image", "auto", "a poster"))
        for m in ("gpt-image-2", "openai/gpt-image-2.5-flare", "bytedance-seed/seedream-5-5"):
            self.assertFalse(matte.needed(m, "transparent", STICKER), m)

    def test_prompt_loses_every_transparent_phrase(self):
        out = matte.matte_prompt(STICKER + "\nKeep it on transparent. A transparent background, please.\n"
                                 "Background: fully transparent, with no fill, no scenery.")
        self.assertNotIn("transparen", out.lower())
        self.assertIn("Background: flat chroma-green (#00B140), with no fill", out)
        # free-form phrasings are detected; transparency of an OBJECT is not a background
        self.assertTrue(matte.wants_alpha("auto", "Background: fully transparent, no floor."))
        self.assertTrue(matte.wants_alpha("auto", "set against a transparent backdrop"))
        self.assertFalse(matte.wants_alpha("auto", "a transparent glass jar of honey on a wooden table"))
        self.assertIn(matte.MATTE, out)
        self.assertIn("No checkerboard", out)

    @unittest.skipUnless(shutil.which("convert"), "ImageMagick not installed")
    def test_key_clears_the_matte_and_keeps_the_art(self):
        d = Path(tempfile.mkdtemp())
        p = d / "01.png"
        # green canvas, white sticker disc, red centre, and a green hole enclosed by the disc
        subprocess.run(["convert", "-size", "200x200", f"xc:{matte.MATTE}", "-fill", "white",
                        "-draw", "circle 100,100 100,20", "-fill", "#c03030", "-draw", "circle 100,100 100,60",
                        "-fill", matte.MATTE, "-draw", "rectangle 95,95 105,105", str(p)], check=True)
        self.assertTrue(matte.key(p))

        def alpha(x, y):
            out = subprocess.run(["convert", str(p), "-format", f"%[fx:p{{{x},{y}}}.a]", "info:"],
                                 capture_output=True, text=True, check=True).stdout
            return float(out)
        self.assertEqual(alpha(2, 2), 0.0)          # edge matte gone
        self.assertEqual(alpha(100, 100), 0.0)      # enclosed matte gone
        self.assertEqual(alpha(100, 30), 1.0)       # white border kept
        self.assertEqual(alpha(100, 70), 1.0)       # art kept

    def test_key_without_imagemagick_leaves_the_file(self):
        d = Path(tempfile.mkdtemp())
        p = d / "01.png"
        p.write_bytes(b"not a png")
        self.assertFalse(matte.key(p))
        self.assertEqual(p.read_bytes(), b"not a png")
