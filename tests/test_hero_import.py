"""
Unit tests for using a picture of the user's own as the hero
(piggy_hero_import, plus the helpers displaywallet adds for it).

Covers reading PNG and JPEG headers (progressive and unusual JPEGs are
refused with a message), the size and memory limits, the .bin header the
imported hero is saved with, and the tap-to-cycle order with an imported
image. The decode itself is in test_hero_import_graphical.py.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_hero_import.py
"""

import os
import sys
import unittest

for _m in ("displaywallet", "piggy_hero_import"):
    sys.modules.pop(_m, None)
import piggy_hero_import as hi
from piggy_hero_import import HeroImportError
from displaywallet import (
    CUSTOM_HERO_VALUE,
    DisplayWallet,
    HERO_OPTIONS,
    _custom_hero_path,
    _custom_hero_zoom,
    _hero_cycle,
    _hero_label,
    _shown_hero,
)

TMP = "tmp_hero_import_unit"


def _fixtures():
    # piggy_hero_import.py lives in <repo>/com.lightningpiggy.displaywallet/assets/.
    return hi.__file__.rsplit("/", 3)[0] + "/tests/fixtures/hero_import/"


def _png_head(w, h, depth=8, colour=6):
    ihdr = w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes([depth, colour, 0, 0, 0])
    return hi.PNG_SIGNATURE + (13).to_bytes(4, "big") + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def _segment(marker, payload):
    return bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


def _jpeg(sof=0xC0, w=640, h=480, components=3, exif=None):
    out = b"\xff\xd8"
    out += _segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
    if exif is not None:
        out += _segment(0xE1, exif)
    out += _segment(0xDB, bytes(65))
    frame = bytes([8]) + h.to_bytes(2, "big") + w.to_bytes(2, "big") + bytes([components])
    out += _segment(sof, frame + bytes(3 * components))
    return out + b"\xff\xd9"


def _rmtree(path):
    try:
        names = os.listdir(path)
    except OSError:
        return
    for name in names:
        full = path + "/" + name
        if os.stat(full)[0] & 0x4000:
            _rmtree(full)
        else:
            os.remove(full)
    os.rmdir(path)


class TestReadImageInfo(unittest.TestCase):

    def setUp(self):
        _rmtree(TMP)
        os.mkdir(TMP)

    def tearDown(self):
        _rmtree(TMP)

    def _write(self, name, data):
        path = TMP + "/" + name
        with open(path, "wb") as f:
            f.write(data)
        return path

    def _error(self, path):
        try:
            hi.read_image_info(path)
        except HeroImportError as e:
            return str(e)
        return None

    def test_png(self):
        self.assertEqual(hi.read_image_info(self._write("a.png", _png_head(321, 654))),
                         ("png", 321, 654, 4))

    def test_16_bit_png(self):
        # lodepng holds a 16-bit PNG at its own depth before converting it:
        # 8 bytes a pixel for RGBA, 6 for RGB; grey stays within 4.
        for colour, raw_bpp in ((6, 8), (2, 6), (0, 4), (4, 4)):
            path = self._write("a.png", _png_head(300, 200, depth=16, colour=colour))
            self.assertEqual(hi.read_image_info(path), ("png", 300, 200, raw_bpp), colour)
        for colour in (0, 2, 3, 4, 6):
            path = self._write("b.png", _png_head(300, 200, depth=8, colour=colour))
            self.assertEqual(hi.read_image_info(path)[3], 4, colour)

    def test_baseline_jpeg(self):
        self.assertEqual(hi.read_image_info(self._write("a.jpg", _jpeg(w=640, h=480))),
                         ("jpeg", 640, 480, 3))

    def test_greyscale_jpeg(self):
        self.assertEqual(hi.read_image_info(self._write("a.jpg", _jpeg(components=1))),
                         ("jpeg", 640, 480, 3))

    def test_exif_thumbnail_is_skipped(self):
        # The EXIF block carries a whole thumbnail JPEG with its own frame
        # header; the size must come from the main image's.
        thumb = b"\xff\xd8" + _segment(0xC2, bytes([8, 0, 16, 0, 16, 3]) + bytes(9))
        path = self._write("a.jpg", _jpeg(w=1024, h=768, exif=b"Exif\x00\x00" + thumb + bytes(40)))
        self.assertEqual(hi.read_image_info(path), ("jpeg", 1024, 768, 3))

    def test_progressive_jpeg_is_refused(self):
        self.assertEqual(self._error(self._write("a.jpg", _jpeg(sof=0xC2))), hi.MSG_PROGRESSIVE)

    def test_other_jpeg_kinds_are_refused(self):
        # Extended sequential, lossless and arithmetic-coded frames, and CMYK.
        for sof in (0xC1, 0xC3, 0xC9):
            self.assertEqual(self._error(self._write("a.jpg", _jpeg(sof=sof))), hi.MSG_UNREADABLE)
        self.assertEqual(self._error(self._write("b.jpg", _jpeg(components=4))), hi.MSG_UNREADABLE)

    def test_truncated_jpeg(self):
        self.assertEqual(self._error(self._write("a.jpg", _jpeg()[:30])), hi.MSG_UNREADABLE)

    def test_not_an_image(self):
        self.assertEqual(self._error(self._write("a.png", b"hello, this is text")), hi.MSG_NOT_AN_IMAGE)

    def test_missing_file(self):
        self.assertEqual(self._error(TMP + "/nope.png"), hi.MSG_UNREADABLE)

    def test_fixture_files(self):
        d = _fixtures()
        self.assertEqual(hi.read_image_info(d + "pink_circle.png"), ("png", 120, 150, 4))
        self.assertEqual(hi.read_image_info(d + "photo.jpg"), ("jpeg", 300, 200, 3))
        self.assertEqual(hi.read_image_info(d + "CAMERA.JPG"), ("jpeg", 300, 200, 3))
        self.assertEqual(self._error(d + "photo_progressive.jpg"), hi.MSG_PROGRESSIVE)


