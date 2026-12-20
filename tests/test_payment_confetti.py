"""
Unit tests for the confetti that goes with the payment sound.

With the Biiiit... cooooin! sound, a received payment shows the head zoom
(piggy_head_zoom.py) instead of confetti; every other sound keeps the usual
confetti. "Random" is resolved once per
payment, so the confetti follows the sound that actually plays. The
Payment Animation setting still decides whether there is a burst at all.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_payment_confetti.py
"""

import struct
import sys
import unittest

for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
import displaywallet
from displaywallet import (
    DisplayWallet,
    PAYMENT_SOUND_OPTIONS,
    _PAYMENT_SOUND_FILES,
    _payment_confetti_image,
    _pick_payment_sound,
    _resolve_payment_sound,
)

HEAD = "confetti_bitcoin_shout.png"
NEW_FIRMWARE = "0.22.0"
OLD_FIRMWARE = "0.21.0"


def _app_dir():
    """The app under test: next to the assets folder that the test runner
    puts on sys.path (absolute on desktop, relative on device)."""
    for p in sys.path:
        if p.endswith("com.lightningpiggy.displaywallet/assets"):
            return p[:-len("assets")]
    return "apps/com.lightningpiggy.displaywallet/"


class _Prefs:
    def __init__(self, data):
        self.data = data

    def get_string(self, key, default=None):
        return self.data.get(key, default)


class _Confetti:
    """Records each burst's image_src (None = the usual confetti)."""

    def __init__(self):
        self.starts = []

    def start(self, image_src=None):
        self.starts.append(image_src)


class _Zoom:
    """Counts the head zooms."""

    def __init__(self):
        self.starts = 0
        self.followed = []

    def start(self):
        self.starts += 1

    def follow(self, player):
        self.followed.append(player)


class _QR:
    def has_foreground(self):
        return False


class _NoBalanceYet:
    last_known_balance = None


class _Wallet(DisplayWallet):
    """A DisplayWallet with a recording confetti and sound player."""

    def __init__(self, sound="off", animation=None):
        super().__init__()
        data = {"payment_sound": sound}
        if animation is not None:
            data["payment_animation"] = animation
        self.prefs = _Prefs(data)
        self.confetti = _Confetti()
        self.head_zoom = _Zoom()
        self.fullscreenqr = _QR()
        self.wallet = _NoBalanceYet()
        self.sounds = []

    def _play_payment_sound(self, setting=None):
        self.sounds.append(setting)
        return "player of " + str(setting)


def _other_sounds():
    return [v for _, v in PAYMENT_SOUND_OPTIONS if v not in ("bitcoin", "random")]


class _RandomPicks:
    """Pins what "random" resolves to: displaywallet looks the resolver up
    at call time, so wrapping it reaches the payment path."""

    def __init__(self, pick, release=NEW_FIRMWARE):
        self.pick = pick
        self.release = release

    def __enter__(self):
        self.orig = displaywallet._resolve_payment_sound
        orig, pick, release = self.orig, self.pick, self.release
        displaywallet._resolve_payment_sound = (
            lambda setting, choice=None, rel=None: orig(setting, lambda seq: pick, release))
        return self

    def __exit__(self, *exc):
        displaywallet._resolve_payment_sound = self.orig
        return False


class TestResolvePaymentSound(unittest.TestCase):
    def test_everything_but_random_is_unchanged(self):
        for value in ("off", "oink", "squeal", "hungry", "bitcoin", "moo", "", None):
            self.assertEqual(_resolve_payment_sound(value, release=NEW_FIRMWARE), value)
            self.assertEqual(_resolve_payment_sound(value, release=OLD_FIRMWARE), value)

    def test_random_picks_one_playable_sound(self):
        offered = []

        def chooser(seq):
            offered.extend(seq)
            return "bitcoin"
        self.assertEqual(_resolve_payment_sound("random", chooser, NEW_FIRMWARE), "bitcoin")
        self.assertEqual(sorted(offered), sorted(_PAYMENT_SOUND_FILES))

    def test_random_default_chooser_yields_a_sound(self):
        for _ in range(20):
            self.assertIn(_resolve_payment_sound("random", release=NEW_FIRMWARE), _PAYMENT_SOUND_FILES)

    def test_random_without_a_playable_sound_is_off(self):
        self.assertEqual(_resolve_payment_sound("random", release=OLD_FIRMWARE), "off")

    def test_pick_plays_the_resolved_sound(self):
        for value in _PAYMENT_SOUND_FILES:
            self.assertEqual(_pick_payment_sound("random", lambda seq: value, NEW_FIRMWARE),
                             _pick_payment_sound(value, release=NEW_FIRMWARE))


