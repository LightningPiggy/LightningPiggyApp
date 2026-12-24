"""
Graphical tests for the big balance on xhdpi screens (800x480).

The balance number is drawn from res/fonts/montserrat-digits.ttf there, in
the largest size that keeps the balance left of the wallet-type icon. The
desktop screen is 320x240, so the 800x480 header is laid out here from the
same labels and fonts, with the icon where it is on that screen.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_big_balance_graphical.py
"""
import sys, unittest
for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
import lvgl as lv
from mpos import DisplayMetrics
import displaywallet
from displaywallet import (DisplayWallet, _BIG_BALANCE_SIZES, _BIG_BALANCE_UNDERLINE_Y,
                           _PAYMENTS_FONT_SIZES, _first_fit, _load_big_balance_fonts, _text_size)

APP_PATH = displaywallet.__file__.rsplit("/", 2)[0] + "/"
ICON_X = 524  # the chain link's left edge at 800x480, the wider of the icons
DENOMINATIONS = ("sats", "\u20bf symbol", "bits", "ubtc", "mbtc", "btc")


class _Prefs:
    def __init__(self):
        self.data = {}

    def get_string(self, key, default=None):
        return self.data.get(key, default)


class _Icon:
    def get_x(self):
        return ICON_X


class _Display(DisplayWallet):
    def __init__(self, screen, fonts):
        super().__init__()
        self.prefs = _Prefs()
        self.main_screen = screen
        self.balance_label = lv.label(screen)
        self.balance_unit_label = lv.label(screen)
        for label in (self.balance_label, self.balance_unit_label):
            label.set_style_pad_left(1, lv.PART.MAIN)
            label.set_style_pad_right(1, lv.PART.MAIN)
        self.lightning_bolt = self.chain_link = _Icon()
        self._big_balance_fonts = fonts

    def show(self, balance, denomination, other_unknown=False):
        self.prefs.data["balance_denomination"] = denomination
        self._other_wallet_key = "other" if other_unknown else None
        self.display_balance(balance)
        self.main_screen.update_layout()
        return self.balance_label.get_text() + self.balance_unit_label.get_text()


def _coords(label):
    a = lv.area_t()
    label.get_coords(a)
    return a


def _baseline(label):
    font = label.get_style_text_font(lv.PART.MAIN)
    return _coords(label).y2 + 1 - font.base_line


class _Case(unittest.TestCase):

    def setUp(self):
        self._size = DisplayMetrics.width(), DisplayMetrics.height()
        self.screen = lv.obj()
        self.screen.set_style_pad_all(0, lv.PART.MAIN)
        self.screen.set_style_border_width(0, lv.PART.MAIN)

    def tearDown(self):
        DisplayMetrics.set_resolution(*self._size)
        self.screen.delete()

    def _fonts(self, width=800, height=480, path=APP_PATH):
        DisplayMetrics.set_resolution(width, height)
        return _load_big_balance_fonts(path)


class TestFonts(_Case):

    def test_loaded_on_xhdpi_screens_only(self):
        self.assertEqual(self._fonts(320, 240), [])
        self.assertEqual(self._fonts(480, 320), [])
        self.assertEqual(len(self._fonts(800, 480)), len(_BIG_BALANCE_SIZES))
        self.assertEqual(len(self._fonts(480, 800)), len(_BIG_BALANCE_SIZES))

    def test_missing_font_file_falls_back(self):
        self.assertEqual(self._fonts(path="/nowhere/"), [])

    def test_the_file_has_every_character_of_a_number(self):
        font = self._fonts()[0][0]
        font.fallback = None
        for char in "0123456789.,'_ -\u20bf":
            glyph = lv.font_glyph_dsc_t()
            self.assertTrue(lv.font_t.get_glyph_dsc(font, glyph, ord(char), 0), char)

    def test_always_larger_than_the_largest_list_size(self):
        for number_size, _ in _BIG_BALANCE_SIZES:
            self.assertTrue(number_size > max(_PAYMENTS_FONT_SIZES))
        digits = "0123456789"
        largest = _text_size(digits, lv.font_montserrat_28)[0]
        for font, _ in self._fonts():
            self.assertTrue(_text_size(digits, font)[0] > largest)


class TestLayout(_Case):

    def test_long_balances_stay_clear(self):
        d = _Display(self.screen, self._fonts())
        for denomination in DENOMINATIONS:
            for balance in (0, 1, 1234567, 82023741, 123456789012, 2099999997690000):
                for other_unknown in (False, True):
                    text = d.show(balance, denomination, other_unknown)
                    number, unit = _coords(d.balance_label), _coords(d.balance_unit_label)
                    self.assertTrue(unit.x2 < ICON_X, text)
                    self.assertTrue(number.y1 >= 0 and unit.y1 >= 0, text)
                    self.assertTrue(max(number.y2, unit.y2) < _BIG_BALANCE_UNDERLINE_Y, text)
                    self.assertEqual(_baseline(d.balance_label), _baseline(d.balance_unit_label), text)

    def test_usual_balances_use_the_largest_size(self):
        fonts = self._fonts()
        d = _Display(self.screen, fonts)
        for denomination in DENOMINATIONS:
            text = d.show(82023741, denomination, True)
            height = d.balance_label.get_style_text_font(lv.PART.MAIN).line_height
            self.assertEqual(height, fonts[0][0].line_height, text)

    def test_the_baseline_does_not_move_between_sizes(self):
        d = _Display(self.screen, self._fonts())
        d.show(1234, "sats")
        baseline = _baseline(d.balance_label)
        big = d.balance_label.get_style_text_font(lv.PART.MAIN).line_height
        d.show(2099999997690000, "sats", True)
        self.assertTrue(d.balance_label.get_style_text_font(lv.PART.MAIN).line_height < big)
        self.assertEqual(_baseline(d.balance_label), baseline)

    def test_smaller_screens_keep_their_fonts(self):
        d = _Display(self.screen, [])
        d.balance_label.set_style_text_font(lv.font_montserrat_24, lv.PART.MAIN)
        d.show(2099999997690000, "ubtc", True)
        self.assertEqual(d.balance_label.get_style_text_font(lv.PART.MAIN).line_height,
                         lv.font_montserrat_24.line_height)
        self.assertEqual(_coords(d.balance_label).y1, 0)


class TestFirstFit(unittest.TestCase):

    def test_largest_that_fits(self):
        self.assertEqual(_first_fit([500, 400, 300], 500), 0)
        self.assertEqual(_first_fit([500, 400, 300], 499), 1)
        self.assertEqual(_first_fit([500, 400, 300], 100), 2)


if __name__ == "__main__":
    unittest.main()
