"""Payment details are a local snapshot of the row the user touched."""
import time
import lvgl as lv
from mpos import FontManager, NumberFormat, AppearanceManager, add_focus_border


def payment_at(app, screen_y):
    payments = app._displayed_payments
    if not payments:
        return None
    count = min(len(payments), app._payments_to_show())
    coords = lv.area_t()
    if app.dashboard:
        history = app.dashboard.history
        history.get_coords(coords)
        offset = screen_y - coords.y1 + history.get_scroll_y() - history.get_style_border_width(0)
        index = offset // app.dashboard.row_h
        return payments.get(index) if 0 <= index < count else None
    label = app.payments_label
    label.get_coords(coords)
    if not coords.y1 <= screen_y <= coords.y2:
        return None
    # The original view wraps multi-line memos into a single LVGL label.
    # Ask LVGL where each payment starts, including wrapped/Unicode text.
    pos = lv.point_t()
    start = 0
    selected = None
    for i in range(count):
        label.get_letter_pos(start, pos)
        if pos.y > screen_y - coords.y1:
            break
        selected = payments.get(i)
        start += len(str(selected)) + 1
    return selected


def timestamp(epoch):
    try:
        if int(epoch) > 0:
            # Backends use Unix seconds. Some embedded ports count from 2000.
            offset = 946684800 if time.gmtime(0)[0] == 2000 else 0
            return "%04d-%02d-%02d  %02d:%02d:%02d UTC" % time.gmtime(int(epoch)-offset)[:6]
    except (TypeError, ValueError, OverflowError):
        pass
    return "Time unavailable"


def show(app, payment):
    if app._is_screen_locked() or getattr(app, "_details", None) is not None:
        return
    screen = app.main_screen
    w, h = screen.get_width(), screen.get_height()
    small = min(w, h) <= 320
    if app.dashboard:
        _, panel, text, muted, line = app.dashboard.colors[:5]
    else:
        panel, text, muted, line = ((0xffffff, 0x181724, 0x494958, 0xeeeeee)
            if AppearanceManager.is_light_mode() else (0x201c26, 0xffffff, 0xd8d1df, 0x423547))
    mask = lv.obj(screen)
    app._details = mask
    mask.remove_style_all()
    mask.set_size(w, h)
    mask.set_style_bg_color(lv.color_black(), 0)
    mask.set_style_bg_opa(164, 0)
    mask.remove_flag(lv.obj.FLAG.SCROLLABLE)
    mask.add_flag(lv.obj.FLAG.CLICKABLE)
    mask.add_event_cb(app._close_details, lv.EVENT.CLICKED, None)
    card = lv.obj(mask)
    card.remove_style_all()
    card.set_style_bg_opa(255, 0)
    card.set_style_bg_color(lv.color_hex(panel), 0)
    card.set_style_radius(14, 0)
    card.set_style_border_width(1, 0)
    card.set_style_border_color(lv.color_hex(line), 0)
    card.remove_flag(lv.obj.FLAG.SCROLLABLE)
    card.add_flag(lv.obj.FLAG.CLICKABLE)
    width, height = min(440, w-24), min(200 if small else 276, h-24)
    card.set_size(width, height)
    card.center()
    pad = 12 if small else 22
    head = 44 if small else 64
    inside = width - 2*pad
    close = lv.button(card)
    close.set_size(62 if small else 86, head-6)
    close.align(lv.ALIGN.TOP_RIGHT, -6, 4)
    close.set_style_bg_color(lv.color_hex(line), 0)
    close.set_style_shadow_width(0, 0)
    close.add_event_cb(app._close_details, lv.EVENT.CLICKED, None)
    add_focus_border(close)

    def label(parent, value, size, color):
        obj = lv.label(parent)
        obj.set_style_text_color(lv.color_hex(color), 0)
        obj.set_style_text_font(FontManager.getFont(size=size, emoji=True), 0)
        obj.set_text(value)
        return obj

    label(close, "Close", 14 if small else 18, text).center()
    amount = payment.amount_sats
    kind = "Received" if amount > 0 else ("Sent" if amount < 0 else "Transaction")
    title = label(card, kind, 16 if small else 22, text)
    title.align(lv.ALIGN.TOP_LEFT, pad, pad)
    body = lv.obj(card)
    body.remove_style_all()
    body.set_pos(pad, head)
    body.set_size(inside, height-head-pad)
    body.set_scroll_dir(lv.DIR.VER)
    body.set_flex_flow(lv.FLEX_FLOW.COLUMN)
    body.set_style_pad_row(6 if small else 12, 0)
    sign = "+" if amount > 0 else ""
    value = sign + NumberFormat.format_number(amount) + (" sat" if abs(amount) == 1 else " sats")
    _, suffix = app._active_slot_and_suffix()
    name = app.prefs.get_string("hero_name" + suffix)
    wallet = app.prefs.get_string("wallet_type" + suffix)
    method = {"nwc": "NWC", "lnbits": "LNBits", "onchain": "On-chain"}.get(wallet, "")
    source = " · ".join(info for info in (name, method) if info)
    for content, size, color in (
        (value, 22 if small else 32, text),
        (timestamp(payment.epoch_time), 12 if small else 16, muted),
        (source, 14 if small else 18, muted),
        (payment.comment or "No memo", 16 if small else 20, text),
    ):
        if not content:
            continue
        obj = label(body, str(content), size, color)
        obj.set_width(inside-5)
        obj.set_long_mode(lv.label.LONG_MODE.WRAP)
