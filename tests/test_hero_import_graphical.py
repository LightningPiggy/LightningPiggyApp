"""
Graphical tests for using a picture of the user's own as the hero.

piggy_hero_import.import_image() has LVGL decode a PNG or JPEG, shrink it to
the hero box and save it as a .bin image; these tests decode the small
fixture images in tests/fixtures/hero_import/ for real. Then the Hero Image
picker flow: the file picker's result is handed to the picker the way
FileExplorerActivity hands it back, and the main display's hero and its
tap-to-cycle are checked with the imported image.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_hero_import_graphical.py
"""

import gc
import json
import os
import sys
import unittest

import lvgl as lv

for _m in ("displaywallet", "piggy_hero_import"):
    sys.modules.pop(_m, None)
import piggy_hero_import as hi
from displaywallet import (
    CUSTOM_HERO_VALUE,
    DisplayWallet,
    HeroImageSettingsActivity,
)

from mpos import Intent, SharedPreferences
from mpos.ui.testing import verify_text_on_any_layer, wait_for_render

PREFS_NAME = "com.lightningpiggy.displaywallet.test_hero_import"
TMP = "tmp_hero_import_graphical"
W, H = 160, 200


def _fixture(name):
    return hi.__file__.rsplit("/", 3)[0] + "/tests/fixtures/hero_import/" + name


def _rmtree(path):
    try:
        names = os.listdir(path)
    except OSError:
        return
    for name in names:
        os.remove(path + "/" + name)
    os.rmdir(path)


def _pixel(data, stride, x, y):
    # ARGB8888 is stored B, G, R, A.
    i = y * stride + x * 4
    return data[i + 2], data[i + 1], data[i], data[i + 3]


def _close(a, b, tol=40):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


class _FullFile:
    """A file opened on a full disk: it exists, but writing to it runs out of
    space."""

    def __init__(self, f):
        self._f = f

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._f.close()

    def write(self, data):
        raise OSError(hi.ENOSPC)

    def close(self):
        self._f.close()


def _snapshot(src, w, h):
    container = lv.obj(lv.layer_top())
    image = lv.image(container)
    try:
        container.add_flag(lv.obj.FLAG.HIDDEN)
        container.set_size(w, h)
        container.set_style_pad_all(0, lv.PART.MAIN)
        container.set_style_border_width(0, lv.PART.MAIN)
        container.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        image.set_src(src)
        image.center()
        buf = bytearray(w * h * 4)
        lv.snapshot_take_to_buf(container, lv.COLOR_FORMAT.ARGB8888, lv.image_dsc_t(), buf, len(buf))
        return buf
    finally:
        image.delete()
        container.delete()


class _Base(unittest.TestCase):

    def setUp(self):
        self._orig_dir = hi.IMPORT_DIR
        hi.IMPORT_DIR = TMP
        _rmtree(TMP)
        self.prefs = SharedPreferences(PREFS_NAME)

    def tearDown(self):
        hi.IMPORT_DIR = self._orig_dir
        _rmtree(TMP)
        editor = self.prefs.edit()
        editor.remove_all()
        editor.commit()

    def _import(self, name, suffix=""):
        return hi.import_image(_fixture(name), suffix, W, H)

    def _error(self, name):
        try:
            self._import(name)
        except hi.HeroImportError as e:
            return str(e)
        return None


