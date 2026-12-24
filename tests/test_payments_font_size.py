"""
Unit tests for the saved transactions text size.

Tapping the transactions list steps through its text sizes. The choice is
saved in the app's preferences and used again when the app starts.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_payments_font_size.py
"""
import sys, unittest
for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
import displaywallet
from displaywallet import DisplayWallet, _PAYMENTS_FONT_SIZES, _payments_font_index


class _Editor:
    def __init__(self, prefs):
        self._prefs = prefs
        self._new = {}

    def put_string(self, key, value):
        self._new[key] = value

    def commit(self):
        self._prefs.data.update(self._new)


class _Prefs:
    def __init__(self, data=None):
        self.data = data or {}

    def get_string(self, key, default=None):
        return self.data.get(key, default)

    def edit(self):
        return _Editor(self)


class _Label:
    font = None

    def set_style_text_font(self, font, part):
        self.font = font


class _Display(DisplayWallet):
    """The transactions list part of the main screen, as after a start."""

    def __init__(self, prefs, locked=False):
        super().__init__()
        self.prefs = prefs
        self.locked = locked
        self.payments_label = _Label()
        self.payments_label_current_font = _payments_font_index(prefs)
        self.update_payments_label_font()

    def _is_screen_locked(self):
        return self.locked

    def size(self):
        return _PAYMENTS_FONT_SIZES[self.payments_label_fonts.index(self.payments_label.font)]


class TestSavedSize(unittest.TestCase):

    def test_first_start_uses_16_px(self):
        self.assertEqual(_Display(_Prefs()).size(), 16)

    def test_every_size_survives_a_restart(self):
        prefs = _Prefs()
        for expected in (24, 28, 10, 16):
            d = _Display(prefs)
            d.payments_label_clicked(None)
            self.assertEqual(d.size(), expected)
            self.assertEqual(_Display(prefs).size(), expected)

    def test_a_tap_on_a_locked_screen_changes_nothing(self):
        prefs = _Prefs({"payments_font_size": "28"})
        d = _Display(prefs, locked=True)
        d.payments_label_clicked(None)
        self.assertEqual(d.size(), 28)
        self.assertEqual(prefs.data, {"payments_font_size": "28"})

    def test_unusable_values_give_the_default(self):
        for value in ("", "22", "big", None):
            self.assertEqual(_Display(_Prefs({"payments_font_size": value})).size(), 16)

    def test_there_is_a_font_for_every_size(self):
        self.assertEqual(len(DisplayWallet.payments_label_fonts), len(_PAYMENTS_FONT_SIZES))


if __name__ == "__main__":
    unittest.main()
