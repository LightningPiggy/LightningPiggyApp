import gc
import math
import time

import lvgl as lv

from mpos import DisplayMetrics


def zoom_progress(elapsed_ms, duration_ms, hold_ms):
    """How far the zoom is, 0.0 to 1.0. It starts a little faster than it
    ends, so the head is not a dot for long, and reaches 1.0 hold_ms before
    the end and stays there, so the last picture is seen before it goes."""
    grow_ms = duration_ms - hold_ms
    if elapsed_ms >= grow_ms:
        return 1.0
    return max(0.0, elapsed_ms / grow_ms) ** 0.75


def zoom_scales(screen_w, screen_h, opening):
    """(first, last) LVGL scales, 256 = the picture's own size: from a dot
    to the mouth's opening (w, h in picture pixels) covering the screen."""
    last = max(screen_w / opening[0], screen_h / opening[1]) * 256
    return 4.0, last


def zoom_frame(progress, scales, centre, mouth):
    """(scale, x, y) at `progress`. The scale grows by the same factor
    for every step of progress, which looks like a steady approach. (x, y) is the point of the
    picture that sits in the middle of the screen: the head's centre at
    first, gliding to the mouth as the head fills the screen."""
    first, last = scales
    scale = first * math.exp(math.log(last / first) * progress)
    glide = min(1.0, max(0.0, (progress - 0.3) / 0.4))
    glide = glide * glide * (3 - 2 * glide)
    x = centre[0] + (mouth[0] - centre[0]) * glide
    y = centre[1] + (mouth[1] - centre[1]) * glide
    return int(scale), int(x + 0.5), int(y + 0.5)


def sound_needs_pauses():
    """True on firmware where back-to-back screen updates starve the sound
    player, so that the sound stutters. Firmware with mpos.audio.playback_turn
    (MicroPythonOS#449) shares the time between them itself."""
    try:
        import mpos.audio.playback_turn  # noqa: F401
    except ImportError:
        return True
    return False


