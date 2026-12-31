"""Wallet designs. Each card shares the same controls and light/dark appearance."""

import lvgl as lv
from mpos import Activity, DisplayMetrics, AppearanceManager, FontManager, NumberFormat, add_focus_border

# Page, panel, text, secondary, divider, accent, card, card text, digits, credit, debit.
THEMES = {
    "classic": (
        (
            0xFFFAF3,
            0xFFFFFF,
            0x322039,
            0x74566B,
            0xF4E9E3,
            0xC61D58,
            0x563045,
            0xFFF5DC,
            0xFFDF75,
            0x007658,
            0xC1294D,
        ),
        (
            0x000000,
            0x000000,
            0xFFF4EC,
            0xD7BDC8,
            0x473340,
            0xFF83A0,
            0x563045,
            0xFFF5DC,
            0xFFDF75,
            0x68E4C3,
            0xFF95A8,
        ),
    ),
    "clock": (
        (
            0xFCF8FC,
            0xFFFFFF,
            0x21172A,
            0x675673,
            0xEDE7EF,
            0xBF0059,
            0xFFE9F2,
            0x3B1832,
            0xCB0053,
            0x008269,
            0xBE3050,
        ),
        (
            0x000000,
            0x000000,
            0xFFF9FF,
            0xB1BEC8,
            0x22272E,
            0xFF388A,
            0x200912,
            0xFFDCEB,
            0xFF388A,
            0x64EFC7,
            0xFF95BE,
        ),
    ),
    "mobile": (
        (
            0xF5F5F5,
            0xFFFFFF,
            0x15171A,
            0x52616E,
            0xDDE1E3,
            0xEC008C,
            0x7A30F3,
            0xFFFFFF,
            0xFFFFFF,
            0x2E7D32,
            0xBD3441,
        ),
        (
            0x000000,
            0x000000,
            0xF5F6F7,
            0xA0ABB8,
            0x2A2E34,
            0xFF60B4,
            0x7A30F3,
            0xFFFFFF,
            0xFFFFFF,
            0x66BB6A,
            0xFF818A,
        ),
    ),
}


from card_catalog import MOBILE_CARDS

RIDES = (("Seaside Sunset", "skateboard"), ("Starlight City", "electric-car"))
for _, key in RIDES:
    THEMES[key] = THEMES["classic"]

# Extra cards share the same page, settings, and controls as Piggy.
# The build script bakes each gradient and illustration into one indexed PNG.
for _, key in MOBILE_CARDS:
    THEMES[key] = THEMES["mobile"]


DEFAULT_DESIGN = "classic"


def selected_design(prefs, suffix):
    key = prefs.get_string("wallet_style" + suffix, DEFAULT_DESIGN)
    return key if key in THEMES else DEFAULT_DESIGN


def options():
    return [("Meadow Ride", DEFAULT_DESIGN), ("Clock", "clock"),
            ("Piggy", "mobile")] + list(RIDES) + list(MOBILE_CARDS)


def palette(style):
    return THEMES[style][0 if AppearanceManager.is_light_mode() else 1]


def style_settings(screen, settings, style):
    if style not in THEMES:
        return
    page, panel, text, muted, line, accent = palette(style)[:6]
    screen.set_style_bg_color(lv.color_hex(page), 0)
    for row in settings:
        box = row.get("cont")
        if box is not None and lv.obj.is_valid(box):
            box.set_style_bg_color(lv.color_hex(panel), 0)
            box.set_style_border_color(lv.color_hex(line), 0)
            box.set_style_text_color(lv.color_hex(text), 0)
            color = accent if row.get("key") in ("wallet_style", "theme_override") else muted
            row["value_label"].set_style_text_color(lv.color_hex(color), 0)


def target_sats(raw):
    raw = (raw or "").strip()
    if not raw or len(raw) > 16 or any(c < "0" or c > "9" for c in raw):
        return 0
    return int(raw)


