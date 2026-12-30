"""
Graphical tests for taking a photo with the board's camera as the hero.

piggy_hero_import.import_photo() turns a camera frame into a hero: these
tests hand it synthetic frames (colour, byte-swapped colour, grey; square
and 4:3; turned and not) and check the saved image. Then the Hero Image
picker's "Take a photo" flow, with the camera screen's result handed to the
picker the way HeroCameraActivity hands it back, and HeroCameraActivity
itself driving a fake camera.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_hero_camera_graphical.py
"""

import os
import sys
import unittest

import lvgl as lv

for _m in ("displaywallet", "piggy_hero_import", "piggy_hero_camera"):
    sys.modules.pop(_m, None)
import piggy_hero_camera as hc
import piggy_hero_import as hi
from displaywallet import CUSTOM_HERO_VALUE, HeroImageSettingsActivity

from mpos import CameraManager, Intent, SharedPreferences
from mpos.ui import view
from mpos.ui.testing import verify_text_on_any_layer, wait_for_render

PREFS_NAME = "com.lightningpiggy.displaywallet.test_hero_camera"
TMP = "tmp_hero_camera_graphical"
W, H = 160, 200
RED = (255, 0, 0)
BLUE = (0, 0, 255)


def _rgb565(colour):
    r, g, b = colour
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def _frame(w, h, top, bottom, swapped=False):
    """An RGB565 frame: `top` in its top half, `bottom` in its bottom half."""
    buf = bytearray(w * h * 2)
    for half, colour in ((0, top), (1, bottom)):
        v = _rgb565(colour)
        pair = bytes((v >> 8, v & 0xFF)) if swapped else bytes((v & 0xFF, v >> 8))
        row = pair * w
        for y in range(half * h // 2, (half + 1) * h // 2):
            buf[y * w * 2:(y + 1) * w * 2] = row
    return bytes(buf)


def _rmtree(path):
    try:
        names = os.listdir(path)
    except OSError:
        return
    for name in names:
        os.remove(path + "/" + name)
    os.rmdir(path)


def _files(path):
    try:
        return os.listdir(path)
    except OSError:
        return []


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


def _pixels(path):
    """(w, h, stride, pixels) of a saved hero, the pixels as ARGB8888 (a
    photo's RGB565 is widened, fully opaque)."""
    with open(path, "rb") as f:
        w, h, stride, cf = hi.parse_bin_header(f.read(hi.BIN_HEADER_BYTES))
        data = f.read()
    if cf != hi.LV_COLOR_FORMAT_RGB565:
        return w, h, stride, data
    out = bytearray(w * h * 4)
    for y in range(h):
        for x in range(w):
            i = y * stride + x * 2
            v = data[i] | (data[i + 1] << 8)
            r, g, b = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
            o = (y * w + x) * 4
            out[o] = (b << 3) | (b >> 2)
            out[o + 1] = (g << 2) | (g >> 4)
            out[o + 2] = (r << 3) | (r >> 2)
            out[o + 3] = 255
    return w, h, w * 4, bytes(out)


def _pixel(data, stride, x, y):
    # ARGB8888 is stored B, G, R, A.
    i = y * stride + x * 4
    return data[i + 2], data[i + 1], data[i], data[i + 3]


def _close(a, b, tol=40):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


def _uncovered_at_edge(data, stride, w, h, least_sum, band=3):
    """(x, y) of the first pixel in the outer `band` rows and columns of a
    w x h ARGB8888 image that the photo doesn't cover, or None. Uncovered
    pixels are see-through (a picture) or black (a photo's RGB565 has no
    transparency), and half covered ones darker than the photo: so a pixel
    counts as uncovered if it isn't opaque or its R + G + B is below
    `least_sum`."""
    sides = tuple(range(band)) + tuple(range(w - band, w))
    for y in range(h):
        for x in (range(w) if y < band or y >= h - band else sides):
            i = y * stride + x * 4
            if data[i + 3] != 255 or data[i] + data[i + 1] + data[i + 2] < least_sum:
                return x, y
    return None


def _photo(w=240, h=240, top=RED, bottom=BLUE, rotation=0):
    return {"frame": _frame(w, h, top, bottom), "width": w, "height": h,
            "cf": lv.COLOR_FORMAT.RGB565, "rotation": rotation}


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

    def _import(self, photo, suffix=""):
        return hi.import_photo(photo["frame"], photo["width"], photo["height"],
                               photo["cf"], photo["rotation"], suffix, W, H)

    def _error(self, photo):
        try:
            self._import(photo)
        except hi.HeroImportError as e:
            return str(e)
        return None


class TestImportPhoto(_Base):

    def _assert_fills_the_box(self, data, stride, w=W, h=H, least_sum=215):
        # Red and blue photos: R + G + B about 255, half that if half covered.
        where = _uncovered_at_edge(data, stride, w, h, least_sum)
        self.assertTrue(where is None, "uncovered at %s" % (where,))
        self.assertEqual(_pixel(data, stride, w // 2, h // 2)[3], 255)

    def test_every_camera_resolution_fills_every_hero_box(self):
        # Each resolution the camera settings offer, turned every way, in the
        # hero box of each screen size. Small photos are grown to fill the
        # box: they once left a see-through row or column at an edge.
        from mpos.ui.camera_settings import CameraSettingsActivity

        for _, value in CameraSettingsActivity.RESOLUTIONS:
            w, h = [int(n) for n in value.split("x")]
            frame = b"\xff\xff" * (w * h)  # white
            for rotation in (0, 900, -900, 1800):
                for box_w, box_h in ((80, 100), (120, 150), (160, 200)):
                    path = hi.import_photo(frame, w, h, lv.COLOR_FORMAT.RGB565, rotation,
                                           "", box_w, box_h)
                    _, _, stride, data = _pixels(path)
                    os.remove(path)
                    where = _uncovered_at_edge(data, stride, box_w, box_h, 600)
                    self.assertTrue(where is None, "%dx%d turned %d in %dx%d: uncovered at %s"
                                    % (w, h, rotation, box_w, box_h, where))

    def test_photo_fills_the_box_the_right_way_up(self):
        w, h, stride, data = _pixels(self._import(_photo()))
        self.assertEqual((w, h), (W, H))
        self._assert_fills_the_box(data, stride)
        self.assertTrue(_close(_pixel(data, stride, W // 2, 5)[:3], RED))
        self.assertTrue(_close(_pixel(data, stride, W // 2, H - 5)[:3], BLUE))

    def test_turned_camera(self):
        # Turned a quarter clockwise, the frame's top shows on the right.
        w, h, stride, data = _pixels(self._import(_photo(rotation=900)))
        self._assert_fills_the_box(data, stride)
        self.assertTrue(_close(_pixel(data, stride, W - 5, H // 2)[:3], RED))
        self.assertTrue(_close(_pixel(data, stride, 5, H // 2)[:3], BLUE))

    def test_wide_frame_is_cropped_to_fill(self):
        for rotation in (0, 900, -900):
            _rmtree(TMP)
            _, _, stride, data = _pixels(self._import(_photo(320, 240, rotation=rotation)))
            self._assert_fills_the_box(data, stride)

    def test_byte_swapped_colour(self):
        photo = _photo()
        photo["frame"] = _frame(240, 240, RED, BLUE, swapped=True)
        photo["cf"] = lv.COLOR_FORMAT.RGB565_SWAPPED
        _, _, stride, data = _pixels(self._import(photo))
        self.assertTrue(_close(_pixel(data, stride, W // 2, 5)[:3], RED))
        self.assertTrue(_close(_pixel(data, stride, W // 2, H - 5)[:3], BLUE))

    def test_grey_photo(self):
        photo = {"frame": bytes([128]) * (240 * 240), "width": 240, "height": 240,
                 "cf": lv.COLOR_FORMAT.L8, "rotation": 0}
        _, _, stride, data = _pixels(self._import(photo))
        self._assert_fills_the_box(data, stride, least_sum=300)
        self.assertTrue(_close(_pixel(data, stride, W // 2, H // 2)[:3], (128, 128, 128)))

    def test_short_frame_is_refused(self):
        photo = _photo()
        photo["frame"] = photo["frame"][:-2]
        self.assertEqual(self._error(photo), hi.MSG_PHOTO_UNUSABLE)
        self.assertEqual(_files(TMP), [])

    def test_other_formats_and_sizes_are_refused(self):
        for key, value in (("cf", lv.COLOR_FORMAT.ARGB8888), ("cf", None),
                           ("width", 0), ("frame", None), ("frame", b"")):
            photo = _photo()
            photo[key] = value
            self.assertEqual(self._error(photo), hi.MSG_PHOTO_UNUSABLE, key)

    def test_slot_suffix_in_the_name(self):
        path = self._import(_photo(), "_2")
        self.assertTrue(path.startswith(TMP + "/hero_2_"))

    def test_saved_photo_loads_as_a_hero(self):
        image = hi.load_hero_image(self._import(_photo()))
        self.assertTrue(image is not None)
        self.assertEqual(image[2:], (W, H))
        self.assertEqual(int(image[0].header.cf), lv.COLOR_FORMAT.RGB565)

    def test_photo_is_saved_as_rgb565(self):
        # Half the bytes of ARGB8888: half the time writing to flash.
        path = self._import(_photo())
        with open(path, "rb") as f:
            head = f.read(hi.BIN_HEADER_BYTES)
        self.assertEqual(hi.parse_bin_header(head), (W, H, W * 2, hi.LV_COLOR_FORMAT_RGB565))
        self.assertEqual(os.stat(path)[6], hi.BIN_HEADER_BYTES + W * H * 2)

    def test_full_storage_says_so(self):
        real_open = open

        def full_open(path, mode="r", *args):
            if "w" in mode and "/hero_" in path:
                return _FullFile(real_open(path, mode, *args))
            return real_open(path, mode, *args)

        hi.open = full_open
        try:
            self.assertEqual(self._error(_photo()), hi.MSG_NO_SPACE)
        finally:
            hi.open = real_open
        self.assertEqual(_files(TMP), [])


class TestPhotoInPicker(_Base):

    def setUp(self):
        super().setUp()
        self.changes = []
        self.activity = None
        self._orig_available = hc.available
        hc.available = lambda: True

    def tearDown(self):
        hc.available = self._orig_available
        if self.activity:
            self.activity._close_popup()
        try:
            from mpos.ui import back_screen
            back_screen()
            wait_for_render(iterations=50)
        except Exception:
            pass
        super().tearDown()

    def _open(self, key="hero_image"):
        editor = self.prefs.edit()
        editor.put_string(key, "lightningpiggy")
        editor.commit()
        intent = Intent(activity_class=HeroImageSettingsActivity)
        intent.putExtra("prefs", self.prefs)
        intent.putExtra("setting", {"key": key, "changed_callback": self.changes.append})
        self.activity = HeroImageSettingsActivity()
        self.activity.intent = intent
        self.activity.onCreate()
        wait_for_render(iterations=50)
        return self.activity

    def _custom_cb(self):
        return self.activity.checkboxes[self.activity._custom_index]

    def _disabled(self, button):
        return bool(button.get_state() & lv.STATE.DISABLED)

    def test_button_shows_with_a_camera(self):
        act = self._open()
        self.assertIsNotNone(act.photo_btn)
        self.assertTrue(verify_text_on_any_layer("Take a photo"))

    def test_no_button_without_a_camera(self):
        hc.available = lambda: False
        act = self._open()
        self.assertIsNone(act.photo_btn)
        self.assertFalse(verify_text_on_any_layer("Take a photo"))
        # The file import still works without it.
        act._set_importing(True)
        act._set_importing(False)
        self.assertEqual(act.choose_label.get_text(), "Choose image...")

    def test_photo_becomes_the_hero(self):
        act = self._open()
        act._on_photo_taken({"result_code": True, "data": _photo()})
        wait_for_render(iterations=20)  # 320 ms: still sliding back in
        self.assertEqual(act.photo_label.get_text(), "Saving photo...")
        self.assertEqual(act.choose_label.get_text(), "Choose image...")
        self.assertTrue(self._disabled(act.photo_btn))
        self.assertTrue(self._disabled(act.choose_btn))
        self.assertIsNone(self.prefs.get_string("hero_custom"))
        wait_for_render(iterations=40)
        self.assertTrue(self.prefs.get_string("hero_custom").startswith(TMP + "/hero_"))
        self.assertEqual(self.prefs.get_string("hero_image"), CUSTOM_HERO_VALUE)
        self.assertEqual(self.changes, [CUSTOM_HERO_VALUE])
        self.assertFalse(self._custom_cb().has_flag(lv.obj.FLAG.HIDDEN))
        self.assertTrue(act._preview_image is not None)
        self.assertEqual(act.photo_label.get_text(), "Take a photo")
        self.assertFalse(self._disabled(act.photo_btn))
        self.assertFalse(self._disabled(act.choose_btn))

    def test_photo_replaces_an_imported_image(self):
        self._open()
        self.activity._on_photo_taken({"result_code": True, "data": _photo()})
        wait_for_render(iterations=60)
        old = self.prefs.get_string("hero_custom")
        self.activity._on_photo_taken({"result_code": True, "data": _photo(top=BLUE, bottom=RED)})
        wait_for_render(iterations=60)
        new = self.prefs.get_string("hero_custom")
        self.assertTrue(new != old)
        self.assertEqual(os.listdir(TMP), [new.rsplit("/", 1)[1]])

    def test_slot_two_uses_its_own_keys(self):
        self._open(key="hero_image_2")
        self.activity._on_photo_taken({"result_code": True, "data": _photo()})
        wait_for_render(iterations=60)
        self.assertTrue(self.prefs.get_string("hero_custom_2").startswith(TMP + "/hero_2_"))
        self.assertIsNone(self.prefs.get_string("hero_custom"))

    def test_closing_the_camera_changes_nothing(self):
        act = self._open()
        act._on_photo_taken(None)
        act._on_photo_taken({"result_code": False, "data": {}})
        wait_for_render(iterations=60)
        self.assertIsNone(act._import_timer)
        self.assertIsNone(self.prefs.get_string("hero_custom"))
        self.assertEqual(self.changes, [])

    def test_unusable_photo_explains_and_keeps_the_choice(self):
        act = self._open()
        photo = _photo()
        photo["frame"] = b""
        act._on_photo_taken({"result_code": True, "data": photo})
        wait_for_render(iterations=60)
        self.assertIsNotNone(act.popup_modal)
        self.assertTrue(verify_text_on_any_layer("Can't use this photo"))
        self.assertEqual(self.prefs.get_string("hero_image"), "lightningpiggy")
        self.assertEqual(self.changes, [])
        self.assertEqual(act.photo_label.get_text(), "Take a photo")

    def test_leaving_before_the_import_cancels_it(self):
        act = self._open()
        act._on_photo_taken({"result_code": True, "data": _photo()})
        act.onPause(lv.screen_active())
        self.assertIsNone(act._import_timer)
        self.assertEqual(act.photo_label.get_text(), "Take a photo")
        wait_for_render(iterations=60)
        self.assertIsNone(self.prefs.get_string("hero_custom"))


class _FakeCam:
    pass


class TestHeroCameraActivity(_Base):
    """HeroCameraActivity driving a fake camera in place of the board's."""

    FRAME = _frame(240, 240, RED, BLUE)

    def setUp(self):
        super().setUp()
        self._orig_cameras = list(CameraManager._cameras)
        del CameraManager._cameras[:]
        self.inits = []
        self.results = []
        self.activity = None
        self.cam_prefs = None
        self._orig_system_picture = getattr(view, "_snapshot_for_slide", None)

    def tearDown(self):
        if self._orig_system_picture:
            view._snapshot_for_slide = self._orig_system_picture
        if self.activity and self.results == []:
            try:
                from mpos.ui import back_screen
                back_screen()
            except Exception:
                pass
        wait_for_render(iterations=50)
        del CameraManager._cameras[:]
        CameraManager._cameras.extend(self._orig_cameras)
        if self.cam_prefs:
            editor = self.cam_prefs.edit()
            editor.remove_all()
            editor.commit()
        super().tearDown()

    def _add_camera(self, works=True, rotation_degrees=0):
        def init(width, height, colormode):
            self.inits.append((width, height, colormode))
            return _FakeCam() if works else None

        CameraManager.add_camera(CameraManager.Camera(
            lens_facing=CameraManager.CameraCharacteristics.LENS_FACING_BACK,
            name="Fake",
            init=init,
            deinit=lambda cam: None,
            capture=lambda cam, colormode: memoryview(self.FRAME),
            rotation_degrees=rotation_degrees,
        ))

    def _open(self):
        intent = Intent(activity_class=hc.HeroCameraActivity)
        self.activity = hc.HeroCameraActivity()
        self.activity.intent = intent
        self.activity.appFullName = PREFS_NAME
        self.activity._result_callback = self.results.append
        self.activity.onCreate()
        wait_for_render(iterations=50)  # slides in; a few frames captured
        self.cam_prefs = self.activity.prefs
        return self.activity

    def _without_the_system_picture(self):
        """As before MicroPythonOS 0.25.0, or when memory is too low for it."""
        if self._orig_system_picture:
            view._snapshot_for_slide = lambda screen: None

    def test_available_follows_the_cameras(self):
        self.assertFalse(hc.available())
        self._add_camera()
        self.assertTrue(hc.available())

    def test_no_photo_with_a_camera_screen_older_than_0_18(self):
        class OldCameraActivity:
            pass

        self._add_camera()
        orig = hc.CameraActivity
        hc.CameraActivity = OldCameraActivity
        try:
            self.assertFalse(hc.available())
        finally:
            hc.CameraActivity = orig

    def test_shutter_waits_for_a_new_frame_after_a_pause(self):
        # Back from the camera settings, the camera starts again but the
        # last frame went with it: the shutter does nothing until a new one.
        self._add_camera()
        act = self._open()
        act.onPause(lv.screen_active())
        act.onResume(lv.screen_active())
        self.assertTrue(act.cam is not None)
        act.snap_button_click(None)
        self.assertEqual(self.results, [])
        wait_for_render(iterations=50)
        act.snap_button_click(None)
        wait_for_render(iterations=50)
        self.assertEqual(len(self.results), 1)
        self.assertEqual(self.results[0]["data"]["frame"], self.FRAME)

    def test_shutter_ignores_an_empty_frame(self):
        # A camera that hands over an empty buffer: the shutter does nothing
        # rather than closing the camera on a photo that can't be used.
        self._add_camera()
        act = self._open()
        act.current_cam_buffer = memoryview(b"")
        act.snap_button_click(None)
        self.assertEqual(self.results, [])
        self.assertEqual(hc._frozen, [])

    def test_preview_without_qr_scanning(self):
        self._add_camera()
        act = self._open()
        self.assertEqual(self.inits, [(240, 240, True)])
        self.assertTrue(act.qr_button.has_flag(lv.obj.FLAG.HIDDEN))
        self.assertFalse(act.snap_button.has_flag(lv.obj.FLAG.HIDDEN))
        self.assertIsNotNone(act.current_cam_buffer)

    def test_settings_are_kept_apart_from_the_wallet_settings(self):
        self._add_camera()
        act = self._open()
        self.assertEqual(act.prefs.filename, hc.CAMERA_CONFIG)
        self.assertEqual(act.prefs.appname, PREFS_NAME)

    def test_shutter_hands_the_photo_back(self):
        self._add_camera(rotation_degrees=-90)
        act = self._open()
        act.snap_button_click(None)
        wait_for_render(iterations=50)
        self.assertEqual(len(self.results), 1)
        result = self.results[0]
        self.assertTrue(result["result_code"])
        photo = result["data"]
        self.assertEqual(photo["frame"], self.FRAME)
        self.assertTrue(isinstance(photo["frame"], bytes))
        self.assertEqual((photo["width"], photo["height"]), (240, 240))
        self.assertEqual(photo["cf"], lv.COLOR_FORMAT.RGB565)
        # The preview's own rotation: -10 x the camera's degrees.
        self.assertEqual(photo["rotation"], 900)
        self.assertIsNone(act.result)
        # And the picker can use it.
        path = self._import(photo)
        self.assertTrue(hi.load_hero_image(path) is not None)

    def test_one_picture_on_the_closing_screen(self):
        # MicroPythonOS 0.25.0 and later show a picture of the whole closing
        # screen themselves: the photo must not be laid over it.
        self._add_camera()
        act = self._open()
        act.snap_button_click(None)
        self.assertEqual(act.main_screen.get_child_count(), 1)
        self.assertEqual(len(hc._frozen), 0 if hasattr(view, "_snapshot_for_slide") else 1)
        wait_for_render(iterations=80)
        self.assertEqual(hc._frozen, [])

    def test_photo_stays_on_the_closing_screen(self):
        # MicroPythonOS empties the camera screen as it closes and shows it
        # while the picker slides in over it: the photo stays in the
        # preview's place until the screen is deleted.
        self._add_camera(rotation_degrees=-90)
        act = self._open()
        preview = act.image
        where = (preview.get_x(), preview.get_y(), preview.get_width(), preview.get_height(),
                 preview.get_scale(), preview.get_rotation())
        self._without_the_system_picture()
        act.snap_button_click(None)
        self.assertEqual(act.main_screen.get_child_count(), 1)
        frozen = act.main_screen.get_child(0)
        self.assertEqual((frozen.get_x(), frozen.get_y(), frozen.get_width(), frozen.get_height()),
                         where[:4])
        self.assertEqual(len(hc._frozen), 1)
        self.assertTrue(hc._frozen[0][1] is self.results[0]["data"]["frame"])
        wait_for_render(iterations=80)
        self.assertEqual(hc._frozen, [])

    def test_whole_flow_from_the_picker(self):
        # As on the 3.5 inch board: its camera is mounted turned 90 degrees.
        self._add_camera(rotation_degrees=90)
        orig_available = hc.available
        hc.available = lambda: True
        try:
            intent = Intent(activity_class=HeroImageSettingsActivity)
            intent.putExtra("prefs", self.prefs)
            intent.putExtra("setting", {"key": "hero_image"})
            picker = HeroImageSettingsActivity()
            picker.intent = intent
            picker.appFullName = PREFS_NAME
            picker.onCreate()
            wait_for_render(iterations=50)
            picker.photo_btn.send_event(lv.EVENT.CLICKED, None)
            wait_for_render(iterations=50)
            from mpos.ui import view
            cam = view.screen_stack[-1][0]
            self.assertTrue(isinstance(cam, hc.HeroCameraActivity))
            self.cam_prefs = cam.prefs
            cam.snap_button.send_event(lv.EVENT.CLICKED, None)
            wait_for_render(iterations=80)
            self.assertTrue(view.screen_stack[-1][0] is picker)
            self.assertIsNone(cam.cam)
            path = self.prefs.get_string("hero_custom")
            self.assertTrue(path.startswith(TMP + "/hero_"))
            self.assertEqual(self.prefs.get_string("hero_image"), CUSTOM_HERO_VALUE)
            # Turned back the other way: the frame's top (red) on the left.
            # (At this screen's hero size, not W x H.)
            w, h, stride, data = _pixels(path)
            self.assertTrue(_close(_pixel(data, stride, 5, h // 2)[:3], RED))
            self.assertTrue(_close(_pixel(data, stride, w - 5, h // 2)[:3], BLUE))
            self.activity = picker
        finally:
            hc.available = orig_available

    def test_camera_that_fails_to_start(self):
        self._add_camera(works=False)
        act = self._open()
        self.assertTrue(act.snap_button.has_flag(lv.obj.FLAG.HIDDEN))
        self.assertFalse(act.status_label_cont.has_flag(lv.obj.FLAG.HIDDEN))
        self.assertEqual(act.status_label.get_text(), act.STATUS_NO_CAMERA)
        act.snap_button_click(None)
        self.assertEqual(self.results, [])


if __name__ == "__main__":
    unittest.main()