class TestImportImage(_Base):

    def test_png_keeps_transparency(self):
        path = self._import("pink_circle.png")
        self.assertEqual(os.stat(path)[6], hi.BIN_HEADER_BYTES + W * H * 4)
        _, data, w, h = hi.load_hero_image(path)
        self.assertEqual((w, h), (W, H))
        # 120x150 grows to fill the 160x200 box (same 4:5 shape).
        self.assertEqual(_pixel(data, W * 4, 0, 0)[3], 0)  # clear corner
        self.assertTrue(_close(_pixel(data, W * 4, 80, 100), (255, 200, 0, 255)))  # yellow middle
        self.assertTrue(_close(_pixel(data, W * 4, 80, 50), (240, 120, 170, 255)))  # pink circle

    def test_wide_jpeg_is_letterboxed(self):
        path = self._import("photo.jpg")
        _, data, w, h = hi.load_hero_image(path)
        # 300x200 fits as 160x107, centred: clear bands above and below.
        self.assertEqual(_pixel(data, W * 4, 80, 5)[3], 0)
        self.assertEqual(_pixel(data, W * 4, 80, 195)[3], 0)
        self.assertTrue(_close(_pixel(data, W * 4, 80, 100), (30, 60, 200, 255)))  # blue ellipse

    def test_upper_case_extension(self):
        # LVGL's JPEG decoder only opens lower-case .jpg names.
        path = self._import("CAMERA.JPG")
        self.assertIsNotNone(hi.load_hero_image(path))

    def test_progressive_jpeg_is_refused(self):
        self.assertEqual(self._error("photo_progressive.jpg"), hi.MSG_PROGRESSIVE)
        self.assertFalse(TMP in os.listdir())  # refused before anything is written

    def test_decode_failure_leaves_no_copy(self):
        # A baseline JPEG header with no Huffman tables or image data: it
        # passes the header check, is copied, then LVGL can't decode it.
        frame = bytes([8, 0, 50, 0, 40, 3]) + bytes(9)
        bad = (b"\xff\xd8" + b"\xff\xdb\x00\x43" + bytes(65)
               + b"\xff\xc0" + (len(frame) + 2).to_bytes(2, "big") + frame + b"\xff\xd9")
        hi._ensure_dir(TMP)
        with open(TMP + "/bad.jpg", "wb") as f:
            f.write(bad)
        try:
            hi.import_image(TMP + "/bad.jpg", "", W, H)
            error = None
        except hi.HeroImportError as e:
            error = str(e)
        self.assertEqual(error, hi.MSG_UNREADABLE)
        self.assertEqual(os.listdir(TMP), ["bad.jpg"])

    def test_fragmented_heap_is_refused_before_decoding(self):
        orig = hi.heap_has_blocks
        hi.heap_has_blocks = lambda sizes: False
        try:
            self.assertEqual(self._error("photo.jpg"), hi.MSG_NO_MEMORY.format(300, 200))
        finally:
            hi.heap_has_blocks = orig

    def test_full_storage_says_so(self):
        # Writing the copy or the hero runs out of space: no free-space
        # check beforehand, the write's error says it, and the partly
        # written file is removed.
        real_open = open
        for full in ("/import_", "/hero_"):
            def full_open(path, mode="r", *args, full=full):
                if "w" in mode and full in path:
                    return _FullFile(real_open(path, mode, *args))
                return real_open(path, mode, *args)

            hi.open = full_open
            try:
                self.assertEqual(self._error("photo.jpg"), hi.MSG_NO_SPACE, full)
            finally:
                hi.open = real_open
            self.assertEqual(os.listdir(TMP), [], full)

    def test_no_copies_left_behind(self):
        path = self._import("photo.jpg")
        self.assertEqual(os.listdir(TMP), [path.rsplit("/", 1)[1]])

    def test_each_import_gets_a_new_file(self):
        first = self._import("photo.jpg")
        second = self._import("photo.jpg")
        self.assertTrue(first != second)

    def test_slot_suffix_in_the_name(self):
        path = self._import("photo.jpg", "_2")
        self.assertTrue(path.startswith(TMP + "/hero_2_"))

    def test_saved_image_draws_like_the_import(self):
        path = self._import("pink_circle.png")
        dsc, data, w, h = hi.load_hero_image(path)
        drawn = _snapshot(dsc, w, h)
        self.assertTrue(bytes(drawn) == bytes(data[:w * h * 4]))

    def test_load_rejects_other_files(self):
        self.assertIsNone(hi.load_hero_image(None))
        self.assertIsNone(hi.load_hero_image(TMP + "/missing.bin"))
        self.assertIsNone(hi.load_hero_image(_fixture("pink_circle.png")))

    def _import_with_cache_drop(self, drop):
        orig = hi._image_cache_drop
        hi._image_cache_drop = lambda: drop
        try:
            return self._import("photo.jpg")
        finally:
            hi._image_cache_drop = orig

    def test_decoded_picture_is_dropped_from_the_cache(self):
        # On a MicroPythonOS with lv.image.cache_drop the import frees the
        # decoded picture straight away, by the source it was drawn from.
        dropped = []
        path = self._import_with_cache_drop(dropped.append)
        self.assertEqual(len(dropped), 1)
        self.assertTrue(dropped[0].startswith("M:" + TMP + "/import_"), dropped[0])
        self.assertTrue(dropped[0].endswith(".jpg"), dropped[0])
        self.assertIsNotNone(hi.load_hero_image(path))

    def test_without_cache_drop_or_when_it_fails(self):
        # Older firmware has no cache_drop; a failing one changes nothing.
        def fails(src):
            raise RuntimeError("no")

        for drop in (None, fails):
            path = self._import_with_cache_drop(drop)
            self.assertIsNotNone(hi.load_hero_image(path))
            self.assertEqual(os.listdir(TMP), [path.rsplit("/", 1)[1]])
            os.remove(path)

    def test_cache_drop_frees_the_memory(self):
        if not hasattr(lv.image, "cache_drop"):
            self.skipTest("this MicroPythonOS has no lv.image.cache_drop")
        # photo.jpg decodes to 300 x 200 x 3 = 180,000 bytes.
        self._import("photo.jpg")
        gc.collect()
        before = gc.mem_free()
        self._import("photo.jpg")
        gc.collect()
        self.assertTrue(before - gc.mem_free() < 90000, before - gc.mem_free())

    def test_load_without_memory_falls_back(self):
        # Not enough free memory to read the pixels: no image, so the
        # wallet shows its default hero, instead of an error.
        path = self._import("photo.jpg")
        real_open = open

        class _NoRoom:
            def __init__(self, f):
                self._f = f

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._f.close()

            def read(self, n=-1):
                if n is None or n < 0:
                    raise MemoryError
                return self._f.read(n)

        hi.open = lambda path, mode="r", *args: _NoRoom(real_open(path, mode, *args))
        try:
            self.assertIsNone(hi.load_hero_image(path))
        finally:
            hi.open = real_open
        self.assertIsNotNone(hi.load_hero_image(path))


