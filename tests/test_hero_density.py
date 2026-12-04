"""
Unit tests for the hero-image density selection helpers.

_hero_density_factor picks the density class from the screen's smaller
dimension (classic 320x240 -> 1.0; hdpi-class like the 480x320 3.5" panel
-> 1.5). _resolve_hero_src prefers native-density art and falls back to the
mdpi file with a runtime upscale when hdpi art doesn't exist, stripping the
LVGL "M:" driver prefix before probing the filesystem.

_hero_size_factor adds the hero-only xhdpi class (smaller side >= 480, e.g.
the 800x480 4.3" panel -> 2.0), where _resolve_hero_src tries the xhdpi art,
then hdpi, then mdpi; _hero_pivot is the centre of whichever file it picked.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_hero_density.py
"""

import sys
import unittest

# MPOS apps can shadow these in sys.modules — purge so we get the app's own.
for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
import displaywallet
from displaywallet import _hero_density_factor, _resolve_hero_src, _hero_size_factor, _hero_pivot


ICON_PATH = "M:apps/com.lightningpiggy.displaywallet/"


class TestHeroDensityFactor(unittest.TestCase):
    def test_classic_landscape(self):
        self.assertEqual(_hero_density_factor(320, 240), 1.0)

    def test_classic_portrait(self):
        self.assertEqual(_hero_density_factor(240, 320), 1.0)

    def test_hdpi_landscape(self):
        self.assertEqual(_hero_density_factor(480, 320), 1.5)

    def test_hdpi_portrait(self):
        self.assertEqual(_hero_density_factor(320, 480), 1.5)

    def test_min_dimension_governs(self):
        # A wide-but-short screen stays classic: the SMALL dimension rules.
        self.assertEqual(_hero_density_factor(480, 240), 1.0)


class TestResolveHeroSrc(unittest.TestCase):
    def test_mdpi_native_never_probes_fs(self):
        calls = []
        src, zoom = _resolve_hero_src(ICON_PATH, "lightningpiggy", 1.0, calls.append)
        self.assertEqual(src, ICON_PATH + "res/drawable-mdpi/hero_lightningpiggy.png")
        self.assertEqual(zoom, 256)
        self.assertEqual(calls, [])

    def test_hdpi_native_when_art_exists(self):
        probed = []
        def exists(p):
            probed.append(p)
            return True
        src, zoom = _resolve_hero_src(ICON_PATH, "lightningpiggy", 1.5, exists)
        self.assertEqual(src, ICON_PATH + "res/drawable-hdpi/hero_lightningpiggy.png")
        self.assertEqual(zoom, 256)
        # the filesystem probe must NOT carry the LVGL "M:" driver prefix
        self.assertEqual(probed, ["apps/com.lightningpiggy.displaywallet/res/drawable-hdpi/hero_lightningpiggy.png"])

    def test_mdpi_fallback_upscales(self):
        src, zoom = _resolve_hero_src(ICON_PATH, "lightningpenguin", 1.5, lambda p: False)
        self.assertEqual(src, ICON_PATH + "res/drawable-mdpi/hero_lightningpenguin.png")
        self.assertEqual(zoom, 384)  # int(256 * 1.5)

    def test_xhdpi_native_when_art_exists(self):
        probed = []
        def exists(p):
            probed.append(p)
            return True
        src, zoom = _resolve_hero_src(ICON_PATH, "kiki", 2.0, exists)
        self.assertEqual(src, ICON_PATH + "res/drawable-xhdpi/hero_kiki.png")
        self.assertEqual(zoom, 256)
        self.assertEqual(probed, ["apps/com.lightningpiggy.displaywallet/res/drawable-xhdpi/hero_kiki.png"])

    def test_xhdpi_falls_back_to_hdpi_then_mdpi(self):
        hdpi_only = lambda p: "drawable-hdpi" in p
        src, zoom = _resolve_hero_src(ICON_PATH, "kiki", 2.0, hdpi_only)
        self.assertEqual(src, ICON_PATH + "res/drawable-hdpi/hero_kiki.png")
        self.assertEqual(zoom, 341)  # int(256 * 2 / 1.5)
        src, zoom = _resolve_hero_src(ICON_PATH, "kiki", 2.0, lambda p: False)
        self.assertEqual(src, ICON_PATH + "res/drawable-mdpi/hero_kiki.png")
        self.assertEqual(zoom, 512)

    def test_hdpi_never_probes_xhdpi(self):
        probed = []
        def exists(p):
            probed.append(p)
            return True
        _resolve_hero_src(ICON_PATH, "kiki", 1.5, exists)
        self.assertEqual(probed, ["apps/com.lightningpiggy.displaywallet/res/drawable-hdpi/hero_kiki.png"])


class TestHeroSizeFactor(unittest.TestCase):
    def test_xhdpi_screens(self):
        self.assertEqual(_hero_size_factor(800, 480), 2.0)  # 4.3" ESP32-P4 panel
        self.assertEqual(_hero_size_factor(480, 800), 2.0)
        self.assertEqual(_hero_size_factor(640, 480), 2.0)

    def test_smaller_screens_keep_their_class(self):
        self.assertEqual(_hero_size_factor(480, 320), 1.5)
        self.assertEqual(_hero_size_factor(320, 240), 1.0)
        self.assertEqual(_hero_size_factor(800, 479), 1.5)

    def test_fonts_stay_hdpi_on_xhdpi_screens(self):
        # Only the hero gets the 2x step.
        self.assertEqual(_hero_density_factor(800, 480), 1.5)


class TestHeroPivot(unittest.TestCase):
    def test_native_art_pivots_on_its_centre(self):
        self.assertEqual(_hero_pivot(1.0, 256), (40, 50))
        self.assertEqual(_hero_pivot(1.5, 256), (60, 75))
        self.assertEqual(_hero_pivot(2.0, 256), (80, 100))

    def test_upscaled_fallbacks_pivot_on_the_source_centre(self):
        self.assertEqual(_hero_pivot(1.5, 384), (40, 50))   # mdpi on hdpi
        self.assertEqual(_hero_pivot(2.0, 512), (40, 50))   # mdpi on xhdpi
        self.assertEqual(_hero_pivot(2.0, 341), (60, 75))   # hdpi on xhdpi


if __name__ == "__main__":
    unittest.main()