class TestLimits(unittest.TestCase):

    BIG_HEAP = 64 * 1024 * 1024

    def _error(self, *args):
        try:
            hi.check_limits(*args)
        except HeroImportError as e:
            return str(e)
        return None

    def test_largest_png_that_fits_the_lvgl_cache(self):
        # 4 bytes a pixel: 960 x 960 fills the 3,686,400 byte cache exactly.
        self.assertIsNone(self._error("png", 960, 960, 100000, self.BIG_HEAP))
        self.assertEqual(self._error("png", 961, 960, 100000, self.BIG_HEAP),
                         hi.MSG_TOO_BIG.format(961, 960))

    def test_largest_jpeg_that_fits_the_lvgl_cache(self):
        # 3 bytes a pixel: 1280 x 960.
        self.assertIsNone(self._error("jpeg", 1280, 960, 100000, self.BIG_HEAP))
        self.assertEqual(self._error("jpeg", 4032, 3024, 3000000, self.BIG_HEAP),
                         hi.MSG_TOO_BIG.format(4032, 3024))

    def test_too_big_message_names_the_size(self):
        self.assertTrue("4032 x 3024" in hi.MSG_TOO_BIG.format(4032, 3024))

    def test_not_enough_memory(self):
        need = hi.decode_bytes("jpeg", 800, 600, 50000) + hi.MEMORY_MARGIN_BYTES
        self.assertIsNone(self._error("jpeg", 800, 600, 50000, need))
        self.assertEqual(self._error("jpeg", 800, 600, 50000, need - 1),
                         hi.MSG_NO_MEMORY.format(800, 600))

    def test_png_needs_more_memory_than_jpeg(self):
        self.assertTrue(hi.decode_bytes("png", 400, 500, 90000) > hi.decode_bytes("jpeg", 400, 500, 90000))

    def test_estimates_cover_the_measured_peaks(self):
        # Free heap the desktop build needed to import these (see
        # DECODE_OVERHEAD_BYTES): the estimate must not be lower.
        self.assertTrue(hi.decode_bytes("png", 600, 750, 352864) >= 6675781)
        self.assertTrue(hi.decode_bytes("jpeg", 1000, 750, 23056) >= 3096093)
        self.assertTrue(hi.decode_bytes("jpeg", 640, 480, 14200) >= 1759375)

    def test_hero_sized_png_fits_a_board_with_8_mb_psram(self):
        # The 3.5 inch board has about 6.8 MB free at boot.
        self.assertIsNone(self._error("png", 400, 500, 150000, 6800000))
        self.assertEqual(self._error("png", 600, 750, 352864, 6800000),
                         hi.MSG_NO_MEMORY.format(600, 750))

    def test_empty_image(self):
        self.assertEqual(self._error("png", 0, 100, 10, self.BIG_HEAP), hi.MSG_UNREADABLE)

    def test_decode_blocks(self):
        self.assertEqual(hi.decode_blocks("jpeg", 1000, 750, 23056), (2250000,))
        self.assertEqual(hi.decode_blocks("png", 400, 500, 191564), (191564, 800500, 800000))
        self.assertEqual(hi.decode_blocks("png", 400, 500, 191564, 8), (191564, 1600500, 1600000))

    def test_16_bit_png_needs_more_memory(self):
        # An 8-bit PNG keeps the measured estimate: the file plus three
        # times the decoded pixels.
        self.assertEqual(hi.decode_bytes("png", 800, 800, 1000),
                         3 * (800 * 800 * 4 + 800) + 1000 + hi.DECODE_OVERHEAD_BYTES)
        # At 16 bits a channel lodepng holds 8 bytes a pixel twice before
        # its 4-byte output: refused where an 8-bit PNG of that size fits.
        need_8 = hi.decode_bytes("png", 800, 800, 1000) + hi.MEMORY_MARGIN_BYTES
        self.assertTrue(hi.decode_bytes("png", 800, 800, 1000, 8) >= 1000 + 16 * 800 * 800)
        self.assertIsNone(self._error("png", 800, 800, 1000, need_8))
        self.assertEqual(self._error("png", 800, 800, 1000, need_8, 8),
                         hi.MSG_NO_MEMORY.format(800, 800))

    def test_heap_has_blocks(self):
        self.assertTrue(hi.heap_has_blocks((100000, 200000)))
        # Far more than the test heap holds: refused, without raising.
        self.assertFalse(hi.heap_has_blocks((64 * 1024 * 1024,)))
        # A block that fits alone but not next to the others.
        self.assertFalse(hi.heap_has_blocks((9 * 1024 * 1024, 9 * 1024 * 1024)))