class TestConfettiImageForSound(unittest.TestCase):
    def test_bitcoin_gets_the_head(self):
        self.assertEqual(_payment_confetti_image("bitcoin"), HEAD)

    def test_other_sounds_get_the_usual_confetti(self):
        for value in _other_sounds() + ["moo", "", None]:
            self.assertIsNone(_payment_confetti_image(value), value)

    def test_unresolved_random_gets_the_usual_confetti(self):
        self.assertIsNone(_payment_confetti_image("random"))

    def test_head_is_an_indexed_png_outside_the_confetti_folder(self):
        # Outside res/drawable-mdpi/confetti/, so the usual confetti mix,
        # which picks from every PNG in that folder, never shows the head.
        with open(_app_dir() + "res/drawable-mdpi/" + HEAD, "rb") as f:
            head = f.read(26)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", head[16:24]), (80, 100))
        self.assertEqual(head[25], 3)  # indexed-palette, see docs/assets.md
        import os
        self.assertFalse(HEAD in os.listdir(_app_dir() + "res/drawable-mdpi/confetti"))


class TestCelebratePayment(unittest.TestCase):
    def test_bitcoin_zooms_the_head(self):
        dw = _Wallet("bitcoin")
        dw._celebrate_payment()
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 1)
        self.assertEqual(dw.sounds, ["bitcoin"])

    def test_zoom_follows_the_sound(self):
        dw = _Wallet("bitcoin")
        dw._celebrate_payment()
        self.assertEqual(dw.head_zoom.followed, ["player of bitcoin"])

    def test_other_sounds_burst_the_usual_confetti(self):
        for value in _other_sounds() + ["moo"]:
            dw = _Wallet(value)
            dw._celebrate_payment()
            self.assertEqual(dw.confetti.starts, [None], value)
            self.assertEqual(dw.sounds, [value], value)

    def test_unset_sound_is_off_with_the_usual_confetti(self):
        dw = _Wallet()
        dw.prefs = _Prefs({})
        dw._celebrate_payment()
        self.assertEqual(dw.confetti.starts, [None])
        self.assertEqual(dw.sounds, ["off"])

    def test_random_confetti_follows_the_sound_that_plays(self):
        for value in _PAYMENT_SOUND_FILES:
            dw = _Wallet("random")
            with _RandomPicks(value):
                dw._celebrate_payment()
            self.assertEqual(dw.confetti.starts, [] if value == "bitcoin" else [None], value)
            self.assertEqual(dw.head_zoom.starts, 1 if value == "bitcoin" else 0, value)
            # The resolved sound is played, not "random" again (which
            # could pick a different one).
            self.assertEqual(dw.sounds, [value], value)

    def test_random_without_a_playable_sound(self):
        orig = displaywallet._os_release
        displaywallet._os_release = lambda: OLD_FIRMWARE
        try:
            dw = _Wallet("random")
            dw._celebrate_payment()
        finally:
            displaywallet._os_release = orig
        self.assertEqual(dw.confetti.starts, [None])
        self.assertEqual(dw.sounds, ["off"])

    def test_animation_none_still_plays_the_sound(self):
        dw = _Wallet("bitcoin", animation="none")
        dw._celebrate_payment()
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 0)
        self.assertEqual(dw.sounds, ["bitcoin"])

    def test_animation_confetti_zooms_the_head(self):
        dw = _Wallet("bitcoin", animation="confetti")
        dw._celebrate_payment()
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 1)

    def test_received_payment_celebrates(self):
        dw = _Wallet("bitcoin")
        dw.balance_updated_cb(sats_added=21)
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 1)
        self.assertEqual(dw.sounds, ["bitcoin"])

    def test_no_new_sats_no_celebration(self):
        dw = _Wallet("bitcoin")
        dw.balance_updated_cb(sats_added=0)
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 0)
        self.assertEqual(dw.sounds, [])


class TestAnimationPreview(unittest.TestCase):
    """Switching Payment Animation to Confetti previews one silent burst."""

    def test_bitcoin_previews_the_zoom(self):
        dw = _Wallet("bitcoin")
        dw._on_payment_animation_changed("confetti")
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 1)
        self.assertEqual(dw.sounds, [])

    def test_random_and_other_sounds_preview_the_usual_confetti(self):
        for value in _other_sounds() + ["random"]:
            dw = _Wallet(value)
            dw._on_payment_animation_changed("confetti")
            self.assertEqual(dw.confetti.starts, [None], value)

    def test_switching_off_shows_nothing(self):
        dw = _Wallet("bitcoin")
        dw._on_payment_animation_changed("none")
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 0)


if __name__ == "__main__":
    unittest.main()