class TestHeroPicker(_Base):

    def setUp(self):
        super().setUp()
        self.changes = []
        self.activity = None

    def tearDown(self):
        if self.activity:
            self.activity._close_popup()
        try:
            from mpos.ui import back_screen
            back_screen()
            wait_for_render(iterations=50)
        except Exception:
            pass
        super().tearDown()

    def _open(self, hero="lightningpiggy", custom_path=None, key="hero_image"):
        editor = self.prefs.edit()
        editor.put_string(key, hero)
        if custom_path:
            editor.put_string(key.replace("hero_image", "hero_custom"), custom_path)
        editor.commit()
        intent = Intent(activity_class=HeroImageSettingsActivity)
        intent.putExtra("prefs", self.prefs)
        self.setting = {"key": key, "changed_callback": self.changes.append}
        intent.putExtra("setting", self.setting)
        self.activity = HeroImageSettingsActivity()
        self.activity.intent = intent
        self.activity.onCreate()
        # setContentView slides the screen in over 500 ms; each render
        # iteration advances LVGL's clock by 16 ms.
        wait_for_render(iterations=50)
        return self.activity

    def _pick(self, paths, ok=True):
        self.activity._on_image_file_picked({"result_code": ok, "data": {"paths": paths}})
        # The import starts IMPORT_DELAY_MS later (700 ms); each render
        # iteration advances LVGL's clock by 16 ms.
        wait_for_render(iterations=60)

    def _custom_cb(self):
        return self.activity.checkboxes[self.activity._custom_index]

    def _checked(self, cb):
        return bool(cb.get_state() & lv.STATE.CHECKED)

    def test_no_own_image_yet(self):
        act = self._open()
        self.assertTrue(self._custom_cb().has_flag(lv.obj.FLAG.HIDDEN))
        self.assertTrue(verify_text_on_any_layer("Choose image..."))
        self.assertTrue(verify_text_on_any_layer("Your Own"))
        self.assertTrue(self._checked(act.checkboxes[0]))

    def test_picking_an_image_imports_and_selects_it(self):
        act = self._open()
        self._pick([_fixture("pink_circle.png")])
        path = self.prefs.get_string("hero_custom")
        self.assertTrue(path.startswith(TMP + "/hero_"))
        self.assertEqual(self.prefs.get_string("hero_image"), CUSTOM_HERO_VALUE)
        self.assertEqual(self.changes, [CUSTOM_HERO_VALUE])
        self.assertFalse(self._custom_cb().has_flag(lv.obj.FLAG.HIDDEN))
        self.assertTrue(self._checked(self._custom_cb()))
        self.assertFalse(self._checked(act.checkboxes[0]))
        self.assertIsNotNone(act._preview_image)
        self.assertTrue(verify_text_on_any_layer("Choose image..."))  # label restored

    def test_slot_two_uses_its_own_keys(self):
        self._open(key="hero_image_2")
        self._pick([_fixture("photo.jpg")])
        self.assertTrue(self.prefs.get_string("hero_custom_2").startswith(TMP + "/hero_2_"))
        self.assertEqual(self.prefs.get_string("hero_image_2"), CUSTOM_HERO_VALUE)
        self.assertIsNone(self.prefs.get_string("hero_custom"))

    def test_customise_row_shows_the_new_choice(self):
        # The Customise screen rebuilds its rows from the setting's
        # placeholder when it comes back from the picker.
        act = self._open()
        label, value = act._options[1]
        act._choose(1)
        self.assertEqual(self.setting["placeholder"], label)
        self._pick([_fixture("pink_circle.png")])
        self.assertEqual(self.setting["placeholder"], "Your image")

    def _settings_on_storage(self):
        with open(self.prefs.filepath) as f:
            return json.load(f)

    def _pick_with_full_settings_file(self, paths):
        # The image fits, but the first write of the settings file runs out
        # of space (and empties it, as a write opened with "w" does).
        import mpos.shared_preferences as sp

        real_open = open
        failed = []

        def full_open(path, mode="r", *args):
            if "w" in mode and path == self.prefs.filepath and not failed:
                failed.append(path)
                return _FullFile(real_open(path, mode, *args))
            return real_open(path, mode, *args)

        sp.open = full_open
        try:
            self._pick(paths)
        finally:
            sp.open = real_open
        self.assertEqual(failed, [self.prefs.filepath])

    def test_full_storage_while_saving_the_settings(self):
        # The new image is removed again, the settings are saved as they
        # were (the old image stays the hero), and the user is told.
        old = self._import("photo.jpg")
        self._open(hero=CUSTOM_HERO_VALUE, custom_path=old)
        self._pick_with_full_settings_file([_fixture("pink_circle.png")])
        self.assertEqual(os.listdir(TMP), [old.rsplit("/", 1)[1]])
        self.assertEqual(self.prefs.get_string("hero_custom"), old)
        saved = self._settings_on_storage()
        self.assertEqual((saved.get("hero_custom"), saved.get("hero_image")), (old, CUSTOM_HERO_VALUE))
        self.assertTrue(verify_text_on_any_layer(hi.MSG_NO_SPACE))
        self.assertTrue(verify_text_on_any_layer("Choose image..."))

    def test_full_storage_on_the_first_image(self):
        act = self._open(hero="dino")
        self._pick_with_full_settings_file([_fixture("pink_circle.png")])
        self.assertEqual(os.listdir(TMP), [])
        self.assertEqual(self.prefs.get_string("hero_image"), "dino")
        saved = self._settings_on_storage()
        self.assertEqual((saved.get("hero_custom") or "", saved.get("hero_image")), ("", "dino"))
        self.assertTrue(self._custom_cb().has_flag(lv.obj.FLAG.HIDDEN))
        self.assertTrue(self._checked(act.checkboxes[act._options.index(("Lightning Dino", "dino"))]))
        self.assertEqual(self.changes, [])
        self.assertTrue(verify_text_on_any_layer(hi.MSG_NO_SPACE))

    def test_picking_again_replaces_the_old_image(self):
        self._open()
        self._pick([_fixture("pink_circle.png")])
        old = self.prefs.get_string("hero_custom")
        self._pick([_fixture("photo.jpg")])
        new = self.prefs.get_string("hero_custom")
        self.assertTrue(new != old)
        self.assertEqual(os.listdir(TMP), [new.rsplit("/", 1)[1]])
        # The slot already showed its own image; the display still updates.
        self.assertEqual(self.changes, [CUSTOM_HERO_VALUE, CUSTOM_HERO_VALUE])

    def test_unreadable_image_explains_and_keeps_the_choice(self):
        act = self._open(hero="dino")
        self._pick([_fixture("photo_progressive.jpg")])
        self.assertIsNotNone(act.popup_modal)
        self.assertTrue(verify_text_on_any_layer("Can't use this image"))
        self.assertTrue(verify_text_on_any_layer("progressive"))
        self.assertEqual(self.prefs.get_string("hero_image"), "dino")
        self.assertIsNone(self.prefs.get_string("hero_custom"))
        self.assertEqual(self.changes, [])
        self.assertTrue(verify_text_on_any_layer("Choose image..."))

    def test_folder_only_asks_for_a_file(self):
        act = self._open()
        self._pick(["/sdcard/"])
        self.assertIsNotNone(act.popup_modal)
        self.assertTrue(verify_text_on_any_layer("then tap Confirm"))
        self.assertEqual(self.changes, [])

    def test_cancel_changes_nothing(self):
        act = self._open()
        self._pick([], ok=False)
        self.assertIsNone(act.popup_modal)
        self.assertEqual(self.changes, [])
        self.assertTrue(self._custom_cb().has_flag(lv.obj.FLAG.HIDDEN))

    def test_existing_own_image_is_listed_and_checked(self):
        path = self._import("photo.jpg")
        act = self._open(hero=CUSTOM_HERO_VALUE, custom_path=path)
        self.assertFalse(self._custom_cb().has_flag(lv.obj.FLAG.HIDDEN))
        self.assertTrue(self._checked(self._custom_cb()))
        self.assertIsNotNone(act._preview_image)

    def test_opening_removes_heroes_no_wallet_uses(self):
        # Left behind by a reset while saving: the next visit removes it,
        # and keeps both wallets' own images.
        second = self._import("photo.jpg", "_2")
        editor = self.prefs.edit()
        editor.put_string("hero_custom_2", second)
        editor.commit()
        unused = self._import("pink_circle.png")
        first = self._import("photo.jpg")
        self._open(hero=CUSTOM_HERO_VALUE, custom_path=first)
        self.assertEqual(sorted(os.listdir(TMP)),
                         sorted([first.rsplit("/", 1)[1], second.rsplit("/", 1)[1]]))
        self.assertTrue(unused.rsplit("/", 1)[1] not in os.listdir(TMP))

    def test_missing_own_image_falls_back_to_piggy(self):
        act = self._open(hero=CUSTOM_HERO_VALUE, custom_path=TMP + "/gone.bin")
        self.assertTrue(self._custom_cb().has_flag(lv.obj.FLAG.HIDDEN))
        self.assertTrue(self._checked(act.checkboxes[0]))

    def test_import_waits_for_the_screen_to_settle(self):
        act = self._open()
        act._on_image_file_picked({"result_code": True, "data": {"paths": [_fixture("photo.jpg")]}})
        wait_for_render(iterations=20)  # 320 ms: still sliding back in
        self.assertEqual(act.choose_label.get_text(), "Loading image...")
        self.assertIsNone(self.prefs.get_string("hero_custom"))
        wait_for_render(iterations=40)
        self.assertEqual(act.choose_label.get_text(), "Choose image...")
        self.assertIsNotNone(self.prefs.get_string("hero_custom"))

    def test_leaving_before_the_import_cancels_it(self):
        act = self._open()
        act._on_image_file_picked({"result_code": True, "data": {"paths": [_fixture("photo.jpg")]}})
        act.onPause(lv.screen_active())
        self.assertIsNone(act._import_timer)
        self.assertEqual(act.choose_label.get_text(), "Choose image...")
        wait_for_render(iterations=60)
        self.assertIsNone(self.prefs.get_string("hero_custom"))
        self.assertEqual(self.changes, [])

    def test_choosing_a_character_keeps_the_own_image_file(self):
        act = self._open()
        self._pick([_fixture("pink_circle.png")])
        path = self.prefs.get_string("hero_custom")
        act._choose(1)
        self.assertEqual(self.prefs.get_string("hero_image"), "lightningpiggy_love")
        self.assertIsNone(act._preview_image)
        self.assertTrue(path.rsplit("/", 1)[1] in os.listdir(TMP))
        act._choose(act._custom_index)
        self.assertEqual(self.prefs.get_string("hero_image"), CUSTOM_HERO_VALUE)