class TestBinHeader(unittest.TestCase):

    def test_round_trip(self):
        head = hi.bin_header(160, 200, 640)
        self.assertEqual(len(head), hi.BIN_HEADER_BYTES)
        self.assertEqual(head[0], 0x19)  # LV_IMAGE_HEADER_MAGIC
        self.assertEqual(head[1], 0x10)  # LV_COLOR_FORMAT_ARGB8888
        self.assertEqual(hi.parse_bin_header(head), (160, 200, 640, 0x10))

    def test_round_trip_rgb565(self):
        # A camera photo: no transparency, two bytes a pixel.
        head = hi.bin_header(160, 200, 320, hi.LV_COLOR_FORMAT_RGB565)
        self.assertEqual(head[1], 0x12)  # LV_COLOR_FORMAT_RGB565
        self.assertEqual(hi.parse_bin_header(head), (160, 200, 320, 0x12))

    def test_rejects_other_files(self):
        self.assertIsNone(hi.parse_bin_header(b""))
        self.assertIsNone(hi.parse_bin_header(_png_head(10, 10)))
        self.assertIsNone(hi.parse_bin_header(hi.bin_header(160, 200, 600)))  # stride < 4 * w
        self.assertIsNone(hi.parse_bin_header(hi.bin_header(160, 200, 300, hi.LV_COLOR_FORMAT_RGB565)))
        self.assertIsNone(hi.parse_bin_header(hi.bin_header(160, 200, 480, 0x0F)))  # RGB888

    def test_visible_pixels(self):
        buf = bytearray(4 * 10)
        self.assertFalse(hi.has_visible_pixels(buf))
        buf[4 * 7 + 3] = 1
        self.assertTrue(hi.has_visible_pixels(buf))