class HeadZoom:
    """A head that grows from a dot in the middle of the screen until only
    the inside of its mouth shows, then disappears. A tap ends it early."""

    FRAME_MS = 33
    # Frames that take longer than this, SLOW_FRAMES of them in a row,
    # switch off LVGL's smoothing of enlarged pictures, which doubles the
    # time a full-screen frame takes on an ESP32-S3.
    SLOW_FRAME_MS = 120
    SLOW_FRAMES = 2
    # Free time after each frame for the sound player, see sound_needs_pauses.
    # Longer pauses don't help the sound, they only cost frames.
    SOUND_PAUSE_MS = 10
    # How long the last picture waits for a sound that runs late.
    MAX_WAIT_MS = 3000
    # The close-up of the mouth is enlarged this much, smoothly, up front.
    CLOSEUP_ZOOM = 3
    # Free memory left over after the close-up and the unpacked picture. A
    # zoom that would leave less doesn't start: on firmware where a failed
    # LVGL allocation is fatal, running out of memory mid-draw is worse than
    # showing confetti instead.
    SPARE_BYTES = 512 * 1024

    def __init__(self, image_src, picture_size, centre, mouth, opening, closeup, duration, hold=350):
        """
        image_src: LVGL path of the head picture.
        picture_size: (w, h) of that picture, for the memory it needs unpacked.
        centre, mouth: points in that picture, the middle of the head and
            the middle of the mouth's opening.
        opening: (w, h) around `mouth` that shows only the inside of the mouth.
        closeup: (w, h) around `mouth` without any see-through pixels. Once
            it covers the screen, only this part is drawn.
        duration: milliseconds from the dot to the end, as long as the sound.
        hold: the last milliseconds, which show the inside of the mouth.
        """
        self.image_src = image_src
        self.picture_size = picture_size
        self.centre = centre
        self.mouth = mouth
        self.opening = opening
        self.closeup = closeup
        self.duration = duration
        self.hold = hold
        self.is_running = False
        self._box = None
        self._img = None
        self._timer = None
        self._start = 0
        self._last = 0
        self._slow = 0
        self._closeup_dsc = None
        self._closeup_buf = None
        self._in_closeup = False
        self._cover = None
        self._player = None
        self._pauses = False

    def memory_needed(self):
        """Bytes the zoom takes while it runs: the close-up and the picture
        unpacked as ARGB8888."""
        w, h = self.closeup
        z = self.CLOSEUP_ZOOM
        return w * z * h * z * 2 + self.picture_size[0] * self.picture_size[1] * 4

    def start(self):
        """Start the zoom, or start it again from the dot if it is running.
        Returns False, and shows nothing, when there isn't enough memory.

        The pictures are made ready before the clock starts (about a second
        the first time on an ESP32-S3), so a sound started right after this
        call runs in step with the zoom."""
        if self.is_running:
            return self._begin()
        gc.collect()
        if gc.mem_free() < self.memory_needed() + self.SPARE_BYTES:
            print("head zoom: not enough memory")
            return False
        self._screen = (DisplayMetrics.width(), DisplayMetrics.height())
        self._scales = zoom_scales(self._screen[0], self._screen[1], self.opening)
        if not self._make_closeup():
            return False
        return self._begin()

    def _begin(self):
        """Show the first frame and start the clock. If that fails, nothing
        is left behind: an invisible box would swallow the next tap, and the
        next start() would take the zoom for a running one."""
        self.is_running = True
        try:
            if self._box is None:
                self._make_box()
            self._restart()
            if self._timer is None:
                self._timer = lv.timer_create(self._update, self.FRAME_MS, None)
        except Exception as e:
            print(f"head zoom: couldn't start: {e}")
            self.stop()
            return False
        return True

    def _make_box(self):
        # A see-through box over the whole screen: a tap anywhere ends the
        # zoom and doesn't reach the screen below.
        self._box = lv.obj(lv.layer_top())
        self._box.remove_style_all()
        self._box.remove_flag(lv.obj.FLAG.SCROLLABLE)
        self._box.set_size(self._screen[0], self._screen[1])
        self._box.set_pos(0, 0)
        self._box.add_flag(lv.obj.FLAG.CLICKABLE)
        self._box.add_event_cb(self._tapped, lv.EVENT.CLICKED, None)
        self._img = lv.image(self._box)

    def _restart(self):
        self._uncover_screen()
        self._in_closeup = False
        self._img.set_src(self.image_src)
        self._img.set_antialias(True)
        self._slow = 0
        self._player = None
        self._pauses = False
        self._start = self._last = time.ticks_ms()
        self._show(0.0)

    def follow(self, player):
        """Stay until this sound (an AudioManager player) has finished, and
        leave it enough time to play without stuttering."""
        if self.is_running and player is not None:
            self._player = player
            self._pauses = sound_needs_pauses()

    def stop(self):
        """End the zoom now and go back to the normal screen."""
        was_running = self.is_running
        self.is_running = False
        self._player = None
        if self._timer:
            self._timer.delete()
            self._timer = None
        self._uncover_screen()
        if self._box:
            self._box.delete()
            self._box = None
            self._img = None
        # Only after the image is gone: LVGL draws straight from these bytes.
        self._closeup_dsc = None
        self._closeup_buf = None
        if was_running:
            self._forget_picture()

    def _tapped(self, event):
        self.stop()

    def _forget_picture(self):
        """Give back the memory of the unpacked picture, on firmware that
        can (lv.image.cache_drop, MicroPythonOS#430). Elsewhere LVGL keeps
        it until other pictures push it out."""
        drop = getattr(lv.image, "cache_drop", None)
        if drop:
            try:
                drop(self.image_src)
            except Exception as e:
                print(f"head zoom: cache_drop failed: {e}")

    def _cover_screen(self):
        """Once the close-up covers the screen, put a plain sheet over what
        is on the screen below, so LVGL doesn't draw it under every frame (it
        always draws the screen under the top layer, but only from the
        topmost widget that covers it). The widgets themselves stay as they
        are: hiding them would move the focus of a board with buttons, and
        undo what the app hides or shows in the meantime."""
        screen = lv.screen_active()
        cover = self._cover = lv.obj(screen)
        cover.add_flag(lv.obj.FLAG.FLOATING)
        cover.remove_flag(lv.obj.FLAG.SCROLLABLE)
        cover.remove_flag(lv.obj.FLAG.CLICKABLE)
        cover.remove_style_all()
        cover.set_style_bg_opa(lv.OPA.COVER, lv.PART.MAIN)
        cover.set_size(self._screen[0], self._screen[1])
        cover.set_pos(-screen.get_style_space_left(lv.PART.MAIN),
                      -screen.get_style_space_top(lv.PART.MAIN))

    def _uncover_screen(self):
        cover, self._cover = self._cover, None
        if cover:
            try:
                cover.delete()
            except Exception:
                pass  # deleted together with its screen

    def _check_room(self):
        """Raise MemoryError unless there is room to unpack the picture: one
        block for all of it, and two of half that size to work in. Plenty of
        memory can be free in pieces that are all too small. LVGL then tries
        to unpack the picture again for every part of every frame, which
        takes seconds, shows nothing and keeps the sound waiting."""
        size = self.picture_size[0] * self.picture_size[1] * 4 + 256
        [bytearray(n) for n in (size, size // 2, size // 2)]

    def _make_closeup(self):
        """Draw the enlarged mouth into memory. This also unpacks the PNG,
        which LVGL then keeps. Returns False if that fails."""
        zoom = self.CLOSEUP_ZOOM
        w, h = self.closeup[0] * zoom, self.closeup[1] * zoom
        box = None
        ok = False
        try:
            buf = bytearray(w * h * 2)
            self._check_room()
            box = lv.obj(lv.layer_top())
            box.add_flag(lv.obj.FLAG.HIDDEN)
            box.remove_style_all()
            box.remove_flag(lv.obj.FLAG.SCROLLABLE)
            box.set_size(w, h)
            img = lv.image(box)
            img.set_src(self.image_src)
            img.set_pivot(*self.mouth)
            img.set_pos(w // 2 - self.mouth[0], h // 2 - self.mouth[1])
            img.set_scale(256 * zoom)
            dsc = lv.image_dsc_t()
            if lv.snapshot_take_to_buf(box, lv.COLOR_FORMAT.RGB565, dsc, buf, len(buf)) == lv.RESULT.OK:
                # LVGL doesn't report a picture it couldn't unpack, it only
                # leaves it out.
                if any(buf):
                    self._closeup_buf = buf
                    self._closeup_dsc = dsc
                    ok = True
                else:
                    print("head zoom: the picture couldn't be unpacked")
        except Exception as e:
            print(f"head zoom: no close-up: {e}")
        if box:
            box.delete()
        return ok

    def _sound_still_playing(self, elapsed):
        if self._player is None or elapsed >= self.duration + self.MAX_WAIT_MS:
            return False
        try:
            return bool(self._player.is_playing())
        except Exception:
            return False

    def _covers_screen(self, scale):
        return (self.closeup[0] * scale >= self._screen[0] * 256
                and self.closeup[1] * scale >= self._screen[1] * 256)

    def _show(self, progress):
        scale, x, y = zoom_frame(progress, self._scales, self.centre, self.mouth)
        if (not self._in_closeup and (x, y) == tuple(self.mouth)
                and self._covers_screen(scale)):
            self._in_closeup = True
            self._img.set_src(self._closeup_dsc)
            self._cover_screen()
        if self._in_closeup:
            x = self.closeup[0] * self.CLOSEUP_ZOOM // 2
            y = self.closeup[1] * self.CLOSEUP_ZOOM // 2
            scale //= self.CLOSEUP_ZOOM
        self._img.set_pivot(x, y)
        self._img.set_pos(self._screen[0] // 2 - x, self._screen[1] // 2 - y)
        self._img.set_scale(scale)

    def _update(self, timer):
        now = time.ticks_ms()
        elapsed = time.ticks_diff(now, self._start)
        if elapsed >= self.duration:
            if not self._sound_still_playing(elapsed):
                self.stop()
            return
        progress = zoom_progress(elapsed, self.duration, self.hold)
        if time.ticks_diff(now, self._last) > self.SLOW_FRAME_MS:
            self._slow += 1
        else:
            self._slow = 0
        # The last picture stands still, so it can be smooth on any board.
        if progress >= 1.0:
            self._img.set_antialias(True)
        elif self._slow >= self.SLOW_FRAMES:
            self._img.set_antialias(False)
        self._last = now
        self._show(progress)
        if self._pauses:
            # Draw now, to know when the frame is done and the pause starts.
            lv.refr_now(None)
            took = time.ticks_diff(time.ticks_ms(), now)
            self._timer.set_period(max(self.FRAME_MS, took + self.SOUND_PAUSE_MS))
        elif self._timer:
            self._timer.set_period(self.FRAME_MS)