class _HeroOnlyWallet(DisplayWallet):
    """A DisplayWallet with just the widgets _update_hero_image touches."""

    def __init__(self, prefs):
        super().__init__()
        self.prefs = prefs
        self.screen = lv.obj()
        self.receive_qr = lv.obj(self.screen)
        self.receive_qr.set_size(96, 96)
        self.hero_container = lv.obj(self.screen)
        self.hero_image = lv.image(self.hero_container)

    def _active_slot_and_suffix(self):
        return 1, ""

    def _reposition_stale_indicator(self):
        pass


class TestMainDisplay(_Base):

    def _wallet(self, hero, custom_path=None):
        editor = self.prefs.edit()
        editor.put_string("hero_image", hero)
        if custom_path:
            editor.put_string("hero_custom", custom_path)
        editor.commit()
        dw = _HeroOnlyWallet(self.prefs)
        dw._update_hero_image()
        return dw

    def tearDown(self):
        super().tearDown()

    def test_shows_the_own_image(self):
        path = self._import("pink_circle.png")
        dw = self._wallet(CUSTOM_HERO_VALUE, path)
        self.assertIsNotNone(dw._custom_hero)
        self.assertFalse(dw.hero_image.has_flag(lv.obj.FLAG.HIDDEN))
        dw.screen.delete()

    def test_missing_file_shows_the_default_hero(self):
        dw = self._wallet(CUSTOM_HERO_VALUE, TMP + "/gone.bin")
        self.assertIsNone(dw._custom_hero)
        self.assertFalse(dw.hero_image.has_flag(lv.obj.FLAG.HIDDEN))
        dw.screen.delete()

    def test_switching_to_a_character_drops_the_pixels(self):
        path = self._import("pink_circle.png")
        dw = self._wallet(CUSTOM_HERO_VALUE, path)
        editor = self.prefs.edit()
        editor.put_string("hero_image", "dino")
        editor.commit()
        dw._update_hero_image()
        self.assertIsNone(dw._custom_hero)
        dw.screen.delete()

    def test_tap_cycle_includes_the_own_image(self):
        path = self._import("pink_circle.png")
        dw = self._wallet("torogoz", path)
        dw.hero_image_clicked_cb(None)
        self.assertEqual(self.prefs.get_string("hero_image"), CUSTOM_HERO_VALUE)
        dw.hero_image_clicked_cb(None)
        self.assertEqual(self.prefs.get_string("hero_image"), "none")
        dw.hero_image_clicked_cb(None)
        self.assertEqual(self.prefs.get_string("hero_image"), "lightningpiggy")
        dw.screen.delete()

    def test_tap_cycle_skips_it_without_an_image(self):
        dw = self._wallet("torogoz")
        dw.hero_image_clicked_cb(None)
        self.assertEqual(self.prefs.get_string("hero_image"), "none")
        dw.screen.delete()


if __name__ == "__main__":
    unittest.main()
