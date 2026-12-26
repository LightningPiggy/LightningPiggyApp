"""
Unit tests for the animation that goes with the payment sound.

With the Biiiit... cooooin! sound, a received payment shows the head zoom
(piggy_head_zoom.py) instead of confetti, and instead of the default
lightning while no animation was chosen; every other sound keeps the chosen
animation. "Random" is resolved once per
payment, so the animation follows the sound that actually plays. The
Payment Animation setting still decides whether there is one at all.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_payment_confetti.py
"""

import sys
import unittest

for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
import displaywallet
from displaywallet import (
    DisplayWallet,
    PAYMENT_SOUND_OPTIONS,
    _PAYMENT_SOUND_FILES,
    _pick_payment_sound,
    _resolve_payment_sound,
)

NEW_FIRMWARE = "0.22.0"
OLD_FIRMWARE = "0.21.0"


class _Prefs:
    def __init__(self, data):
        self.data = data

    def get_string(self, key, default=None):
        return self.data.get(key, default)


class _Confetti:
    """Records each burst (None = the usual confetti)."""

    def __init__(self):
        self.starts = []

    def start(self):
        self.starts.append(None)

    def stop(self):
        self.stops = getattr(self, "stops", 0) + 1

    def _clear_confetti(self):
        self.cleared = getattr(self, "cleared", 0) + 1


class _Zoom:
    """Counts the head zooms."""

    def __init__(self):
        self.starts = 0
        self.followed = []
        self.fits = True

    def start(self):
        if not self.fits:
            return False
        self.starts += 1
        return True

    def stop(self):
        self.stops = getattr(self, "stops", 0) + 1

    def follow(self, player):
        self.followed.append(player)


class _Effects:
    """Records the effects of piggy_payment_effects.py."""

    def __init__(self):
        self.starts = []
        self.stops = 0

    def start(self, effect):
        self.starts.append(effect)

    def stop(self):
        self.stops += 1


class _QR:
    def has_foreground(self):
        return False


class _NoBalanceYet:
    last_known_balance = None


class _Wallet(DisplayWallet):
    """A DisplayWallet with recording animations and sound player."""

    def __init__(self, sound="off", animation="confetti"):
        super().__init__()
        data = {"payment_sound": sound}
        if animation is not None:
            data["payment_animation"] = animation
        self.prefs = _Prefs(data)
        self.confetti = _Confetti()
        self.head_zoom = _Zoom()
        self.effects = _Effects()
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

    def test_zoom_clears_earlier_confetti(self):
        dw = _Wallet("bitcoin")
        dw._celebrate_payment()
        self.assertEqual((dw.confetti.stops, dw.confetti.cleared), (1, 1))

    def test_zoom_without_memory_falls_back_to_confetti(self):
        dw = _Wallet("bitcoin")
        dw.head_zoom.fits = False
        dw._celebrate_payment()
        self.assertEqual(dw.confetti.starts, [None])
        self.assertEqual(dw.head_zoom.followed, [])
        self.assertEqual(dw.sounds, ["bitcoin"])

    def test_confetti_sound_is_not_followed(self):
        dw = _Wallet("oink")
        dw._celebrate_payment()
        self.assertEqual(dw.head_zoom.followed, [])

    def test_other_sounds_burst_the_usual_confetti(self):
        for value in _other_sounds() + ["moo"]:
            dw = _Wallet(value)
            dw._celebrate_payment()
            self.assertEqual(dw.confetti.starts, [None], value)
            self.assertEqual(dw.sounds, [value], value)

    def test_nothing_set_is_lightning_without_a_sound(self):
        dw = _Wallet()
        dw.prefs = _Prefs({})
        dw._celebrate_payment()
        self.assertEqual(dw.effects.starts, ["lightning"])
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.sounds, ["off"])

    def test_no_animation_chosen_is_lightning(self):
        for value in _other_sounds() + ["moo"]:
            dw = _Wallet(value, animation=None)
            dw._celebrate_payment()
            self.assertEqual(dw.effects.starts, ["lightning"], value)
            self.assertEqual(dw.confetti.starts, [], value)
            self.assertEqual(dw.head_zoom.starts, 0, value)
            self.assertEqual(dw.sounds, [value], value)

    def test_unknown_animation_is_lightning(self):
        dw = _Wallet("oink", animation="sparkles")
        dw._celebrate_payment()
        self.assertEqual(dw.effects.starts, ["lightning"])

    def test_no_animation_chosen_keeps_the_head_of_the_shout(self):
        dw = _Wallet("bitcoin", animation=None)
        dw._celebrate_payment()
        self.assertEqual(dw.head_zoom.starts, 1)
        self.assertEqual(dw.head_zoom.followed, ["player of bitcoin"])
        self.assertEqual(dw.effects.starts, [])
        self.assertEqual(dw.confetti.starts, [])

    def test_no_animation_chosen_and_no_memory_for_the_head(self):
        dw = _Wallet("bitcoin", animation=None)
        dw.head_zoom.fits = False
        dw._celebrate_payment()
        self.assertEqual(dw.effects.starts, ["lightning"])
        self.assertEqual(dw.head_zoom.followed, [])

    def test_a_chosen_effect_shows_with_every_sound(self):
        for effect in ("lightning", "bubbles", "graffiti"):
            for value in _other_sounds() + ["bitcoin"]:
                dw = _Wallet(value, animation=effect)
                dw._celebrate_payment()
                self.assertEqual(dw.effects.starts, [effect], value)
                self.assertEqual(dw.head_zoom.starts, 0, value)
                self.assertEqual(dw.confetti.starts, [], value)
                self.assertEqual(dw.sounds, [value], value)

    def test_an_effect_that_fails_still_plays_the_sound(self):
        dw = _Wallet("oink", animation="bubbles")

        def broken(effect):
            raise MemoryError("test")
        dw.effects.start = broken
        dw._celebrate_payment()
        self.assertEqual(dw.sounds, ["oink"])

    def test_one_animation_at_a_time(self):
        dw = _Wallet("oink", animation="graffiti")
        dw._celebrate_payment()
        self.assertEqual((dw.confetti.stops, dw.confetti.cleared, dw.head_zoom.stops), (1, 1, 1))
        for sound in ("oink", "bitcoin"):
            dw = _Wallet(sound, animation="confetti")
            dw._celebrate_payment()
            self.assertEqual(dw.effects.stops, 1, sound)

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
        self.assertEqual(dw.effects.starts, [])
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
    """A new Payment Animation is previewed once, without sound."""

    def test_effects_preview_themselves_with_every_sound(self):
        for effect in ("lightning", "bubbles", "graffiti"):
            for value in _other_sounds() + ["bitcoin", "random"]:
                dw = _Wallet(value)
                dw._on_payment_animation_changed(effect)
                self.assertEqual(dw.effects.starts, [effect], value)
                self.assertEqual(dw.head_zoom.starts, 0, value)
                self.assertEqual(dw.sounds, [], value)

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
        self.assertEqual(dw.effects.starts, [])
        self.assertEqual(dw.confetti.starts, [])
        self.assertEqual(dw.head_zoom.starts, 0)


if __name__ == "__main__":
    unittest.main()
