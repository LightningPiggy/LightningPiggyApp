"""
Unit tests for the payment sound effect chooser.

_pick_payment_sound maps the `payment_sound` pref to a sound file path: "off" (and
anything unknown) is silence, each named sound maps to its file, and
"random" picks one of the named sounds via an injectable chooser.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_payment_sound.py
"""

import sys
import unittest

for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
from displaywallet import _pick_payment_sound, _payment_sound_label, _payment_sound_output, PAYMENT_SOUND_OPTIONS, _SOUND_DIR, _PAYMENT_SOUND_FILES
from displaywallet import _release_tuple, _sound_playable, MP3_MIN_RELEASE


class TestPickPaymentSound(unittest.TestCase):
    def test_off_is_silent(self):
        self.assertIsNone(_pick_payment_sound("off"))

    def test_unknown_is_silent(self):
        self.assertIsNone(_pick_payment_sound("moo"))
        self.assertIsNone(_pick_payment_sound(""))
        self.assertIsNone(_pick_payment_sound(None))

    def test_named_sounds(self):
        self.assertEqual(_pick_payment_sound("oink", release="0.22.0"), _SOUND_DIR + "pig_oink.mp3")
        self.assertEqual(_pick_payment_sound("squeal", release="0.22.0"), _SOUND_DIR + "pig_squeal.mp3")
        self.assertEqual(_pick_payment_sound("hungry", release="0.22.0"), _SOUND_DIR + "pig_hungry.mp3")
        self.assertEqual(_pick_payment_sound("bitcoin", release="0.22.0"), _SOUND_DIR + "bitcoin_shout.mp3")
        self.assertEqual(_pick_payment_sound("thunder", release="0.22.0"), _SOUND_DIR + "thunder.mp3")

    def test_random_uses_chooser_over_named_sounds(self):
        offered = []
        def chooser(seq):
            offered.extend(seq)
            return "squeal"
        self.assertEqual(_pick_payment_sound("random", chooser, release="0.22.0"), _SOUND_DIR + "pig_squeal.mp3")
        self.assertEqual(sorted(offered), ["bitcoin", "hungry", "oink", "squeal", "thunder"])

    def test_random_default_chooser_yields_a_real_sound(self):
        for _ in range(20):
            self.assertIn(_pick_payment_sound("random"),
                          (_SOUND_DIR + "pig_oink.mp3", _SOUND_DIR + "pig_squeal.mp3", _SOUND_DIR + "pig_hungry.mp3",
                           _SOUND_DIR + "bitcoin_shout.mp3", _SOUND_DIR + "thunder.mp3"))

    def test_labels(self):
        self.assertEqual(_payment_sound_label("oink"), "Pig Oink")
        self.assertEqual(_payment_sound_label("hungry"), "Hungry Pig")
        self.assertEqual(_payment_sound_label("bitcoin"), "Biiiit... cooooin!")
        self.assertEqual(_payment_sound_label("random"), "Random")
        self.assertEqual(_payment_sound_label("off"), "Off")
        self.assertEqual(_payment_sound_label("bogus"), "Off")

    def test_picker_options_cover_every_file_plus_off_and_random(self):
        values = [v for _, v in PAYMENT_SOUND_OPTIONS]
        self.assertEqual(values, ["off", "oink", "squeal", "hungry", "bitcoin", "thunder", "random"])


class TestMp3NeedsFirmware022(unittest.TestCase):
    """MP3 sounds play only on MicroPythonOS 0.22.0 and later."""

    def test_release_parsing(self):
        self.assertEqual(_release_tuple("0.22.0"), (0, 22, 0))
        self.assertEqual(_release_tuple("0.23.1"), (0, 23, 1))
        self.assertEqual(_release_tuple("0.22"), (0, 22, 0))
        self.assertEqual(_release_tuple("1.0.2-dev"), (1, 0, 2))
        self.assertEqual(_release_tuple("0.21.9rc1"), (0, 21, 9))
        self.assertEqual(_release_tuple(""), (0, 0, 0))
        self.assertEqual(_release_tuple(None), (0, 0, 0))
        self.assertEqual(_release_tuple("garbage"), (0, 0, 0))

    def test_minimum_is_0_22_0(self):
        self.assertEqual(MP3_MIN_RELEASE, (0, 22, 0))

    def test_mp3_sound_playable_from_0_22_0(self):
        for release in ("0.22.0", "0.22.1", "0.23.1", "1.0.0"):
            self.assertTrue(_sound_playable("bitcoin", release), release)
        for release in ("0.21.9", "0.20.0", "0.13.0", None, ""):
            self.assertFalse(_sound_playable("bitcoin", release), release)

    def test_every_sound_needs_0_22_0(self):
        for value in _PAYMENT_SOUND_FILES:
            self.assertTrue(_sound_playable(value, "0.22.0"), value)
            self.assertFalse(_sound_playable(value, "0.21.0"), value)

    def test_random_needs_0_22_0_when_every_sound_is_mp3(self):
        self.assertTrue(_sound_playable("random", "0.22.0"))
        self.assertFalse(_sound_playable("random", "0.21.0"))
        self.assertFalse(_sound_playable("random", None))

    def test_off_and_unknown_values_play_everywhere(self):
        for value in ("off", "bogus", ""):
            self.assertTrue(_sound_playable(value, "0.13.0"), value)
            self.assertTrue(_sound_playable(value, None), value)

    def test_mp3_sound_is_silent_on_old_firmware(self):
        self.assertIsNone(_pick_payment_sound("bitcoin", release="0.21.0"))

    def test_random_is_silent_on_old_firmware(self):
        offered = []
        def chooser(seq):
            offered.extend(seq)
            return seq[0]
        self.assertIsNone(_pick_payment_sound("random", chooser, release="0.21.0"))
        self.assertEqual(offered, [])

    def test_random_offers_mp3_on_new_firmware(self):
        offered = []
        def chooser(seq):
            offered.extend(seq)
            return seq[0]
        _pick_payment_sound("random", chooser, release="0.22.0")
        self.assertEqual(sorted(offered), ["bitcoin", "hungry", "oink", "squeal", "thunder"])