class TestCoverScale(unittest.TestCase):
    """Zoom at which a camera photo fills the hero box (256 = 1.0x)."""

    def _covers(self, w, h, rotation, box_w, box_h):
        # With two of the photo's pixels to spare on each side.
        zoom = hi.cover_scale(w, h, rotation, box_w, box_h)
        if (rotation // 900) % 2:
            w, h = h, w
        return (w - 4) * zoom >= box_w * 256 and (h - 4) * zoom >= box_h * 256

    def test_square_photo_in_the_hero_box(self):
        # 240 x 240 into 160 x 200: the height decides.
        self.assertEqual(hi.cover_scale(240, 240, 0, 160, 200), 217)

    def test_turned_photo_swaps_its_sides(self):
        self.assertEqual(hi.cover_scale(320, 240, 0, 160, 200), 217)
        self.assertEqual(hi.cover_scale(320, 240, 900, 160, 200), 174)
        self.assertEqual(hi.cover_scale(320, 240, -900, 160, 200), 174)
        self.assertEqual(hi.cover_scale(320, 240, 1800, 160, 200), 217)

    def test_small_photo_is_grown_with_pixels_to_spare(self):
        # 96 x 96 into 120 x 150: 256 * 150 / 92, rounded up.
        self.assertEqual(hi.cover_scale(96, 96, -900, 120, 150), 418)

    def test_always_covers(self):
        for w, h in ((240, 240), (320, 240), (640, 480), (96, 96), (160, 120), (1280, 720)):
            for rotation in (0, 900, 1800, 2700, -900):
                for box_w, box_h in ((120, 150), (160, 200), (80, 100)):
                    self.assertTrue(self._covers(w, h, rotation, box_w, box_h),
                                    (w, h, rotation, box_w, box_h))


class TestPicking(unittest.TestCase):

    def test_first_image_path(self):
        self.assertEqual(hi.first_image_path(["/sdcard/", "/sdcard/notes.txt", "/sdcard/ME.JPG", "/sdcard/b.png"]),
                         "/sdcard/ME.JPG")
        self.assertEqual(hi.first_image_path(["data/images/x.jpeg"]), "data/images/x.jpeg")
        self.assertIsNone(hi.first_image_path(["/sdcard/"]))
        self.assertIsNone(hi.first_image_path(None))

    def test_picker_patterns(self):
        for name in ("a.png", "a.PNG", "a.jpg", "a.JPG", "a.jpeg"):
            self.assertTrue(hi.is_image_name(name))
        for name in ("a.bmp", "a.gif", "a.raw", "png"):
            self.assertFalse(hi.is_image_name(name))

    def test_picker_start_dir_without_sd_card(self):
        # The desktop build has no SD card set up.
        self.assertEqual(hi.picker_start_dir(), hi.IMAGES_DIR)


class TestFiles(unittest.TestCase):

    def tearDown(self):
        _rmtree(TMP)

    def test_ensure_dir_makes_parents(self):
        hi._ensure_dir(TMP + "/a/b")
        self.assertTrue(os.stat(TMP + "/a/b")[0] & 0x4000)
        hi._ensure_dir(TMP + "/a/b")  # already there: no error

    def test_new_name_never_returns_an_existing_file(self):
        hi._ensure_dir(TMP)
        first = hi._new_name(TMP, "hero_", "bin")
        open(first, "wb").close()
        second = hi._new_name(TMP, "hero_", "bin")
        self.assertTrue(second != first)
        self.assertTrue(second.startswith(TMP + "/hero_") and second.endswith(".bin"))

    def test_leftover_copies_are_removed(self):
        hi._ensure_dir(TMP)
        for name in ("import_1.jpg", "import_2.png", "hero_3.bin"):
            open(TMP + "/" + name, "wb").close()
        hi._remove_leftover_copies(TMP)
        self.assertEqual(os.listdir(TMP), ["hero_3.bin"])

    def test_unused_heroes_are_removed(self):
        hi._ensure_dir(TMP)
        names = ("hero_1.bin", "hero_2_5.bin", "hero_99.bin", "hero_2_77.bin",
                 "hero_x.bin", "hero_1.png", "other.bin", "import_1.jpg")
        for name in names:
            open(TMP + "/" + name, "wb").close()
        hi.remove_unused_heroes(TMP, [TMP + "/hero_1.bin", TMP + "/hero_2_5.bin", None, ""])
        self.assertEqual(sorted(os.listdir(TMP)),
                         ["hero_1.bin", "hero_1.png", "hero_2_5.bin", "hero_x.bin",
                          "import_1.jpg", "other.bin"])

    def test_unused_heroes_without_the_folder(self):
        hi.remove_unused_heroes(TMP + "/missing", [])

    def test_unused_heroes_kept_by_file_name(self):
        # The same file written another way still counts as in use.
        hi._ensure_dir(TMP)
        for name in ("hero_1.bin", "hero_2_5.bin"):
            open(TMP + "/" + name, "wb").close()
        hi.remove_unused_heroes(TMP, ["/" + TMP + "/hero_1.bin", "./" + TMP + "/hero_2_5.bin"])
        self.assertEqual(sorted(os.listdir(TMP)), ["hero_1.bin", "hero_2_5.bin"])

    def test_saved_to_storage(self):
        hi._ensure_dir(TMP)

        class _Saved:
            filepath = TMP + "/config.json"

        with open(_Saved.filepath, "w") as f:
            f.write('{"hero_custom": "a.bin", "hero_image": "custom"}')
        self.assertTrue(hi.saved_to_storage(_Saved(), {"hero_custom": "a.bin", "hero_image": "custom"}))
        self.assertFalse(hi.saved_to_storage(_Saved(), {"hero_custom": "b.bin"}))
        # A write that ran out of space can leave the file empty or cut short.
        for text in ("", '{"hero_custom": "a.b'):
            with open(_Saved.filepath, "w") as f:
                f.write(text)
            self.assertFalse(hi.saved_to_storage(_Saved(), {"hero_custom": "a.bin"}), text)
        os.remove(_Saved.filepath)
        self.assertFalse(hi.saved_to_storage(_Saved(), {"hero_custom": "a.bin"}))

        class _NoFile:
            pass

        # A MicroPythonOS without the attribute: nothing to check against.
        self.assertTrue(hi.saved_to_storage(_NoFile(), {"hero_custom": "a.bin"}))


class _Prefs:
    def __init__(self, values):
        self.values = values

    def get_string(self, key, default=None):
        return self.values.get(key, default)


class TestDisplayHelpers(unittest.TestCase):

    def setUp(self):
        self._orig_exists = DisplayWallet._asset_exists
        self.stat_calls = []

    def tearDown(self):
        DisplayWallet._asset_exists = self._orig_exists

    def _fake_device_fs(self, files):
        # On the ESP32, os.stat("") succeeds (it is the root folder), so any
        # path, the empty one included, "exists" unless guarded.
        def exists(path):
            self.stat_calls.append(path)
            return path == "" or path in files
        DisplayWallet._asset_exists = staticmethod(exists)

    def test_label(self):
        self.assertEqual(_hero_label(CUSTOM_HERO_VALUE), "Your image")

    def test_cycle_without_an_imported_image(self):
        self.assertEqual(_hero_cycle(DisplayWallet.HERO_CYCLE, False), [value for _, value in HERO_OPTIONS])

    def test_cycle_with_an_imported_image(self):
        cycle = _hero_cycle(DisplayWallet.HERO_CYCLE, True)
        self.assertEqual(cycle[-2:], [CUSTOM_HERO_VALUE, "none"])
        self.assertEqual(len(cycle), len(HERO_OPTIONS) + 1)
        self.assertEqual(len(DisplayWallet.HERO_CYCLE), len(HERO_OPTIONS))  # base unchanged

    def test_no_imported_image_even_where_empty_path_exists(self):
        self._fake_device_fs([])
        self.assertIsNone(_custom_hero_path(_Prefs({}), ""))
        self.assertIsNone(_custom_hero_path(_Prefs({"hero_custom": ""}), ""))
        self.assertFalse("" in self.stat_calls)

    def test_imported_image_per_slot(self):
        self._fake_device_fs(["data/x/hero_2_5.bin"])
        prefs = _Prefs({"hero_custom_2": "data/x/hero_2_5.bin", "hero_custom": "data/x/gone.bin"})
        self.assertEqual(_custom_hero_path(prefs, "_2"), "data/x/hero_2_5.bin")
        self.assertIsNone(_custom_hero_path(prefs, ""))

    def test_shown_hero(self):
        self._fake_device_fs(["data/x/hero_5.bin"])
        self.assertEqual(_shown_hero(_Prefs({}), ""), "lightningpiggy")
        self.assertEqual(_shown_hero(_Prefs({"hero_image": "dino"}), ""), "dino")
        self.assertEqual(_shown_hero(_Prefs({"hero_image": CUSTOM_HERO_VALUE}), ""), "lightningpiggy")
        self.assertEqual(_shown_hero(_Prefs({"hero_image": CUSTOM_HERO_VALUE,
                                             "hero_custom": "data/x/hero_5.bin"}), ""), CUSTOM_HERO_VALUE)

    def test_custom_value_is_not_a_hero_name(self):
        self.assertFalse(CUSTOM_HERO_VALUE in [value for _, value in HERO_OPTIONS])

    def test_zoom(self):
        self.assertEqual(_custom_hero_zoom(160, 160), 256)
        self.assertEqual(_custom_hero_zoom(120, 160), 192)
        self.assertEqual(_custom_hero_zoom(80, 0), 256)


if __name__ == "__main__":
    unittest.main()
