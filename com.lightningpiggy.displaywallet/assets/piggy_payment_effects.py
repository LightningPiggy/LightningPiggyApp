"""Short, non-interactive overlays. No framebuffer copy or per-frame geometry."""
import struct
import time
import lvgl as lv
from mpos import DisplayMetrics


# Normalised points, measured in hundredths of the drawing area.
_BOLT = ((44,0),(60,9),(43,13),(62,21),(37,31),(49,33),(25,43),
         (56,41),(46,50),(68,57),(43,66),(54,69),(21,82),(39,81),(8,100))
_FORK = ((68,57),(87,61),(77,64),(98,73))
_STAR = ((50,0),(62,35),(100,38),(72,62),(80,100),(50,77),
         (17,96),(28,60),(0,36),(38,37),(50,0))
_TAG = ((0,51),(73,0),(13,68),(100,23),(42,100),(93,78))
_PINK = (0xff3f98, 0x22c1e4, 0xffdc58, 0xa77bff, 0x5b8def)
_PURPLE, _GREEN, _CORE = 0x9b40ff, 0x4caf50, 0xeaf2ff


def _point_format():
    """struct format of one LVGL line point. The ESP32 firmware stores the
    coordinates as floats, the desktop build as 32-bit ints. The wrong one
    gives a line of size 0, without any error."""
    point = lv.point_precise_t()
    point.x = 1
    return "ff" if isinstance(point.x, float) else "ii"


class PaymentEffects:
    timer = None
    duration = 5000
    _timeline_ms = 2200

    def __init__(self):
        self.items = []
        self.buffers = []

    def stop(self):
        if self.timer is not None:
            self.timer.delete()
            self.timer = None
        for obj, x, y, delay, color in self.items:
            obj.delete()
        self.items.clear()
        self.buffers.clear()

    def _line(self, points, width, height, reverse, x, y, color, weight, delay):
        # LVGL borrows the point array. Retain the buffer until after delete().
        fmt = _point_format()
        data = bytearray(len(points) * 8)
        self.buffers.append(data)
        for i, (px, py) in enumerate(points):
            struct.pack_into(fmt, data, i*8, (100-px if reverse else px)*width//100, py*height//100)
        line = lv.line(lv.layer_top())
        self.items.append((line, x, y, delay, color))
        line.remove_flag(lv.obj.FLAG.CLICKABLE | lv.obj.FLAG.SCROLLABLE)
        line.set_points(lv.point_precise_t.__cast__(data), len(points))
        line.set_style_line_width(weight, 0)
        line.set_style_line_rounded(True, 0)
        line.set_style_line_color(lv.color_hex(color), 0)
        line.set_pos(x, y)

    def start(self, mode):
        self.stop()
        self.mode = mode
        w, h = DisplayMetrics.width(), DisplayMetrics.height()
        self.h = h
        unit = max(1, h//220)
        compact = min(w,h) <= 320
        self._last_ms = -1
        self.green = lv.color_hex(_GREEN)
        try:
            if mode == "bubbles":
                for i in range(8 if compact else 14):
                    size = max(12, h*(5 + i*7%10)//100)
                    x = (w-size)*((7+i*37)%100)//100
                    color = (0xb987ff, 0x50e3c2, 0x77ccff, 0xff83c2)[i%4]
                    ring = lv.obj(lv.layer_top())
                    self.items.append((ring, x, size, i*63, color))
                    ring.remove_style_all()
                    ring.remove_flag(lv.obj.FLAG.CLICKABLE | lv.obj.FLAG.SCROLLABLE)
                    ring.set_size(size, size)
                    ring.set_style_radius(lv.RADIUS_CIRCLE, 0)
                    ring.set_style_bg_color(lv.color_hex(color), 0)
                    ring.set_style_border_color(lv.color_hex(color), 0)
                    ring.set_style_border_width(unit+1, 0)
                    shine = lv.obj(ring)
                    shine.remove_style_all()
                    shine.remove_flag(lv.obj.FLAG.CLICKABLE | lv.obj.FLAG.SCROLLABLE)
                    shine.set_size(size//5, size//5)
                    shine.set_pos(size//6, size//6)
                    shine.set_style_radius(lv.RADIUS_CIRCLE, 0)
                    shine.set_style_bg_color(lv.color_white(), 0)
                    shine.set_style_bg_opa(185, 0)
            elif mode == "graffiti":
                for i in range(7 if compact else 12):
                    size = h*(9+i*3%7)//100
                    x = (w-size)*((6+i*37)%100)//100
                    y = (h-size)*((17+i*53)%100)//100
                    self._line(_STAR if i%2 else _TAG, size, size, i%3, x, y,
                               _PINK[i%5], 2*unit+1, i*76)
            else:
                for i, pos in enumerate((6, 74, 39)):
                    for shape in (_BOLT, _FORK):
                        for color, weight in ((_PURPLE, 5*unit+1), (_CORE, unit+1)):
                            self._line(shape, w//5, h, i%2, w*pos//100, 0,
                                       color, weight, i*490)
            self.started = time.ticks_ms()
            self.draw(0)
            self.timer = lv.timer_create(self._tick, 50, None)
        except Exception:
            self.stop()
            raise

    def _tick(self, timer):
        self.draw(time.ticks_diff(time.ticks_ms(), self.started))

    def draw(self, ms):
        if ms >= self.duration:
            self.stop()
            return
        # Scale the whole sequence so the last strike fades near the end.
        ms = ms * self._timeline_ms // self.duration
        lightning = self.mode not in ("graffiti", "bubbles")
        for obj, x, y, delay, color in self.items:
            age = ms-delay
            if age < 0 or (lightning and age >= 1140):
                if not obj.has_flag(lv.obj.FLAG.HIDDEN):
                    obj.add_flag(lv.obj.FLAG.HIDDEN)
                continue
            if obj.has_flag(lv.obj.FLAG.HIDDEN):
                obj.remove_flag(lv.obj.FLAG.HIDDEN)
            if self.mode == "bubbles":
                phase = (age//10 + delay) % 80
                obj.set_pos(x + (abs(phase-40)-20)*y//80,
                            self.h - (self.h+y)*age//(self._timeline_ms-delay))
                obj.set_style_bg_opa(min(62, age//3), 0)
            elif self.mode == "graffiti":
                obj.set_y(y + max(0, 240-age)**2//1200 - age//24)
                obj.set_style_line_opa(min(255, age*3, (self._timeline_ms-ms)//2), 0)
            else:
                # A steady coloured outline and a narrow core. No screen flash.
                if color != _CORE and self._last_ms < delay + 320 <= ms:
                    obj.set_style_line_color(self.green, 0)
                peak = 190 if color != _CORE else 255
                opacity = min(peak, age*2, (1140-age)//3)
                if obj.get_style_line_opa(0) != opacity:
                    obj.set_style_line_opa(opacity, 0)
        self._last_ms = ms
