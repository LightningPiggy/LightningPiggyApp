"""Phone-assisted onboarding. No Coinos password or API token on the display."""
import lvgl as lv
from mpos import Activity, Intent, DisplayMetrics, FontManager, add_focus_border
from piggy_scan_checks import check_nwc_url

SIGNUP = "https://coinos.io/"


def empty_wallet(prefs, suffix):
    return not any(prefs.get_string(key + suffix) for key in
                   ("nwc_url", "lnbits_url", "lnbits_readkey", "onchain_xpub"))


class CoinosSetup(Activity):

    def onCreate(self):
        extras = self.getIntent().extras
        self.prefs = extras["prefs"]
        self.suffix = extras["setting"]["suffix"]
        self.page = lv.obj()
        self.page.set_style_pad_all(0, 0)
        self.page.set_style_border_width(0, 0)
        self.page.remove_flag(lv.obj.FLAG.SCROLLABLE)
        self.setContentView(self.page)

        self._step(0)

    def _connect(self):
        from mpos.ui.input_activity import InputActivity
        intent = Intent(activity_class=InputActivity)
        intent.putExtra("setting", {
            "title": "Read-only NWC", "key": "nwc_url" + self.suffix,
            "placeholder": "nostr+walletconnect://...", "scan_check": check_nwc_url,
        })
        intent.putExtra("value", "")
        self.startActivityForResult(intent, self._result)

    def _result(self, result):
        if not result or not result.get("result_code"):
            return
        url = (result.get("data") or {}).get("value") or ""
        if not empty_wallet(self.prefs, self.suffix):
            self.finish()
            return
        if not url.startswith("nostr+walletconnect://") or check_nwc_url(url) is not True:
            self._step(3)
            return
        editor = self.prefs.edit()
        editor.put_string("nwc_url" + self.suffix, url)
        editor.put_string("wallet_type" + self.suffix, "nwc")
        editor.commit()
        self.finish()

    def _step(self, index):
        self.page.clean()
        w, h = DisplayMetrics.width(), DisplayMetrics.height()
        small = min(w, h) <= 320
        pad = 9 if small else 24
        footer = 48 if small else 68
        body = lv.obj(self.page)
        body.remove_style_all()
        body.set_size(w-2*pad, h-footer-2*pad)
        body.set_pos(pad, pad)
        body.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        body.set_style_pad_row(6 if small else 14, 0)
        body.set_scroll_dir(lv.DIR.VER)

        def text(value, title=False):
            label = lv.label(body)
            label.set_width(lv.pct(98))
            size = (18 if title else 14) if small else (28 if title else 22)
            label.set_style_text_font(FontManager.getFont(size=size), 0)
            label.set_text(value)

        def button(title, right, action):
            obj = lv.button(self.page)
            obj.set_size((w-3*pad)//2, footer-6)
            obj.align(lv.ALIGN.BOTTOM_RIGHT if right else lv.ALIGN.BOTTOM_LEFT,
                      -pad if right else pad, -5)
            add_focus_border(obj)
            label = lv.label(obj)
            label.set_style_text_font(FontManager.getFont(size=14 if small else 20), 0)
            label.set_text(title)
            label.center()
            obj.add_event_cb(lambda e: action(), lv.EVENT.CLICKED, None)

        if index == 0:
            text("Coinos holds your funds", True)
            text("If Coinos closes or blocks access, you could lose your money. Lightning Piggy cannot recover it.")
            text("You can also connect your own wallet using NWC.")
            button("Cancel", False, self.finish)
            button("I understand", True, lambda: self._step(1))
        elif index == 1:
            text("Register on coinos.io", True)
            qr = lv.qrcode(body)
            qr.set_size(min(176, h-footer-2*pad-(44 if small else 70)))
            qr.set_dark_color(lv.color_black())
            qr.set_light_color(lv.color_white())
            qr.set_style_border_color(lv.color_white(), 0)
            qr.set_style_border_width(6, 0)
            qr.update(SIGNUP, len(SIGNUP))
            text("Scan with your phone. Create an account and save the password on your phone.")
            button("Back", False, lambda: self._step(0))
            button("Next", True, lambda: self._step(2))
        else:
            text("Read-only NWC" if index == 2 else "Check your NWC link", True)
            text("On Coinos, create a Nostr Wallet Connect link with no spending permission. If you cannot disable spending, stop here.")
            text("Keep the link private. Never enter a password or recovery phrase.")
            button("Back", False, lambda: self._step(1))
            button("Enter link", True, self._connect)
