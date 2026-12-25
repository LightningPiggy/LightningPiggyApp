"""A short-lived balance estimate on the current wallet screen."""
import lvgl as lv
from mpos import FontManager, DisplayMetrics, TaskManager, AppearanceManager, NumberFormat
import currency


class Estimate:
    def __init__(self, app, code):
        self.app = app
        self.code = code
        self.task = None
        self.rate = currency.cached(code)
        self.message = "Getting price..."
        w, h = DisplayMetrics.width(), DisplayMetrics.height()
        small = min(w, h) <= 320
        width = min(w - 16, 440)
        light = AppearanceManager.is_light_mode()
        ink, accent, bg = (0x24172A, 0xAE1750, 0xFFFFFF) if light else (0xFFFFFF, 0xFF82AF, 0x19121E)
        shade = self.shade = lv.obj(app.main_screen)
        shade.remove_style_all()
        shade.set_size(w, h)
        shade.remove_flag(lv.obj.FLAG.SCROLLABLE)
        shade.set_style_bg_color(lv.color_black(), 0)
        shade.set_style_bg_opa(168, 0)
        shade.add_event_cb(self.close, lv.EVENT.CLICKED, None)
        panel = self.panel = lv.obj(shade)
        panel.set_size(width, min(h - 12, 132 if small else 192))
        panel.center()
        panel.remove_flag(lv.obj.FLAG.SCROLLABLE)
        panel.set_style_pad_all(0, 0)
        panel.set_style_bg_opa(lv.OPA.COVER, 0)
        panel.set_style_bg_color(lv.color_hex(bg), 0)
        panel.set_style_border_color(lv.color_hex(accent), 0)
        panel.set_style_radius(14, 0)
        panel.add_event_cb(self.close, lv.EVENT.CLICKED, None)

        def label(y, size, color, value):
            text = lv.label(panel)
            text.set_style_text_font(FontManager.getFont(size=size), 0)
            text.set_style_text_color(lv.color_hex(color), 0)
            text.set_text(value)
            text.set_width(width - 18)
            text.set_long_mode(lv.label.LONG_MODE.SCROLL_CIRCULAR)
            text.set_style_text_align(lv.TEXT_ALIGN.CENTER, 0)
            text.align(lv.ALIGN.CENTER, 0, y)
            return text

        gap = 35 if small else 52
        self.sats = label(-gap, 16 if small else 24, ink, "")
        self.amount = label(0, 22 if small else 34, accent, "")
        label(gap, 12 if small else 18, ink, "CoinGecko estimate  ·  Tap to close")
        self.refresh()
        self.timer = lv.timer_create(self.close, 15000, None)
        if self.rate is None:
            self.task = TaskManager.create_task(self._load())

    def refresh(self):
        amount = getattr(self.app, "_last_balance", None)
        if self.app._other_wallet_key is not None and amount is not None:
            other = self.app._other_balance
            amount = None if other is None else amount + other
        if amount is not None:
            amount = int(round(amount))
        self.sats.set_text("Balance pending" if amount is None else NumberFormat.format_number(amount) + " sats")
        text = self.message
        if self.rate is not None:
            text = "Waiting for balance" if amount is None else currency.estimate(amount, self.code, self.rate)
        self.amount.set_text(text)

    async def _load(self):
        try:
            self.rate = await TaskManager.wait_for(currency.fetch(self.code), 10)
        except Exception:
            self.message = "Price unavailable"
        finally:
            self.task = None
        if self.app._estimate is self:
            self.refresh()

    def close(self, event=None):
        if self.app._estimate is self:
            self.app._estimate = None
            self.timer.delete()
            if self.task:
                self.task.cancel()
            if lv.obj.is_valid(self.shade):
                self.shade.delete()