def _box(parent, x, y, w, h, color, radius=0):
    obj = lv.obj(parent)
    obj.remove_style_all()
    obj.set_pos(x, y)
    obj.set_size(w, h)
    obj.set_style_bg_color(lv.color_hex(color), 0)
    obj.set_style_bg_opa(lv.OPA.COVER, 0)
    obj.set_style_radius(radius, 0)
    obj.remove_flag(lv.obj.FLAG.SCROLLABLE | lv.obj.FLAG.CLICKABLE)
    return obj


def _label(parent, text, x, y, w, h, font, color, right=False):
    obj = lv.label(parent)
    obj.set_text(text)
    obj.set_long_mode(lv.label.LONG_MODE.DOTS)
    obj.set_style_text_font(font, 0)
    obj.set_style_text_color(lv.color_hex(color), 0)
    obj.set_size(max(1, w), font.get_line_height())
    obj.set_pos(x, y + (h - font.get_line_height()) // 2)
    if right:
        obj.set_style_text_align(lv.TEXT_ALIGN.RIGHT, 0)
    return obj


def _width(text, font):
    p = lv.point_t()
    lv.text_get_size(p, text, font, 0, 0, 32767, lv.TEXT_FLAG.NONE)
    return p.x


def _wallet_names(prefs, slots=(1, 2)):
    from wallet_cache import slot_suffix
    names = []
    for number in slots:
        suffix = slot_suffix(number)
        name = (prefs.get_string("hero_name" + suffix) or "").replace("\n", " ").replace("\r", " ").strip()
        fallback = "On-chain" if prefs.get_string("wallet_type" + suffix) == "onchain" else "Lightning"
        names.append(name or fallback)
    return [str(slots[i]) + " · " + name if names.count(name) > 1 else name for i, name in enumerate(names)]


def _pointer_position():
    device = lv.indev_active()
    if device and device.get_type() == lv.INDEV_TYPE.POINTER:
        point = lv.point_t()
        device.get_point(point)
        return point.x, point.y
    return None


def _wallet_swipe(start, end, width, edge):
    # The OS owns the left and top edges. Leave the opposite edge free too.
    x, y = start
    dx, dy = end[0] - x, end[1] - y
    if x < edge or x >= width - edge or y < edge:
        return 0
    if abs(dx) < max(28, width // 10) or abs(dx) < 2 * abs(dy):
        return 0
    return 1 if dx < 0 else -1


def design_name(prefs, suffix):
    current = selected_design(prefs, suffix)
    return next(label for label, key in options() if key == current)


def art_path(base, style, small):
    name = style + ("-compact" if small else "")
    # Ride illustrations keep their own dusk gradient in either appearance.
    if style == "clock" and not AppearanceManager.is_light_mode():
        name += "-dark"
    return base + "res/themes/" + name + ".png"


class DesignPicker(Activity):
    """Bound the number of decoded thumbnails, even for large catalogues."""

    def onCreate(self):
        extras = self.getIntent().extras
        self.setting = extras["setting"]
        self.prefs = extras["prefs"]
        self.choices = options()
        self.selected = selected_design(self.prefs, self.setting["suffix"])
        index = [key for _, key in self.choices].index(self.selected)
        w, h = DisplayMetrics.width(), DisplayMetrics.height()
        small = min(w, h) <= 320
        gap, bar = (5, 38) if small else (12, 58)
        self.cols = 1 if w < 300 else (2 if small else 3)
        rows = 1 if h < 215 else 2
        if len(self.choices) == 1:
            self.cols = rows = 1
        self.limit = rows * self.cols
        self.pages = (len(self.choices) + self.limit - 1) // self.limit
        self.page = index // self.limit
        self.gap = gap
        self.width = (w - gap) // self.cols - gap
        self.height = (h - bar * 2 - gap) // rows - gap
        self.font = FontManager.getFont(size=14 if small else 22)
        self.counter_font = FontManager.getFont(size=12) if w < 300 else self.font
        bg, self.panel, self.ink, _, self.line, self.accent = palette(self.selected)[:6]
        screen = lv.obj()
        screen.remove_style_all()
        screen.set_style_bg_color(lv.color_hex(bg), 0)
        screen.set_style_bg_opa(lv.OPA.COVER, 0)
        screen.remove_flag(lv.obj.FLAG.SCROLLABLE)
        self.grid = _box(screen, 0, bar, w, h - 2 * bar, bg)
        self._swipe_start = None
        self._bind_preview(self.grid)
        self._button(screen, lv.SYMBOL.LEFT, gap, 0, bar, bar, lambda e: self.finish())
        title = _label(screen, self.setting["title"], bar + gap, 0, w - 2 * (bar + gap), bar, self.font, self.ink)
        title.set_style_text_align(lv.TEXT_ALIGN.CENTER, 0)
        if self.pages > 1:
            self.previous = self._button(screen, lv.SYMBOL.LEFT, gap, h-bar, bar+gap, bar, lambda e: self._turn(-1))
            self.next_page = self._button(screen, lv.SYMBOL.RIGHT, w//2-bar, h-bar, bar+gap, bar, lambda e: self._turn(1))
            self.counter = _label(screen, "", bar+2*gap, h-bar, w//2-2*bar-2*gap, bar, self.counter_font, self.ink)
            self.counter.set_style_text_align(lv.TEXT_ALIGN.CENTER, 0)
        self.save = self._button(screen, "Save", w*3//5, h-bar, w-w*3//5-gap, bar-gap, self.save_input, True)
        self.setContentView(screen)
        self._show()

    def _button(self, parent, text, x, y, w, h, callback, primary=False):
        box = _box(parent, x, y, w, h, self.accent if primary else self.panel, h//3)
        label = _label(box, text, 0, 0, w, h, self.font, palette(self.selected)[0] if primary else self.ink)
        label.set_style_text_align(lv.TEXT_ALIGN.CENTER, 0)
        self._bind(box, callback)
        return box

    def _bind(self, box, callback):
        box.add_flag(lv.obj.FLAG.CLICKABLE)
        box.add_event_cb(callback, lv.EVENT.CLICKED, None)
        add_focus_border(box)

    def _bind_preview(self, box, key=None):
        # Keep the press on its starting card even when crossing other cards.
        box.add_flag(lv.obj.FLAG.CLICKABLE | lv.obj.FLAG.PRESS_LOCK)
        box.add_event_cb(self._preview_press, lv.EVENT.PRESSED, None)
        box.add_event_cb(lambda e: self._preview_click(key), lv.EVENT.CLICKED, None)

    def _preview_press(self, event):
        self._swipe_start = _pointer_position()

    def _preview_click(self, key):
        # LVGL also sends CLICKED after a drag on a non-scrolling widget.
        start, end = self._swipe_start, _pointer_position()
        self._swipe_start = None
        if start is not None and end is not None:
            step = _wallet_swipe(start, end, self.grid.get_width(), AppearanceManager.NOTIFICATION_BAR_HEIGHT)
            if step and self.pages > 1:
                self._turn(step)
                return
            if max(abs(end[i] - start[i]) for i in (0, 1)) >= 10:
                return
        if key is not None:
            self._select(key)

    def _turn(self, step):
        self.page = (self.page + step) % self.pages
        self._show()

    def _show(self):
        self.grid.clean()
        self.tiles = []
        if self.pages > 1:
            self.counter.set_text("%d/%d" % (self.page + 1, self.pages))
        gap, w, h = self.gap, self.width, self.height
        start = self.page * self.limit
        for n, (label, key) in enumerate(self.choices[start:start+self.limit]):
            x, y = gap + n % self.cols * (w + gap), gap + n // self.cols * (h + gap)
            tile = _box(self.grid, x, y, w, h, self.panel, gap + 3)
            tile.set_style_clip_corner(True, 0)
            tile.set_style_border_post(True, 0)
            tile.set_style_border_width(2, 0)
            caption = self.font.get_line_height() + gap
            frame = _box(tile, 1, 1, w-6, h-caption-5, palette(key)[6], gap)
            frame.set_style_clip_corner(True, 0)
            art = lv.image(frame)
            art.set_src(art_path(self.setting["base"], key, w < 300 and w < 3 * (h-caption)))
            art.update_layout()
            art.set_scale_x((w-6)*256 // max(1, art.get_width()))
            art.set_scale_y((h-caption-5)*256 // max(1, art.get_height()))
            art.center()
            title = _label(tile, label, 0, h-caption-4, w-4, caption, self.font, self.ink)
            title.set_style_text_align(lv.TEXT_ALIGN.CENTER, 0)
            self._bind_preview(tile, key)
            add_focus_border(tile)
            self.tiles.append((key, tile, title, label))
        self._select(self.selected)

    def _select(self, key):
        self.selected = key
        for value, tile, title, label in self.tiles:
            active = key == value
            tile.set_style_border_color(lv.color_hex(self.accent if active else self.line), 0)
            title.set_text((lv.SYMBOL.OK + " " if active else "") + label)
            title.set_style_text_color(lv.color_hex(self.accent if active else self.ink), 0)

    def save_input(self, event=None):
        editor = self.prefs.edit()
        editor.put_string(self.setting["key"], self.selected)
        editor.commit()
        self.finish()


class Dashboard:
    """One view for all styles. DisplayWallet owns the QR, status and wallet data."""

    def __init__(self, app, style, suffix, slots):
        self.app = app
        self.design = style
        self.colors = palette(style)
        page, panel, text, muted, _, accent, card, ink, digits = self.colors[:9]
        display = lv.display_get_default()
        w, h = display.get_horizontal_resolution(), display.get_vertical_resolution()
        self.compact = small = w < 600 or h < 360
        self.pad = p = max(6, min(w // 36, h // 20))
        r = max(6, p * 3 // 4)
        head = max(38, h * 13 // 100)
        tall = min(h * 40 // 100, w * 33 // 100)
        side = min(tall + p // 2, w * 29 // 100)
        wide = w - 3 * p - side
        self.root = root = _box(app.main_screen, 0, 0, w, h, page)
        root.add_flag(lv.obj.FLAG.CLICKABLE)
        root.move_to_index(app.welcome_container.get_index())
        body = FontManager.getFont(size=14 if small else 20)
        fine = FontManager.getFont(size=12 if small else 16)
        prefs = app.prefs
        title = prefs.get_string("hero_name" + suffix) or "Lightning Piggy"
        self.picker = None
        self.slots = slots
        active = int(suffix[1:]) if suffix else 1
        self.slot = self.slots.index(active) if active in self.slots else 0
        self._point = _pointer_position
        self.start = None
        self.dragged = False
        title_font = FontManager.getFont(size=16 if small else 24)
        left = 2 * p + 24
        button_size = min(head - 6, 48)
        wifi_w = _width(lv.SYMBOL.WIFI, title_font)
        wifi_x = w - p - button_size - max(12, p) - wifi_w
        limit = wifi_x - left - p
        if len(self.slots) > 1 and active in self.slots and not app._is_screen_locked():
            names = _wallet_names(prefs, self.slots)
            picker = self.picker = lv.dropdown(root)
            picker.set_options("\n".join(names))
            picker.set_selected(self.slot)
            picker.set_width(min(limit, _width(names[self.slot], title_font) + (28 if small else 44)))
            picker.set_style_pad_all(4, 0)
            picker.set_style_border_width(0, 0)
            picker.set_style_bg_opa(lv.OPA.TRANSP, 0)
            picker.set_style_text_font(title_font, 0)
            picker.set_style_text_color(lv.color_hex(text), 0)
            picker.align(lv.ALIGN.TOP_LEFT, left - 4, (head - title_font.get_line_height() - 8) // 2)
            menu = picker.get_list()
            menu.set_style_text_font(body, 0)
            menu.set_width(min(limit, max(120, max(_width(n, body) for n in names) + 36)))
            menu.set_style_pad_row(max(12, head // 3), 0)
            menu.set_style_bg_color(lv.color_hex(panel), 0)
            menu.set_style_text_color(lv.color_hex(text), 0)
            for state in (lv.STATE.CHECKED, lv.STATE.PRESSED):
                menu.set_style_bg_color(lv.color_hex(accent), lv.PART.SELECTED | state)
                menu.set_style_text_color(lv.color_hex(page), lv.PART.SELECTED | state)
            picker.add_event_cb(self._pick, lv.EVENT.VALUE_CHANGED, None)
            picker.add_event_cb(app._on_screen_contact, lv.EVENT.PRESSED, None)
            add_focus_border(picker)
        else:
            _label(root, title, left, 0, limit, head, title_font, text)
        self.wifi = _label(root, lv.SYMBOL.WIFI, wifi_x, 0, wifi_w, head, title_font, text)
        gear = _box(
            root,
            w - p - button_size,
            (head - button_size) // 2,
            button_size,
            button_size,
            text if AppearanceManager.is_light_mode() else page,
            button_size,
        )
        self._icon(gear, "settings", button_size * 2 // 3, 0xFFFFFF)
        self._action(gear, app.settings_button_tap)
        gear.set_ext_click_area(10)

        hero = _box(root, p, head, wide, tall, card, r)
        hero.set_style_clip_corner(True, 0)
        self._action(hero, self._tap)
        hero.add_flag(lv.obj.FLAG.PRESS_LOCK)
        hero.add_event_cb(self._press, lv.EVENT.PRESSED, None)
        hero.add_event_cb(self._release, lv.EVENT.RELEASED, None)
        self.art = art = lv.image(hero)
        art.set_src(art_path(app.ICON_PATH, style, small))
        art.update_layout()
        aw, ah = max(1, art.get_width()), max(1, art.get_height())
        art.set_scale_x((wide * 256 + aw - 1) // aw)
        art.set_scale_y((tall * 256 + ah - 1) // ah)
        art.center()
        self.available = wide * (60 if small else 53) // 100
        self.full_width = wide - 2 * p
        self.target = target_sats(prefs.get_string("savings_target" + suffix))
        self.top = tall // 5
        self.height = tall * (47 if self.target else 67) // 100
        _label(
            hero, "BALANCE" if w < 300 else "TOTAL BALANCE", p, p // 3, self.available, self.top, fine, ink
        )
        self.number = _label(hero, "", p, 0, self.available, tall, body, digits)
        self.unit = _label(hero, "", p, 0, self.available, tall, body, digits)
        self.fonts = []
        filename = "piggy-seven" if style == "clock" else "montserrat-digits"
        try:
            for size in (32, 24) if small else (min(84, tall * 34 // 100), 48, 34):
                self.fonts.append(
                    FontManager.getFont(size=size, ttf=app.ICON_PATH + "res/fonts/" + filename + ".ttf")
                )
        except (OSError, ValueError):
            pass
        self.normal_fonts = [FontManager.getFont(size=n) for n in (28, 20, 16, 12)]
        self.unit_font = fine if small else body
        if self.target:
            bh = max(4, tall // 22)
            by = tall - bh - max(5, p * 2 // 3)
            name = prefs.get_string("savings_name" + suffix) or "Goal"
            caption = name if small else name + "  ·  " + NumberFormat.format_number(self.target) + " sats"
            length = _width("100%", fine) + 4
            _label(hero, caption, p, by - self.top, self.available - length, self.top, fine, ink)
            self.percent = _label(
                hero, "", p + self.available - length, by - self.top, length, self.top, fine, ink, True
            )
            track = _box(hero, p, by, self.available, bh, ink, bh)
            track.set_style_bg_opa(50, 0)
            self.fill = _box(track, 0, 0, 1, bh, 0xFFDF54 if style == "mobile" else digits, bh)

        receive = _box(root, w - p - side, head, side, tall, page)
        self._action(receive, app.qr_clicked_cb)
        label_h = fine.get_line_height() + p // 3
        self.receive = _label(receive, "", 0, tall - label_h, side, label_h, fine, accent)
        self.receive.set_style_text_align(lv.TEXT_ALIGN.CENTER, 0)
        # Keep the encoded square and its full quiet zone intact. Round only
        # the extra white surround, behind the existing clickable QR widget.
        pad = 3 if small else 6
        outer = min(side, tall - label_h - 2)
        left = w - p - (side + outer) // 2
        self.qr_back = _box(root, left, head, outer, outer, 0xFFFFFF, pad * 3)
        self.qr_size = outer - 2 * pad
        self.qr_pos = (left + pad, head + pad)
        self.marker_pos = (p, head // 2)
        start = head + tall
        caption_h = max(22, h * 9 // 100)
        _label(root, "Recent activity", p, start, w - 2 * p, caption_h, fine, text)
        icon_size = fine.get_line_height()
        self.more = self._icon(root, "chevron-down", icon_size, muted)
        self.more.align(lv.ALIGN.TOP_LEFT, w - p - (48 + icon_size) // 2, start + (caption_h - 48) // 2)
        self.more.add_flag(lv.obj.FLAG.HIDDEN)
        self.count = _label(root, "", w // 2, start, w // 2 - p - icon_size - 4, caption_h, fine, muted, True)
        self.row_h = (h - start - caption_h - p // 2) // 3
        self.list_w = w - 2 * p
        self.history = _box(root, p, start + caption_h, self.list_w, 3 * self.row_h, page)
        self.history.add_flag(lv.obj.FLAG.SCROLLABLE)
        self.history.set_scroll_dir(lv.DIR.VER)
        self.history.set_style_bg_color(lv.color_hex(accent), lv.PART.SCROLLBAR)
        self._action(self.history, app.payments_label_clicked)

    def show_receive(self, available):
        self.receive.set_text("Receive" if available else "No QR")
        if available:
            self.qr_back.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self.qr_back.add_flag(lv.obj.FLAG.HIDDEN)

    def set_online(self, online):
        if online:
            self.wifi.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self.wifi.add_flag(lv.obj.FLAG.HIDDEN)

    def _icon(self, parent, name, size, color):
        icon = lv.image(parent)
        icon.set_src(self.app.ICON_PATH + "res/themes/" + name + ".png")
        icon.set_scale(size * 256 // 48)
        icon.set_style_image_recolor(lv.color_hex(color), 0)
        icon.set_style_image_recolor_opa(lv.OPA.COVER, 0)
        icon.center()
        return icon

    def _action(self, button, callback):
        button.add_flag(lv.obj.FLAG.CLICKABLE)
        button.add_event_cb(callback, lv.EVENT.CLICKED, None)
        button.add_event_cb(self.app._on_screen_contact, lv.EVENT.PRESSED, None)
        button.set_ext_click_area(5)
        add_focus_border(button)

    def _choose(self, slot):
        if self.picker is None or self.app._is_screen_locked():
            return
        if slot == self.slot or not 0 <= slot < len(self.slots):
            return
        if self.app.prefs.get_string("active_wallet_slot", "1") == str(self.slots[self.slot]):
            self.app._select_wallet(self.slots[slot])

    def _pick(self, event):
        self._choose(self.picker.get_selected())

    def _press(self, event):
        self.start = self._point()
        self.dragged = False

    def _release(self, event):
        start, end = self.start, self._point()
        self.start = None
        if start is None or end is None:
            return
        self.dragged = max(abs(end[i] - start[i]) for i in (0, 1)) >= 10
        direction = _wallet_swipe(
            start, end, self.root.get_width(), AppearanceManager.NOTIFICATION_BAR_HEIGHT
        )
        if direction and self.picker is not None:
            self._choose((self.slot + direction) % len(self.slots))

    def _tap(self, event):
        if not self.dragged:
            self.app.balance_label_clicked_cb(event)

    def balance(self, value, unit, sats):
        # Use the same formatted value as Original. Never truncate a balance.
        numeric = all(c in "0123456789.,- \u00a0\u202f" for c in value)
        fonts = self.fonts + self.normal_fonts if numeric else self.normal_fonts
        for limit in (self.available, self.full_width):
            for font in fonts:
                uf = self.unit_font if font.get_line_height() >= self.unit_font.get_line_height() else font
                nw = _width(value, font) + 2
                uw = _width(unit, uf) + 2
                if nw + uw <= limit and font.get_line_height() <= self.height:
                    break
            else:
                continue
            break
        if nw + uw > self.available:
            self.art.add_flag(lv.obj.FLAG.HIDDEN)
        else:
            self.art.remove_flag(lv.obj.FLAG.HIDDEN)
        y = self.top + (self.height - font.get_line_height()) // 2
        self.number.set_style_text_font(font, 0)
        self.number.set_pos(self.pad, y)
        # On very narrow portrait screens keep every digit reachable.
        if nw + uw > self.full_width:
            self.number.set_long_mode(lv.label.LONG_MODE.SCROLL_CIRCULAR)
            nw = max(1, self.full_width - uw)
        else:
            self.number.set_long_mode(lv.label.LONG_MODE.CLIP)
        self.number.set_size(nw, font.get_line_height())
        self.number.set_text(value)
        self.unit.set_style_text_font(uf, 0)
        self.unit.set_pos(self.pad + nw, y + (font.get_line_height() - uf.get_line_height()) * 4 // 5)
        self.unit.set_size(uw, uf.get_line_height())
        self.unit.set_text(unit)
        if self.target:
            # Progress always belongs to this slot, even in combined balance mode.
            amount = max(0, int(sats or 0))
            pct = 100 if amount >= self.target else min(99, (amount * 100 + self.target // 2) // self.target)
            self.percent.set_text(str(pct) + "%" if sats is not None else "")
            self.fill.set_width(self.available * pct // 100)

    def activity(self, message, payments):
        # A balance poll can repeat the same transaction list. Preserve the
        # scroll position and avoid allocating replacement widgets in that case.
        key = (message, self.app.payments_label_current_font, self.app._payments_to_show())
        if key == getattr(self, "_last_activity", None):
            return
        self._last_activity = key
        self.history.clean()
        self.history.scroll_to_y(0, False)
        self.count.set_text("")
        self.more.add_flag(lv.obj.FLAG.HIDDEN)
        p, w, h = self.pad, self.list_w, self.row_h
        text, muted = self.colors[2:4]
        font = self.app.payments_label_fonts[self.app.payments_label_current_font]
        if self.compact and self.list_w < 260 and font.get_line_height() > 15:
            font = FontManager.getFont(size=12, emoji=True)
        elif font.get_line_height() > h - 2:
            font = FontManager.getFont(size=max(10, h - 6), emoji=True)
        if not payments:
            status = _label(self.history, message.strip(), 0, 0, w, h, font, muted)
            status.set_height(lv.SIZE_CONTENT)
            status.set_long_mode(lv.label.LONG_MODE.WRAP)
            return
        total = min(len(payments), key[2])
        self.count.set_text(str(total))
        if total > 3:
            self.more.remove_flag(lv.obj.FLAG.HIDDEN)
        for i in range(total):
            item = payments.get(i)
            amount = NumberFormat.format_number(int(item.amount_sats))
            if item.use_symbol:
                amount = "₿" + amount
            else:
                amount += " sat" if item.amount_sats == 1 else " sats"
            if item.amount_sats > 0:
                amount = "+" + amount
            color = self.colors[9 if item.amount_sats >= 0 else 10]
            af = font
            if _width(amount, af) > w * 2 // 3:
                af = FontManager.getFont(size=12 if self.compact else 16)
            width = _width(amount, af) + 4
            memo = str(item.comment) if item.comment else ("Received" if item.amount_sats > 0 else "Sent")
            _label(self.history, memo.replace("\n", " "), 0, i * h, w - width - p, h, font, text)
            _label(self.history, amount, w - width, i * h, width, h, af, color, True)
