# piggy_hero_camera.py: take a photo with the board's camera for a wallet's
# hero.
#
# HeroCameraActivity is MicroPythonOS's camera screen (CameraActivity) with
# its shutter button handing the frame back to the caller (setResult) instead
# of saving a .raw file, and without QR scanning. piggy_hero_import then turns
# the frame into the hero. Named with a piggy_ prefix because MicroPythonOS
# apps share one module namespace.

from piggy_i18n import message, tr
import lvgl as lv

try:
    from mpos import CameraActivity, CameraManager, SharedPreferences
    from mpos.ui.camera_settings import CameraSettingsActivity
except ImportError:
    # An older MicroPythonOS without the camera screen: no photo option.
    CameraActivity = None
    CameraManager = None

# The camera settings of this screen (resolution, brightness, flip...) are
# kept in a file of their own beside the app's config.json: CameraActivity
# would otherwise keep them in config.json itself, among the wallet settings.
CAMERA_CONFIG = "config_hero_camera.json"

MSG_NO_MEMORY = message("There isn't enough free memory to keep a photo this size. "
                 "Pick a lower resolution in the camera settings and try again.")

# The photos shown frozen on closing camera screens (see _freeze), with the
# image descriptors LVGL draws them from: kept until the screen is deleted.
_frozen = []


def available():
    """True if this MicroPythonOS has the camera screen and the board has a
    camera."""
    # Before MicroPythonOS 0.18.0 the camera screen set up its settings
    # without _get_camera_defaults, which load_settings_cached below needs.
    if CameraActivity is None or not hasattr(CameraActivity, "_get_camera_defaults"):
        return False
    try:
        return bool(CameraManager.get_cameras())
    except Exception:
        return False


class HeroCameraActivity(CameraActivity if CameraActivity is not None else object):
    """The camera preview with one button that takes the photo. The result
    data is {"frame", "width", "height", "cf", "rotation"}: the pixels
    (bytes), their size and LVGL colour format, and the rotation (in tenths
    of a degree, as LVGL takes it) that the preview applies to show them the
    right way up."""

    def onResume(self, screen):
        super().onResume(screen)
        # A photo, not a QR code: no QR scanning button.
        self.qr_button.add_flag(lv.obj.FLAG.HIDDEN)
        if not self.cam:
            self.snap_button.add_flag(lv.obj.FLAG.HIDDEN)
            self.status_label.set_text(self.STATUS_NO_CAMERA)
            self.status_label_cont.remove_flag(lv.obj.FLAG.HIDDEN)

    def onPause(self, screen):
        super().onPause(screen)
        # The camera has been let go of, and with it the last frame: the
        # shutter waits for a new one (back from the camera settings, say).
        self.current_cam_buffer = None

    def load_settings_cached(self):
        if not self.prefs:
            self.prefs = SharedPreferences(
                self.appFullName,
                filename=CAMERA_CONFIG,
                defaults=self._get_camera_defaults(CameraSettingsActivity.NORMAL_DEFAULTS),
            )
        super().load_settings_cached()

    def snap_button_click(self, e):
        frame = self.current_cam_buffer
        dsc = self.image_dsc
        if frame is None or len(frame) == 0 or dsc is None or not self.cam:
            return
        try:
            # The camera reuses its buffer for the next frame: keep a copy.
            frame = bytes(frame)
        except MemoryError:
            self.status_label.set_text(tr(MSG_NO_MEMORY))
            self.status_label_cont.remove_flag(lv.obj.FLAG.HIDDEN)
            return
        rotation = -10 * CameraManager.get_cameras()[0].get_rotation_degrees()
        preview = self.image
        where = (preview.get_x(), preview.get_y(), preview.get_width(), preview.get_height(),
                 preview.get_scale(), preview.get_rotation())
        header = dsc.header
        self.setResult(True, {
            "frame": frame,
            "width": self.width,
            "height": self.height,
            "cf": int(header.cf),
            "rotation": rotation,
        })
        self.finish()
        # finish() has handed the photo over: don't hold on to its memory.
        self.result = None
        self._freeze(frame, int(header.cf), int(header.stride), where)

    def _freeze(self, frame, cf, stride, where):
        """Show the photo where the preview was. MicroPythonOS empties a
        closing screen and then keeps it on show while the screen below
        slides in over it: without this, the preview would flash to an
        empty screen. From 0.25.0 on it leaves a picture of the whole screen
        there itself, unless memory is too low for one."""
        try:
            if self.main_screen.get_child_count():
                return
            image = lv.image(self.main_screen)
        except lv.LvReferenceError:
            # The screen is already gone: nothing to show the photo on.
            return
        dsc = lv.image_dsc_t({
            "header": {
                "magic": lv.IMAGE_HEADER_MAGIC,
                "cf": cf,
                "w": self.width,
                "h": self.height,
                "stride": stride,
            },
            "data_size": len(frame),
            "data": frame,
        })
        item = (dsc, frame)
        _frozen.append(item)
        x, y, w, h, scale, rotation = where
        image.add_event_cb(lambda e: _frozen.remove(item) if item in _frozen else None,
                           lv.EVENT.DELETE, None)
        image.set_src(dsc)
        image.set_size(w, h)
        image.set_pos(x, y)
        image.set_scale(scale)
        image.set_rotation(rotation)