def _sounds_dir():
    """res/sounds/ of the app under test: next to the assets folder that the
    test runner puts on sys.path (absolute on desktop, relative on device)."""
    for p in sys.path:
        if p.endswith("com.lightningpiggy.displaywallet/assets"):
            return p[:-len("assets")] + "res/sounds/"
    return _SOUND_DIR


def _mp3_first_frame(path):
    """(MPEG version bits, layer bits, sample rate index, channel mode) of the
    first MP3 frame, skipping an ID3v2 tag. None if no frame sync is found."""
    with open(path, "rb") as f:
        head = f.read(10)
        start = 0
        if head[0:3] == b"ID3":
            start = 10 + ((head[6] << 21) | (head[7] << 14) | (head[8] << 7) | head[9])
        f.seek(start)
        b = f.read(4)
    if len(b) < 4 or b[0] != 0xFF or (b[1] & 0xE0) != 0xE0:
        return None
    return ((b[1] >> 3) & 3, (b[1] >> 1) & 3, (b[2] >> 2) & 3, b[3] >> 6)


class TestPaymentSoundFiles(unittest.TestCase):
    def test_mp3_sounds_are_16khz_mono_layer3(self):
        for name in _PAYMENT_SOUND_FILES.values():
            if not name.endswith(".mp3"):
                continue
            # MPEG-2 (version bits 2), layer III (layer bits 1), sample rate
            # index 2 = 16 kHz for MPEG-2, channel mode 3 = mono.
            self.assertEqual(_mp3_first_frame(_sounds_dir() + name), (2, 1, 2, 3), name)

    def test_mp3_sounds_read_with_the_framework_reader(self):
        try:
            from mpos.audio import mp3
        except ImportError:
            return  # framework older than 0.22.0: nothing to check
        for name in _PAYMENT_SOUND_FILES.values():
            if not name.endswith(".mp3"):
                continue
            info = mp3.get_info(_sounds_dir() + name)
            self.assertEqual((info["sample_rate"], info["channels"]), (16000, 1), name)
            self.assertTrue(info["duration_ms"] > 0, name)

    def test_every_sound_is_an_mp3(self):
        # MP3 keeps the app small (a WAV is about 8 times the size).
        for name in _PAYMENT_SOUND_FILES.values():
            self.assertTrue(name.endswith(".mp3"), name)

    def test_every_sound_has_a_picker_option(self):
        values = [v for _, v in PAYMENT_SOUND_OPTIONS]
        for value in _PAYMENT_SOUND_FILES:
            self.assertIn(value, values)

class _Output:
    def __init__(self, name, kind, buzzer_gain=None):
        self.name = name
        self.kind = kind
        if buzzer_gain is not None:
            self.buzzer_gain = buzzer_gain  # only MicroPythonOS 0.22.0+ outputs have it


class _Audio:
    """Stands in for the AudioManager class: a default output and an output list."""

    def __init__(self, outputs, default=None, default_raises=False):
        self.outputs = outputs
        self.default = default
        self.default_raises = default_raises

    def get_default_output(self):
        if self.default_raises:
            raise AttributeError("no get_default_output on this firmware")
        return self.default

    def find_output_by_kind(self, kind):
        for output in self.outputs:
            if output.kind == kind:
                return output
        return None


class TestPaymentSoundOutput(unittest.TestCase):
    def test_chosen_speaker_is_used(self):
        a = _Output("speaker A", "i2s")
        b = _Output("speaker B", "i2s")
        self.assertIs(_payment_sound_output(_Audio([a, b], default=b)), b)

    def test_chosen_buzzer_is_used_when_it_can_play_files(self):
        speaker = _Output("speaker", "i2s")
        buzzer = _Output("buzzer", "buzzer", buzzer_gain=800)
        self.assertIs(_payment_sound_output(_Audio([buzzer, speaker], default=buzzer)), buzzer)

    def test_buzzer_only_board_plays_on_new_firmware(self):
        buzzer = _Output("buzzer", "buzzer", buzzer_gain=800)
        self.assertIs(_payment_sound_output(_Audio([buzzer], default=buzzer)), buzzer)

    def test_chosen_buzzer_on_old_firmware_falls_back_to_speaker(self):
        speaker = _Output("speaker", "i2s")
        buzzer = _Output("buzzer", "buzzer")
        self.assertIs(_payment_sound_output(_Audio([buzzer, speaker], default=buzzer)), speaker)

    def test_buzzer_only_board_on_old_firmware_is_silent(self):
        buzzer = _Output("buzzer", "buzzer")
        self.assertIsNone(_payment_sound_output(_Audio([buzzer], default=buzzer)))

    def test_no_outputs_is_silent(self):
        self.assertIsNone(_payment_sound_output(_Audio([])))

    def test_failing_default_lookup_falls_back_to_speaker(self):
        speaker = _Output("speaker", "i2s")
        self.assertIs(_payment_sound_output(_Audio([speaker], default_raises=True)), speaker)

    def test_unknown_output_kind_falls_back_to_speaker(self):
        speaker = _Output("speaker", "i2s")
        other = _Output("bluetooth", "a2dp")
        self.assertIs(_payment_sound_output(_Audio([other, speaker], default=other)), speaker)


if __name__ == "__main__":
    unittest.main()
