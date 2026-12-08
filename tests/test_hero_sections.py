"""
Unit tests for the hero image choices.

HERO_SECTIONS groups the characters for the Hero Image picker; HERO_OPTIONS
flattens them (plus "None") for the picker rows and the tap-to-cycle order.
Every option needs art in all three densities (80x100, 120x150 and
160x200), and the stored values of the original heroes must never change.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_hero_sections.py
"""

import os
import sys
import unittest

for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
import displaywallet
from displaywallet import HERO_SECTIONS, HERO_OPTIONS, _hero_label, DisplayWallet


def _app_dir():
    # displaywallet.py lives in <app>/assets/, the art in <app>/res/.
    return displaywallet.__file__.rsplit("/", 2)[0]


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _png_size(path):
    # Width and height from the PNG's IHDR chunk.
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


class TestHeroSections(unittest.TestCase):
    def test_section_titles_in_order(self):
        self.assertEqual([title for title, _ in HERO_SECTIONS],
                         ["Lightning Piggy", "Family", "Friends", "Origin Story"])

    def test_options_are_the_sections_then_none(self):
        flat = [option for _, options in HERO_SECTIONS for option in options]
        self.assertEqual(HERO_OPTIONS, flat + [("None", "none")])

    def test_values_and_labels_unique(self):
        values = [value for _, value in HERO_OPTIONS]
        labels = [label for label, _ in HERO_OPTIONS]
        self.assertEqual(len(values), len(set(values)))
        self.assertEqual(len(labels), len(set(labels)))

    def test_original_heroes_keep_their_values(self):
        values = [value for _, value in HERO_OPTIONS]
        for value in ("lightningpiggy", "lightningpiggy_love", "lightningpiggy_ff2k",
                      "lightningpenguin", "logo", "none"):
            self.assertIn(value, values)
        self.assertEqual(HERO_OPTIONS[0], ("Lightning Piggy", "lightningpiggy"))

    def test_lightning_piggy_section(self):
        self.assertEqual(dict(HERO_SECTIONS)["Lightning Piggy"], [
            ("Lightning Piggy", "lightningpiggy"),
            ("Lightning Piggy Love", "lightningpiggy_love"),
            ("McPiggy", "mcpiggy"),
            ("McPiggy Drive Through", "mcpiggy_drive_through"),
            ("Lightning Piggy Logo", "logo"),
        ])

    def test_rat_and_monkey_not_in_family(self):
        values = [value for _, value in dict(HERO_SECTIONS)["Family"]]
        # MicroPython's unittest has no assertNotIn.
        self.assertFalse("craig" in values)
        self.assertFalse("schifty" in values)

    def test_origin_story_uses_the_story_names_in_story_order(self):
        self.assertEqual(dict(HERO_SECTIONS)["Origin Story"], [
            ("Hodlnaut", "hodlnaut"),
            ("Schifty", "schifty"),
            ("Craig", "craig"),
            ("White Rabbit", "white_rabbit"),
            ("Satoshi", "satoshi"),
            ("Hal", "hal"),
            ("Torogoz", "torogoz"),
        ])

    def test_friends_are_the_partnership_heroes(self):
        values = [value for _, value in dict(HERO_SECTIONS)["Friends"]]
        self.assertEqual(values, ["kiki", "rufus", "toby", "ubel_owl", "lightningpiggy_ff2k"])

    def test_dino_label(self):
        self.assertEqual(_hero_label("dino"), "Lightning Dino")

    def test_each_hero_in_one_section_only(self):
        values = [value for _, options in HERO_SECTIONS for _, value in options]
        self.assertEqual(len(values), len(set(values)))

    def test_every_hero_has_art_in_every_density(self):
        res = _app_dir() + "/res/"
        missing = []
        for _, value in HERO_OPTIONS:
            if value == "none":
                continue
            for density in ("mdpi", "hdpi", "xhdpi"):
                path = res + "drawable-" + density + "/hero_" + value + ".png"
                if not _exists(path):
                    missing.append(path)
        self.assertEqual(missing, [])

    def test_hero_art_fits_its_box(self):
        # Each file fits its density's 4:5 box and fills it in at least one
        # direction (the mdpi penguin is 78x100, for example).
        res = _app_dir() + "/res/"
        wrong = []
        for density, (bw, bh) in (("mdpi", (80, 100)), ("hdpi", (120, 150)), ("xhdpi", (160, 200))):
            for _, value in HERO_OPTIONS:
                if value == "none":
                    continue
                w, h = _png_size(res + "drawable-" + density + "/hero_" + value + ".png")
                if w > bw or h > bh or (w != bw and h != bh):
                    wrong.append("%s/%s %dx%d" % (density, value, w, h))
        self.assertEqual(wrong, [])

    def test_labels(self):
        self.assertEqual(_hero_label("lightningpiggy"), "Lightning Piggy")
        self.assertEqual(_hero_label("ubel_owl"), "Ubel Owl")
        self.assertEqual(_hero_label("honey_badger"), "Lightning Honey Badger")
        self.assertEqual(_hero_label("schifty"), "Schifty")
        self.assertEqual(_hero_label("none"), "None")
        self.assertEqual(_hero_label("bogus"), "bogus")

    def test_tap_cycle_follows_the_picker(self):
        self.assertEqual(DisplayWallet.HERO_CYCLE, [value for _, value in HERO_OPTIONS])


if __name__ == "__main__":
    unittest.main()
