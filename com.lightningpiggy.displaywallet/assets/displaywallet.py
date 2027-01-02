import sys
import time

import lvgl as lv

from mpos import Activity, add_focus_border, AppearanceManager, Intent, ConnectivityManager, MposKeyboard, NumberFormat, DisplayMetrics, SharedPreferences, SettingsActivity, TaskManager, WidgetAnimator, FontManager, get_foreground_app

from confetti import Confetti
from piggy_head_zoom import HeadZoom
from piggy_payment_effects import PaymentEffects
from fullscreen_qr import FullscreenQR
from payment import Payment, format_sats_as
import piggy_hero_camera
import piggy_hero_import
import wallet_cache

# Import wallet modules at the top so they're available when sys.path is restored
# This prevents ImportError when switching wallet types after the app has started
from lnbits_wallet import LNBitsWallet
from nwc_wallet import NWCWallet
from onchain_wallet import OnchainWallet
from wallet import ensure_lightning_prefix
import piggy_scan_checks
import piggy_i18n
from piggy_i18n import message, tr
import piggy_notifications

def _apply_screen_theme(screen):
    """Force an explicit screen bg that matches the app's main display colour —
    pure black in dark mode, pure white in light mode. Must set BOTH directions:
    once the explicit style is set it overrides LVGL's default-theme bg, so a
    dark→light toggle would leave a lingering black bg if we only set black."""
    if AppearanceManager.is_light_mode():
        screen.set_style_bg_color(lv.color_white(), lv.PART.MAIN)
    else:
        screen.set_style_bg_color(lv.color_black(), lv.PART.MAIN)


def _add_floating_back_button(screen, finish_callback):
    """Add a floating back-to-display button at bottom-right of a settings screen.
    Also tints the screen bg to match the active theme (pure black in dark mode,
    pure white in light mode) for consistency with the main wallet display."""
    _apply_screen_theme(screen)
    back_btn = lv.obj(screen)
    back_btn.set_size(50, 50)
    back_btn.align(lv.ALIGN.BOTTOM_RIGHT, 0, 0)
    back_btn.add_flag(lv.obj.FLAG.CLICKABLE)
    back_btn.add_flag(lv.obj.FLAG.FLOATING)
    back_btn.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
    back_btn.set_style_border_width(0, lv.PART.MAIN)
    back_btn.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
    back_btn.add_event_cb(lambda e: finish_callback(), lv.EVENT.CLICKED, None)
    add_focus_border(back_btn)
    back_icon = lv.label(back_btn)
    back_icon.set_text(lv.SYMBOL.NEW_LINE)
    back_icon.set_style_text_font(lv.font_montserrat_24, lv.PART.MAIN)
    back_icon.center()


def _migrate_legacy_symbol_denom(prefs):
    """One-shot migration: legacy ``"symbol"`` pref value → ``"₿ symbol"``.

    The denomination value used to be the cryptic string ``"symbol"`` (label
    "₿ sats" in the picker). The Customise → Balance Denomination row
    displayed the raw stored value as its secondary text — "symbol" with
    no glyph and no clue what mode it referred to. Renaming the value to
    ``"₿ symbol"`` (matching the visible label) lets the placeholder read
    cleanly.

    This helper is idempotent: a no-op for users already on the new value,
    for users who never used the symbol mode, and on every boot after the
    first migration. Returns True iff something was migrated (for tests).

    Multi-wallet: also migrates `balance_denomination_2` for symmetry —
    slot 2 is a post-0.4.1 feature so its pref couldn't have come from the
    old picker, but covering both keys keeps the migration robust to any
    future code path that might propagate the legacy value into slot 2.
    """
    editor = prefs.edit()
    migrated = False
    for key in ("balance_denomination", "balance_denomination_2"):
        if prefs.get_string(key) == "symbol":
            editor.put_string(key, "₿ symbol")
            migrated = True
            print("displaywallet: migrated {} 'symbol' -> '₿ symbol'".format(key))
    if migrated:
        editor.commit()
    return migrated


# --- Hero image density selection -----------------------------------------
# Hero art is authored for the classic 320x240 ("mdpi") screen at 80x100 px.
# Larger boards (e.g. the 480x320 3.5" panel) belong to a 1.5x density class
# ("hdpi"); pixel-perfect 120x150 art for it lives in res/drawable-hdpi/.
# Class selection uses the screen's SMALLER dimension so portrait/landscape
# variants of the same panel resolve identically.
# Screens of 480 px and up on the smaller side (e.g. the 800x480 4.3" panel)
# get the hero at 2x ("xhdpi"), with 160x200 art in res/drawable-xhdpi/.
HERO_BASE_W = 80
HERO_BASE_H = 100
_HDPI_MIN_DIMENSION = 300  # min(width, height) >= this -> hdpi class
_XHDPI_MIN_DIMENSION = 480  # min(width, height) >= this -> xhdpi hero art


def _hero_density_factor(width, height):
    """1.0 on classic (mdpi) screens, 1.5 on hdpi-class screens."""
    return 1.5 if min(width, height) >= _HDPI_MIN_DIMENSION else 1.0


def _hero_size_factor(width, height):
    """Scale of the hero over its 80x100 base: 1.0, 1.5, or 2.0 on
    xhdpi-class screens. Only the hero and the balance use the 2.0 step;
    other fonts keep the two steps of _hero_density_factor."""
    if min(width, height) >= _XHDPI_MIN_DIMENSION:
        return 2.0
    return _hero_density_factor(width, height)


# --- Density-aware font step -------------------------------------------------
# Built-in Montserrat sizes only (the firmware compiles 8..28), so hdpi-class
# screens step each header font up one notch rather than a true 1.5x. The
# transactions list keeps its tap-to-cycle default: 21 rows at the next size
# would overflow a 480 px tall screen.
_HDPI_FONT_STEP = {8: 10, 10: 12, 12: 14, 14: 16, 16: 20, 18: 24, 20: 24, 24: 28, 28: 28}
_BALANCE_UNDERLINE_Y = {1.0: 35, 1.5: 41}  # sits just under the balance number


def _density_font_size(base, factor):
    """Montserrat size to use for a base (mdpi) size at the given density."""
    if factor == 1.0:
        return base
    return _HDPI_FONT_STEP.get(base, base)


def _balance_underline_y(factor):
    return _BALANCE_UNDERLINE_Y.get(factor, 35)


def _screen_density_factor():
    return _hero_density_factor(DisplayMetrics.width(), DisplayMetrics.height())


def _density_font(base):
    """lv.font_montserrat_<n> for `base`, stepped up on hdpi screens."""
    size = _density_font_size(base, _screen_density_factor())
    return FontManager.getFont(size=size)


# --- Big balance on xhdpi screens --------------------------------------------
# The built-in fonts stop at 28 px, which is also the largest size of the
# transactions list. On xhdpi-class screens the balance number is drawn from
# a small font file instead (digits, separators and the bitcoin symbol only),
# so it stands out from the list at every list size. Pairs of (number, unit)
# sizes to try, largest first: the first one that ends left of the
# wallet-type icon is used.
_BIG_BALANCE_FONT_FILE = "res/fonts/montserrat-digits.ttf"
_BIG_BALANCE_SIZES = ((48, 28), (40, 24), (34, 20))
_BIG_BALANCE_Y = 4  # keeps the bitcoin symbol off the top edge
_BIG_BALANCE_UNDERLINE_Y = 58
_BIG_BALANCE_GAP = 4  # px kept clear between the unit and the wallet-type icon


def _load_big_balance_fonts(app_path):
    """[(number font, unit font), ...] for _BIG_BALANCE_SIZES, or an empty
    list on smaller screens and when the font file can't be loaded: the
    balance then uses the built-in fonts."""
    if _hero_size_factor(DisplayMetrics.width(), DisplayMetrics.height()) < 2.0:
        return []
    try:
        fonts = []
        for number_size, unit_size in _BIG_BALANCE_SIZES:
            font = FontManager.getFont(size=number_size, ttf=app_path + _BIG_BALANCE_FONT_FILE)
            # Letters and icons (the refresh symbol) come from the firmware.
            font.fallback = FontManager.getFont(size=28)
            fonts.append((font, getattr(lv, "font_montserrat_%d" % unit_size)))
        return fonts
    except Exception as e:
        print("displaywallet: no big balance font: {}".format(e))
        return []


def _first_fit(widths, limit):
    """Index of the first of `widths` that is at most `limit`, else the last."""
    for i, width in enumerate(widths):
        if width <= limit:
            return i
    return len(widths) - 1


# --- Transactions list text size ---------------------------------------------
# Tapping the list steps through these sizes; the choice is saved.
_PAYMENTS_FONT_SIZES = (10, 16, 24, 28)
_PAYMENTS_FONT_DEFAULT = 1  # index of 16 px
_PAYMENTS_FONT_PREF = "payments_font_size"


def _payments_font_index(prefs):
    """Index of the saved text size, or of the default when none is saved or
    the saved one isn't offered any more."""
    try:
        return _PAYMENTS_FONT_SIZES.index(int(prefs.get_string(_PAYMENTS_FONT_PREF, "")))
    except (ValueError, TypeError):
        return _PAYMENTS_FONT_DEFAULT


# --- Hero name fit -----------------------------------------------------------
# The hero name sits under the hero, right of the payments column and left of
# the settings gear when the gear shares its rows. Fonts to try, largest first,
# as mdpi base sizes (stepped up on hdpi screens like the other header fonts).
_HERO_NAME_FONT_BASES = (12, 10)
_HERO_NAME_GAP = 5  # px between the hero and the name, when there's room
_HERO_NAME_EDGE_MARGIN = 2  # px kept clear of the gear glyph or the screen edge


def _hero_name_y(height, hero_y2, screen_h):
    """Top of a `height` px name row: up to _HERO_NAME_GAP below the hero,
    but never running off the bottom of the screen."""
    space = screen_h - (hero_y2 + 1)
    gap = max(0, min(_HERO_NAME_GAP, (space - height) // 2))
    return min(hero_y2 + 1 + gap, screen_h - height)


def _hero_name_layout(widths, heights, hero_x1, hero_x2, hero_y2, left, gear, screen_w, screen_h):
    """Place the hero name label. `widths` and `heights` are the name's size
    in each candidate font, largest first. The rest are absolute pixel
    coordinates: `left` is the first free column right of the payments
    list, `gear` is the gear glyph's (x1, y1, y2). The right limit is the
    gear when the name's row overlaps the gear's rows, else the screen edge.
    Returns (font_index, x1, y1, width, dots): the largest font whose text
    fits, centred under the hero and slid left if it would pass the right
    limit. If no font fits, the smallest font with `dots` set and the full
    available width (LVGL then ends the text with "...")."""
    gear_x1, gear_y1, gear_y2 = gear
    placements = []
    for height in heights:
        y1 = _hero_name_y(height, hero_y2, screen_h)
        if y1 <= gear_y2 and y1 + height - 1 >= gear_y1:
            right = gear_x1 - _HERO_NAME_EDGE_MARGIN
        else:
            right = screen_w - 1 - _HERO_NAME_EDGE_MARGIN
        placements.append((y1, right))
    index = None
    for i, w in enumerate(widths):
        if w <= placements[i][1] - left + 1:
            index = i
            break
    dots = index is None
    if dots:
        index = len(widths) - 1
    y1, right = placements[index]
    width = max(1, right - left + 1) if dots else widths[index]
    x1 = (hero_x1 + hero_x2 + 1 - width) // 2
    if x1 + width - 1 > right:
        x1 = right - width + 1
    if x1 < left:
        x1 = left
    return index, x1, y1, width, dots


def _text_size(text, font):
    """(width, height) in px of `text` on one line in `font`."""
    p = lv.point_t()
    lv.text_get_size(p, text, font, 0, 0, 32767, lv.TEXT_FLAG.NONE)
    return p.x, p.y


# Hero art sizes, largest first: (scale over the 80x100 base, res folder).
_HERO_ART = ((2.0, "drawable-xhdpi"), (1.5, "drawable-hdpi"), (1.0, "drawable-mdpi"))


def _resolve_hero_src(icon_path, hero, factor, path_exists):
    """Pick the hero PNG and LVGL zoom (256 = 1.0x) for a density factor.

    Prefers art authored for the screen's own density class (rendered
    unscaled). When a hero has no art at that size, falls back to the next
    smaller size upscaled at runtime: slightly soft, but the mascot keeps
    its intended proportion on big screens instead of rendering as a
    postage stamp. The mdpi file is the baseline and is never probed.
    `path_exists` is injected for testability; it receives the path
    WITHOUT the LVGL "M:" driver prefix (that prefix is for the image
    decoder, not the filesystem).
    """
    for art_factor, folder in _HERO_ART:
        if art_factor > factor:
            continue
        src = icon_path + "res/" + folder + "/hero_" + hero + ".png"
        if art_factor == 1.0:
            return src, int(256 * factor)
        fs_path = src[2:] if src.startswith("M:") else src
        if path_exists(fs_path):
            return src, int(256 * factor / art_factor)


def _hero_pivot(factor, zoom):
    """Centre of the source image _resolve_hero_src picked, for set_pivot()
    (an upscaled fallback must scale around its own centre)."""
    scale = factor * 256 / zoom
    return int(HERO_BASE_W * scale) // 2, int(HERO_BASE_H * scale) // 2


# --- Hero image choices ------------------------------------------------------
# The Hero Image picker shows the characters under these section headings, in
# this order, with "None" last. Each option is (label, value): the value is
# what the per-slot `hero_image` pref stores and names the art in
# res/drawable-mdpi/hero_<value>.png (80x100) and res/drawable-hdpi/ (120x150).
# Existing values must never change, or saved choices stop resolving.
HERO_SECTIONS = [
    ("Lightning Piggy", [
        ("Lightning Piggy", "lightningpiggy"),
        ("Lightning Piggy Love", "lightningpiggy_love"),
        ("McPiggy", "mcpiggy"),
        ("McPiggy Drive Through", "mcpiggy_drive_through"),
        ("Lightning Piggy Logo", "logo"),
    ]),
    (message("Family"), [
        ("Lightning Chicken", "chicken"),
        ("Lightning Dino", "dino"),
        ("Lightning Dog", "dog"),
        ("Lightning Honey Badger", "honey_badger"),
        ("Lightning Lion", "lion"),
        ("Lightning Llama", "llama"),
        ("Lightning Penguin", "lightningpenguin"),
        ("Lightning Squirrel", "squirrel"),
    ]),
    # Partnership heroes: Kiki & Rufus by Ubel Owl Studios, and FF2K.
    (message("Friends"), [
        ("Kiki", "kiki"),
        ("Rufus", "rufus"),
        ("Toby", "toby"),
        ("Ubel Owl", "ubel_owl"),
        ("Fart Face 2000 (FF2K)", "lightningpiggy_ff2k"),
    ]),
    # Named as in the story, in the order they appear there:
    # https://lightningpiggy.com/about/origin-story/
    (message("Origin Story"), [
        ("Hodlnaut", "hodlnaut"),
        ("Schifty", "schifty"),
        ("Craig", "craig"),
        ("White Rabbit", "white_rabbit"),
        ("Satoshi", "satoshi"),
        ("Hal", "hal"),
        ("Torogoz", "torogoz"),
    ]),
]
HERO_OPTIONS = [option for _, options in HERO_SECTIONS for option in options] + [(message("None"), "none")]

# A picture of the user's own, picked from the SD card or the device's
# storage (see piggy_hero_import). The per-slot `hero_custom` pref holds the
# path of the imported copy; `hero_image` is CUSTOM_HERO_VALUE while it shows.
CUSTOM_HERO_VALUE = "custom"
CUSTOM_HERO_LABEL = message("Your image")
CUSTOM_HERO_KEY = "hero_custom"


def _hero_label(value):
    """Picker label for a stored `hero_image` value (the value itself if unknown)."""
    if value == CUSTOM_HERO_VALUE:
        return tr(CUSTOM_HERO_LABEL)
    for label, option_value in HERO_OPTIONS:
        if option_value == value:
            return tr(label)
    return value


def _hero_cycle(base, has_custom):
    """Order of tap-to-cycle on the main display: `base` (the picker's
    order, DisplayWallet.HERO_CYCLE), with the user's own image before
    "None" when the slot has one."""
    cycle = list(base)
    if has_custom:
        cycle.insert(cycle.index("none") if "none" in cycle else len(cycle), CUSTOM_HERO_VALUE)
    return cycle


def _custom_hero_path(prefs, suffix):
    """The slot's imported hero file, or None if it has none. An empty path
    must not reach os.stat: on the ESP32 an empty path is the root folder."""
    path = prefs.get_string(CUSTOM_HERO_KEY + suffix)
    if path and DisplayWallet._asset_exists(path):
        return path
    return None


def _shown_hero(prefs, suffix):
    """The hero value the slot actually shows: its own image falls back to
    the default hero once the imported file is gone."""
    hero = prefs.get_string("hero_image" + suffix, "lightningpiggy")
    if hero == CUSTOM_HERO_VALUE and _custom_hero_path(prefs, suffix) is None:
        return "lightningpiggy"
    return hero


CHOOSE_IMAGE_TEXT = message("Choose image...")
TAKE_PHOTO_TEXT = message("Take a photo")
LOADING_IMAGE_TEXT = message("Loading image...")
SAVING_PHOTO_TEXT = message("Saving photo...")
# Screen loads slide for 500 ms; the import waits until this one is done.
IMPORT_DELAY_MS = 700
MSG_PICK_A_FILE = message("Tap a PNG or JPEG file to select it, then tap Confirm.")
MSG_NO_FILE_PICKER = message("Choosing your own image needs a newer MicroPythonOS. "
                      "Update the firmware with the OSUpdate app.")


def _custom_hero_zoom(box_w, image_w):
    """LVGL zoom (256 = 1.0x) that fits an imported hero to the hero box:
    1.0x unless the screen's hero size changed since the import."""
    if image_w <= 0:
        return 256
    return 256 * box_w // image_w


# --- Payment sound effects ---------------------------------------------------
# Played through the board's speaker (see _payment_sound_output) when a payment lands,
# alongside the confetti. Value is a single device-wide pref, `payment_sound`:
# "off" (default), one of the sounds, or "random" (any of them). Sound files live in res/sounds/;
# see res/sounds/CREDITS.md for their licenses.
# Payment animation: what a received payment shows. Device-wide pref
# `payment_animation`: "none", "confetti", or one of the effects of
# piggy_payment_effects.py. Unset and unknown values show the default, so a
# stale pref never silences it.
PAYMENT_ANIMATION_DEFAULT = "lightning"
PAYMENT_ANIMATION_OPTIONS = [
    (message("None"), "none"),
    (message("Lightning strikes"), "lightning"),
    (message("Bubbles"), "bubbles"),
    (message("Graffiti"), "graffiti"),
    (message("Confetti"), "confetti"),
]
_PAYMENT_EFFECTS = ("lightning", "bubbles", "graffiti")


def _payment_animation_enabled(setting):
    return setting != "none"


PAYMENT_SOUND_OPTIONS = [
    ("Off", "off"),
    (message("Pig Oink"), "oink"),
    (message("Pig Squeal"), "squeal"),
    (message("Hungry Pig"), "hungry"),
    ("Biiiit... cooooin!", "bitcoin"),
    (message("Thunder"), "thunder"),
    (message("Random"), "random"),
]
_PAYMENT_SOUND_FILES = {
    "oink": "pig_oink.mp3",
    "squeal": "pig_squeal.mp3",
    "hungry": "pig_hungry.mp3",
    "bitcoin": "bitcoin_shout.mp3",
    "thunder": "thunder.mp3",
}
_SOUND_DIR = "apps/com.lightningpiggy.displaywallet/res/sounds/"

# A sound can bring a head zoom (see piggy_head_zoom.py) instead of confetti,
# or instead of the default animation while no animation was chosen,
# as long as the sound itself: the picture in res/drawable-mdpi/ and its size,
# the places
# in it (the head's centre, the mouth's centre, and the sizes around the mouth
# of the opening that shows only its inside and of the close-up without any
# see-through pixels), and the sound's length in ms.
_PAYMENT_SOUND_ZOOM = {
    "bitcoin": {
        "image": "zoom_bitcoin_shout.png",
        "size": (222, 358),
        "centre": (111, 179),
        "mouth": (114, 250),
        "opening": (58, 39),
        "closeup": (150, 100),
        "duration": 8665,
    },
}

# MP3 sounds need MicroPythonOS 0.22.0 or later, the first release with an
# MP3 decoder. On older firmware the picker asks for a firmware update
# instead of selecting one, and Random leaves them out (with every sound an
# MP3, Random itself then asks for the update too).
MP3_MIN_RELEASE = (0, 22, 0)


def _release_tuple(release):
    """(major, minor, patch) from a release string such as "0.22.0" or
    "0.23.1-dev". Missing or unreadable parts count as 0."""
    parts = []
    for part in str(release or "").split(".")[:3]:
        digits = ""
        for c in part:
            if not c.isdigit():
                break
            digits += c
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _os_release():
    """The running MicroPythonOS release string, or None if unknown."""
    try:
        from mpos import BuildInfo
        return BuildInfo.version.release
    except Exception:
        return None


def _sound_playable(value, release):
    """False for a sound this firmware cannot play: an MP3 sound before
    MP3_MIN_RELEASE (an unknown release counts as older), or Random when
    none of the sounds can play. Off and unknown values are always fine."""
    if value == "random":
        return any(_sound_playable(v, release) for v in _PAYMENT_SOUND_FILES)
    name = _PAYMENT_SOUND_FILES.get(value)
    if not name or not name.endswith(".mp3"):
        return True
    return _release_tuple(release) >= MP3_MIN_RELEASE


def _payment_sound_label(value):
    """Human-readable picker label for a `payment_sound` pref value."""
    for label, v in PAYMENT_SOUND_OPTIONS:
        if v == value:
            return tr(label)
    return tr("Off")


def _payment_sound_output(audio):
    """The audio output a payment sound plays on, or None for silence.

    `audio` is the AudioManager class. The output chosen in Settings > Audio
    is used when it can play a sound file: an i2s speaker, or a piezo buzzer
    on MicroPythonOS 0.22.0 and later, which plays files on a buzzer and is
    recognised by the buzzer_gain setting its outputs gained in that same
    release. Otherwise the first i2s output is used, as before 0.22.0.
    """
    try:
        chosen = audio.get_default_output()
    except Exception:
        chosen = None
    if chosen is not None:
        kind = getattr(chosen, "kind", None)
        if kind == "i2s":
            return chosen
        if kind == "buzzer" and hasattr(chosen, "buzzer_gain"):
            return chosen
    return audio.find_output_by_kind("i2s")


def _resolve_payment_sound(setting, choice=None, release=None):
    """The `payment_sound` value for one payment: "random" becomes one of
    the sounds this firmware can play ("off" if none can), anything else is
    returned unchanged.

    `choice` is the picker used for "random" (defaults to random.choice);
    injected so tests can pin the outcome. `release` is the MicroPythonOS
    release to check MP3 support against (defaults to the running one).
    """
    if setting != "random":
        return setting
    if release is None:
        release = _os_release()
    if choice is None:
        import random
        choice = random.choice
    playable = sorted(v for v in _PAYMENT_SOUND_FILES if _sound_playable(v, release))
    if not playable:
        return "off"
    return choice(playable)


def _pick_payment_sound(setting, choice=None, release=None):
    """Map the `payment_sound` pref to a sound filename, or None for silence.

    "random" picks one sound, see _resolve_payment_sound. Unknown values are
    treated as "off" so a stale/typo'd pref never crashes the payment path.
    """
    # `release` is the MicroPythonOS release to check MP3 support against
    # (defaults to the running one); a sound it cannot play means silence.
    if release is None:
        release = _os_release()
    setting = _resolve_payment_sound(setting, choice, release)
    if not _sound_playable(setting, release):
        return None
    name = _PAYMENT_SOUND_FILES.get(setting)
    return (_SOUND_DIR + name) if name else None


def _background_oink():
    """An explicit opt-in, independent of the foreground sound picker."""
    TaskManager.create_task(_oink_when_quiet())


async def _oink_when_quiet():
    """Three oinks, unless something else keeps playing. On a board with both
    a buzzer and a speaker, MicroPythonOS plays its own short tune for the
    notification: it has just been started in another thread, so give it a
    moment to begin and then let it finish."""
    from mpos import AudioManager
    try:
        path = _pick_payment_sound("oink")
        output = _payment_sound_output(AudioManager)
        if not (output and output.kind == "i2s" and path):
            return
        # An alert must not interrupt another app or fight the OS buzzer.
        active = getattr(AudioManager, "get_active_player", None)
        for _ in range(15):
            await TaskManager.sleep(0.2)
            if not (active and active()):
                break
        else:
            return
        player = AudioManager.player(file_path=path, output=output,
                                     stream_type=AudioManager.STREAM_NOTIFICATION)
        player.set_repeat(3)
        player.start()
    except Exception as e:
        print("Payment sound unavailable:", type(e).__name__)


def _slot_suffix(slot):
    """Suffix appended to per-slot pref keys: '' for slot 1 (preserves
    backward-compat with single-wallet builds — slot 1 keeps using
    `wallet_type`, `lnbits_url`, etc.) and '_2' for slot 2."""
    return "_2" if str(slot) == "2" else ""


def _resolve_denom_key(setting, default="balance_denomination"):
    """Pick the slot-aware balance-denomination pref key out of a setting
    dict. `CustomiseSettingsActivity` populates `setting["key"]` with the
    slot-aware key (`balance_denomination` for slot 1,
    `balance_denomination_2` for slot 2). `DenominationSettingsActivity`
    routes its read/write through this so it doesn't accidentally hardcode
    slot 1 — that bug (slot-2 saves landing in slot 1's key) shipped in
    an early multi-wallet draft and was caught on-device.

    Falls back to the unsuffixed key when no setting is passed (legacy
    callers / tests of bare instances)."""
    return (setting or {}).get("key") or default


# Human-readable display names for wallet_type values. Used in the
# "Switch to <other>" button on the main Settings screen so users see
# "Switch to Lightning" instead of "Switch to nwc". Both NWC and LNBits
# are Lightning under the hood — collapsing them into a single
# "Lightning" label keeps the switch button focused on the user-visible
# distinction (Lightning vs On-chain) rather than the back-end protocol.
# Unknown values pass through unchanged.
_WALLET_TYPE_DISPLAY = {
    "nwc": "Lightning",
    "lnbits": "Lightning",
    "onchain": message("On-chain"),
}


def _friendly_wallet_type(wt):
    return tr(_WALLET_TYPE_DISPLAY[wt]) if wt in _WALLET_TYPE_DISPLAY else wt


# Slot-specific wallet-type radio options.
#
# Design rule: there are only two kinds of wallet a user can hold — Lightning
# (LNBits / Nostr Wallet Connect) and On-chain. The two slots are dedicated:
# slot 1 is the Lightning wallet (user picks the protocol — LNBits or NWC);
# slot 2 is the On-chain wallet. This eliminates ambiguity in the Switch
# button (always "Switch to <opposite category>") and rules out the failure
# mode where a user ends up with two Lightning wallets and no on-chain
# visibility (or vice versa). Multi-wallet is a new feature, so we don't
# carry forward any defensive "preserve current value" logic for users who
# might have had on-chain on slot 1 in an interim build.
_WALLET_TYPE_OPTIONS_SLOT1 = [
    ("LNBits", "lnbits"),
    ("Nostr Wallet Connect", "nwc"),
]
_WALLET_TYPE_OPTIONS_SLOT2 = [
    (message("On-chain (xpub or Bitcoin address)"), "onchain"),
]

# Privacy nudge shown beneath the Wallet Type radio on the slot-2
# (on-chain) settings page. Renders via the MPOS SettingActivity's
# `note` field (added in MicroPythonOS#155); older firmwares without
# the note field ignore it silently — the radio label change above
# is the load-bearing UX, the note is the explanation.
_SLOT2_WALLET_TYPE_NOTE = message(
    "Tip: an xpub is more private than reusing a single address. With an "
    "xpub, the wallet derives a fresh receive address per payment so the "
    "people paying you can't see your full balance or each other's amounts; "
    "with a single address, every payment shares the same on-chain record."
)


def _should_show_wallet_setting(setting):
    """Conditionally show wallet-specific settings based on this slot's
    wallet_type. The slot comes from the setting dict (parent populates
    `_slot` when constructing a slot-specific WalletSettingsActivity)."""
    slot = setting.get("_slot", 1)
    suffix = _slot_suffix(slot)
    prefs = SharedPreferences("com.lightningpiggy.displaywallet")
    wallet_type = prefs.get_string("wallet_type" + suffix)
    # Strip the slot suffix from the key for prefix-matching against the
    # wallet-type branches (so `lnbits_url_2` still matches `lnbits_`).
    key = setting["key"]
    if suffix and key.endswith(suffix):
        key_base = key[:-len(suffix)]
    else:
        key_base = key
    if wallet_type != "lnbits" and key_base.startswith("lnbits_"):
        return False
    if wallet_type != "nwc" and key_base.startswith("nwc_"):
        return False
    if wallet_type != "onchain" and key_base.startswith("onchain_"):
        return False
    return True


def _slot_credentials_present(prefs, slot):
    """True iff `slot` has both a wallet_type AND the credentials its type
    requires to actually run. Per-type required fields:
        lnbits  → url + readkey   (LN address is optional)
        nwc     → nwc_url         (LN address is optional)
        onchain → xpub OR address (stored in `onchain_xpub`; blockbook_url
                                   defaults; receive addr is optional)
    The `wallet_type<slot>` pref alone isn't enough: opening Wallet 2
    settings pre-seeds wallet_type_2 = "onchain" before the user enters an
    xpub, so a slot can have a type but no credentials."""
    s = _slot_suffix(slot)
    wt = prefs.get_string("wallet_type" + s)
    if wt == "lnbits":
        return (bool(prefs.get_string("lnbits_url" + s))
                and bool(prefs.get_string("lnbits_readkey" + s)))
    if wt == "nwc":
        return bool(prefs.get_string("nwc_url" + s))
    if wt == "onchain":
        return bool(prefs.get_string("onchain_xpub" + s))
    return False


def _translate_rows(rows):
    # Only declared UI labels. Placeholders can also hold user-entered
    # names, addresses and keys, so translate static hints at their source.
    for row in rows:
        row["title"] = tr(row["title"])
        if row.get("ui_options"):
            row["ui_options"] = [(tr(label), value) for label, value in row["ui_options"]]


class WalletSettingsActivity(SettingsActivity):
    """Sub-settings screen for wallet configuration. `_slot` in the parent's
    setting dict selects slot 1 (default, unsuffixed keys) or slot 2 (_2)."""
    def onCreate(self):
        extras = self.getIntent().extras or {}
        self.prefs = extras.get("prefs")
        parent_setting = extras.get("setting") or {}
        self.slot = parent_setting.get("_slot", 1)
        s = _slot_suffix(self.slot)
        # Whether this slot already had a runnable wallet when settings opened.
        # If it goes from unconfigured -> configured during this session (the
        # user just *added* a wallet here), onResume makes it the active slot
        # so the device opens into the new wallet (see _maybe_activate_added_wallet).
        self._slot_was_configured = _slot_credentials_present(self.prefs, self.slot)
        # Optional callback passed from the parent settings dict. Used by the
        # three "Optional ... Address" overrides (LNBits / NWC / onchain) to
        # trigger an immediate QR redraw on save — without this the new value
        # is written to prefs but the home-screen QR keeps showing the old
        # one until the app is fully closed and reopened. Matches the pattern
        # CustomiseSettingsActivity uses for denomination + hero_image.
        callbacks = parent_setting.get("_callbacks") or {}
        static_cb = callbacks.get("static_receive_code")
        # Slot 1 = free choice (LNBits / NWC). Slot 2 = on-chain only — the
        # single supported multi-wallet shape is "Lightning + On-chain".
        # Pre-seed two slot-2 prefs so the screen is ready-to-fill the first
        # time the user opens it:
        #   - wallet_type_2 = "onchain" → the lone radio shows pre-selected
        #     instead of forcing the user to tap the only available option.
        #   - onchain_blockbook_url_2 = Trezor default → the Blockbook field
        #     placeholder is replaced with a working value; the user only
        #     has to paste an xpub to be done.
        # Critically: NEITHER pre-seed counts as "wallet configured" —
        # `_slot_has_credentials` checks `onchain_xpub<s>` exclusively, so
        # the main settings row stays "Add an on-chain wallet" until the
        # user actually enters an xpub or a single Bitcoin address. The
        # pref key is named `onchain_xpub` for backward compat — its
        # contents can also be a plain address (auto-detected at wallet
        # construction time via `classify_credential` in onchain_wallet).
        if str(self.slot) == "2":
            wallet_type_options = _WALLET_TYPE_OPTIONS_SLOT2
            editor = self.prefs.edit()
            dirty = False
            if not self.prefs.get_string("wallet_type" + s):
                editor.put_string("wallet_type" + s, "onchain")
                dirty = True
            if not self.prefs.get_string("onchain_blockbook_url" + s):
                editor.put_string("onchain_blockbook_url" + s,
                                  OnchainWallet.DEFAULT_BLOCKBOOK_URL)
                dirty = True
            if dirty:
                editor.commit()
        else:
            wallet_type_options = _WALLET_TYPE_OPTIONS_SLOT1
        # Slot-2's wallet type radio gets a privacy nudge below it
        # explaining why xpub is preferable to a single reused address.
        # Slot 1 doesn't need it — neither LNBits nor NWC are address-
        # reuse-shaped — and the framework's `note` field is harmless
        # when absent.
        wallet_type_setting = {
            "title": "Wallet Type", "key": "wallet_type" + s, "ui": "radiobuttons",
            "ui_options": wallet_type_options,
            "_slot": self.slot,
        }
        if str(self.slot) == "2":
            wallet_type_setting["note"] = tr(_SLOT2_WALLET_TYPE_NOTE)
        self.settings = [
            wallet_type_setting,
            {"title": "LNBits URL", "key": "lnbits_url" + s,
             "placeholder": "https://demo.lnbits.com", "should_show": _should_show_wallet_setting, "_slot": self.slot},
            {"title": "LNBits Read Key", "key": "lnbits_readkey" + s,
             "placeholder": "fd92e3f8168ba314dc22e54182784045", "should_show": _should_show_wallet_setting, "_slot": self.slot},
            {"title": "Lightning Address", "key": "lnbits_static_receive_code" + s,
             "placeholder": tr("Will be fetched if empty."), "should_show": _should_show_wallet_setting, "_slot": self.slot,
             "changed_callback": static_cb},
            {"title": "Nostr Wallet Connect", "key": "nwc_url" + s,
             "placeholder": "nostr+walletconnect://69effe7b...", "should_show": _should_show_wallet_setting, "_slot": self.slot},
            {"title": "Lightning Address", "key": "nwc_static_receive_code" + s,
             "placeholder": tr("Optional if present in NWC URL."), "should_show": _should_show_wallet_setting, "_slot": self.slot,
             "changed_callback": static_cb},
            {"title": "xpub or Bitcoin Address", "key": "onchain_xpub" + s,
             "placeholder": tr("zpub6rF... or bc1q..."), "should_show": _should_show_wallet_setting, "_slot": self.slot},
            {"title": "Blockbook URL", "key": "onchain_blockbook_url" + s,
             "placeholder": "https://btc1.trezor.io", "should_show": _should_show_wallet_setting, "_slot": self.slot},
            {"title": "Optional Fixed Receive Address", "key": "onchain_static_receive_code" + s,
             "placeholder": tr("Auto-rotates if empty."), "should_show": _should_show_wallet_setting, "_slot": self.slot,
             "changed_callback": static_cb},
        ]
        _translate_rows(self.settings)
        piggy_scan_checks.add_scan_checks(self.settings, s)
        screen = lv.obj()
        screen.set_style_pad_all(DisplayMetrics.pct_of_width(2), lv.PART.MAIN)
        screen.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        screen.set_style_border_width(0, lv.PART.MAIN)
        self.setContentView(screen)

    def onResume(self, screen):
        super().onResume(screen)
        self._lock_nwc_ln_address()
        _add_floating_back_button(screen, self.finish)
        self._maybe_activate_added_wallet()

    def _lock_nwc_ln_address(self):
        """When the NWC URL carries a lud16 lightning address, show it in the
        Optional LN Address row and grey the row out: that address is the one
        the wallet receives on. Without a lud16 the row stays editable."""
        s = _slot_suffix(self.slot)
        if self.prefs.get_string("wallet_type" + s) != "nwc":
            return
        lud16 = wallet_cache.nwc_url_lud16(self.prefs.get_string("nwc_url" + s))
        if not lud16:
            return
        for setting in self.settings:
            if setting.get("key") != "nwc_static_receive_code" + s:
                continue
            cont = setting.get("cont")
            value_label = setting.get("value_label")
            if cont is None or value_label is None:
                continue
            value_label.set_text(lud16)
            cont.add_state(lv.STATE.DISABLED)
            cont.set_style_opa(lv.OPA._50, lv.PART.MAIN)

    def _maybe_activate_added_wallet(self):
        """If the user just added a wallet to this slot (it transitioned from
        unconfigured to configured during this settings session), make it the
        active wallet slot so the device opens into the newly-added wallet
        instead of the previously-active one. Editing an already-configured
        slot does NOT switch the active wallet."""
        now_configured = _slot_credentials_present(self.prefs, self.slot)
        if now_configured and not self._slot_was_configured:
            if self.prefs.get_string("active_wallet_slot", "1") != str(self.slot):
                editor = self.prefs.edit()
                editor.put_string("active_wallet_slot", str(self.slot))
                editor.commit()
                print("Newly-added wallet in slot {} is now the active wallet".format(self.slot))
        self._slot_was_configured = now_configured


class _AppThemeView:
    """Minimal prefs-like view for AppearanceManager.init() — lets us force
    theme_light_dark to a specific value while preserving the OS primary color,
    without touching OS prefs on disk. Only exposes get_string() because that's
    all AppearanceManager.init() reads."""
    def __init__(self, theme_light_dark, primary_color):
        self._data = {
            "theme_light_dark": theme_light_dark,
            "theme_primary_color": primary_color,
        }

    def get_string(self, key, default=None):
        return self._data.get(key, default)


def _apply_displaywallet_theme(app_prefs):
    """Apply the effective Light/Dark theme for displaywallet.

    If the app has a local `theme_override` pref ("light"/"dark"), that wins
    and is applied via a synthesised prefs view — OS prefs on disk are NEVER
    modified. Otherwise the OS setting is applied verbatim.
    """
    override = app_prefs.get_string("theme_override", "")
    os_prefs = SharedPreferences("com.micropythonos.settings")
    if override in ("light", "dark"):
        primary_color = os_prefs.get_string("theme_primary_color", AppearanceManager.DEFAULT_PRIMARY_COLOR)
        AppearanceManager.init(_AppThemeView(override, primary_color))
    else:
        AppearanceManager.init(os_prefs)


def _customise_row_label(prefs, setting):
    """The current value for a Customise row that opens a picker or toggles in
    place, read from the prefs, or None to keep the row's placeholder."""
    key = setting.get("key") or ""
    if key == "payment_sound":
        return _payment_sound_label(prefs.get_string("payment_sound", "off"))
    if key.startswith("balance_denomination"):
        return tr(prefs.get_string(key, "sats"))
    if key == "theme_override":
        return {"light": tr("Light"), "dark": tr("Dark")}.get(prefs.get_string("theme_override", ""))
    return None


def _screen_lock_label(prefs):
    """What the Screen Lock row in Settings shows for the saved value."""
    if prefs.get_string("screen_lock", "off") == "on":
        return tr("On - tapping disabled")
    return tr("Off - tapping changes display")


def _combined_balance_label(prefs):
    """What the Combined Balance row in Settings shows for the saved value."""
    if prefs.get_string("combined_balance", "off") == "on":
        return tr("On - Lightning + On-chain")
    return tr("Off - separate balances")


def _wallet_row_label(prefs, slot):
    """What the Wallet row in Settings shows: the slot's wallet type."""
    return _friendly_wallet_type(prefs.get_string("wallet_type" + _slot_suffix(slot), tr("not configured")))


class CustomiseSettingsActivity(SettingsActivity):
    """Sub-settings screen for display customisation."""

    def onCreate(self):
        extras = self.getIntent().extras or {}
        self.prefs = extras.get("prefs")
        # Callbacks are passed via the setting dict from the parent
        setting = extras.get("setting") or {}
        callbacks = setting.get("_callbacks") or {}
        # Theme row shows the effective mode. If the app has a local override
        # set, use that; otherwise show whatever the OS theme resolves to.
        # (Using a literal map because MicroPython's str lacks .capitalize().)
        override = self.prefs.get_string("theme_override", "")
        theme_display = {"light": tr("Light"), "dark": tr("Dark")}
        if override in theme_display:
            theme_label = theme_display[override]
        else:
            theme_label = tr("Light") if AppearanceManager.is_light_mode() else tr("Dark")
        # Hero image and balance denomination are per-wallet-slot so the user
        # can keep their savings wallet on "₿" + Penguin while spending wallet
        # is "sats" + Piggy without one overwriting the other.
        active_slot = self.prefs.get_string("active_wallet_slot", "1")
        s = _slot_suffix(active_slot)
        hero_key = "hero_image" + s
        denom_key = "balance_denomination" + s
        # Custom picker (not the stock radio screen) so the characters can sit
        # under section headings with a preview of the chosen one. See
        # HeroImageSettingsActivity and HERO_SECTIONS.
        hero_setting = {
            "title": "Hero Image", "key": hero_key, "ui": "activity",
            "activity_class": HeroImageSettingsActivity,
            "placeholder": _hero_label(_shown_hero(self.prefs, s)),
            "changed_callback": callbacks.get("hero_image"),
        }
        # Optional free-text label rendered below the hero image (e.g.
        # "Savings", "Spending", "Sock drawer"). Per-slot so each wallet
        # can carry its own name. Placeholder shows the current value
        # if any, otherwise "(none)" — same pattern as Balance Denomination
        # / hero image labels. Live-redraws via the changed_callback
        # without needing an app restart.
        hero_name_key = "hero_name" + s
        hero_name_setting = {
            "title": "Hero Name", "key": hero_name_key,
            "placeholder": self.prefs.get_string(hero_name_key) or tr("(none)"),
            "changed_callback": callbacks.get("hero_name"),
        }
        # Per-slot count of transactions to fetch + render. Range 1..42 via
        # an MPOS slider (`ui: "slider"` + `min`/`max`) — visual + tappable,
        # no keyboard required. The slider widget enforces the range
        # natively; the `_on_payments_to_show_changed` callback still
        # clamps as defence-in-depth so a future change to the stored
        # value via another code path can't escape the bounds. Default 21
        # shows a full screen of transactions out of the box; users who
        # want a shorter list can dial it down, and up to 42 scroll. Save
        # persists the slider's integer value as a string.
        payments_to_show_key = "payments_to_show" + s
        payments_to_show_setting = {
            "title": "Transactions Shown", "key": payments_to_show_key,
            "ui": "slider",
            "min": 1,
            "max": DisplayWallet.PAYMENTS_TO_SHOW_MAX,
            "default_value": "21",
            "changed_callback": callbacks.get("payments_to_show"),
        }
        # Custom picker (not the stock radio screen) so a tap samples the
        # sound immediately: the stock InputActivity only reports the value
        # after Save, which makes a sound picker feel dead. See
        # PaymentSoundSettingsActivity.
        payment_sound_setting = {
            "title": "Payment Sound", "key": "payment_sound", "ui": "activity",
            "activity_class": PaymentSoundSettingsActivity,
            "placeholder": _payment_sound_label(self.prefs.get_string("payment_sound", "off")),
            "changed_callback": callbacks.get("payment_sound"),
        }
        payment_animation_setting = {
            "title": "Payment Animation", "key": "payment_animation", "ui": "radiobuttons",
            "ui_options": PAYMENT_ANIMATION_OPTIONS,
            "default_value": PAYMENT_ANIMATION_DEFAULT,
            "changed_callback": callbacks.get("payment_animation"),
        }
        self.settings = [
            {"title": "Balance Denomination", "key": denom_key, "ui": "activity",
             "activity_class": DenominationSettingsActivity,
             "placeholder": tr(self.prefs.get_string(denom_key, "sats")),
             "changed_callback": callbacks.get("denomination")},
            hero_setting,
            hero_name_setting,
            {"title": "Theme", "key": "theme_override", "activity_class": True,
             "placeholder": theme_label},
            payments_to_show_setting,
            payment_sound_setting,
            payment_animation_setting,
        ]
        if piggy_notifications.NotificationManager is not None:
            self.settings.append({
                "title": "Background Payments", "key": "background_payments",
                "ui": "radiobuttons", "ui_options": piggy_notifications.OPTIONS,
                "changed_callback": callbacks.get("background_payments"),
                "default_value": "off",
            })
        _translate_rows(self.settings)
        screen = lv.obj()
        screen.set_style_pad_all(DisplayMetrics.pct_of_width(2), lv.PART.MAIN)
        screen.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        screen.set_style_border_width(0, lv.PART.MAIN)
        self.setContentView(screen)

    def startSettingActivity(self, setting):
        """Inline toggle for Theme (Light ↔ Dark). Writes only to the app's own
        prefs — OS-level theme is never modified, so other apps keep the
        user's OS preference."""
        if setting.get("key") == "theme_override":
            # Determine current effective mode and flip it.
            current_override = self.prefs.get_string("theme_override", "")
            if current_override in ("light", "dark"):
                currently_light = (current_override == "light")
            else:
                currently_light = AppearanceManager.is_light_mode()
            new_value = "dark" if currently_light else "light"
            editor = self.prefs.edit()
            editor.put_string("theme_override", new_value)
            editor.commit()
            # Update the label synchronously FIRST, before the theme reinit has
            # any chance to disturb the widget state.
            value_label = setting.get("value_label")
            if value_label:
                value_label.set_text({"light": tr("Light"), "dark": tr("Dark")}[new_value])
            # Defer theme reinit to the next LVGL tick so the current click
            # event finishes cleanly before LVGL re-themes everything. Calling
            # lv.theme_default_init() from inside an event handler causes the
            # setting row's click handlers to misbehave on subsequent taps.
            # Also re-tint the active screen's bg — the explicit style set by
            # _apply_screen_theme doesn't change automatically when the theme
            # reinits, so a dark→light flip would leave the old bg behind.
            prefs = self.prefs
            def _retheme(*args):
                _apply_displaywallet_theme(prefs)
                _apply_screen_theme(lv.screen_active())
            lv.async_call(_retheme, None)
        else:
            super().startSettingActivity(setting)

    def onResume(self, screen):
        # MicroPythonOS rebuilds the rows each time this screen comes back,
        # and a row that opens a picker shows its placeholder. Read those
        # from the prefs again, so a choice made in a picker (or a Theme
        # flip before it) shows here.
        for setting in self.settings:
            label = _customise_row_label(self.prefs, setting)
            if label is not None:
                setting["placeholder"] = label
        super().onResume(screen)
        _add_floating_back_button(screen, self.finish)


class MainSettingsActivity(SettingsActivity):
    """Settings screen with a back-to-display button."""

    def onResume(self, screen):
        # MicroPythonOS rebuilds the rows each time this screen comes back,
        # and a row that opens a screen or toggles in place shows its
        # placeholder. Rows with a "_label" read theirs from the prefs again,
        # so a change made since (a Screen Lock toggle, a wallet set up in
        # the Wallet screen) stays shown.
        language = piggy_i18n.configure(self.prefs)
        extras = self.getIntent().extras
        if language != extras.get("language") and extras.get("build_rows"):
            extras["language"] = language
            self.settings = extras["settings"] = extras["build_rows"]()
        for setting in self.settings:
            label = setting.get("_label")
            if label:
                setting["placeholder"] = label(self.prefs)
        super().onResume(screen)
        for setting in self.settings:
            if setting.get("key") == piggy_i18n.PREFERENCE:
                setting["value_label"].set_text(piggy_i18n.language_label(self.prefs, language))
        _add_floating_back_button(screen, self.finish)

    def startSettingActivity(self, setting):
        """Override to handle inline-toggle settings (screen lock,
        combined balance, switch-active-wallet)."""
        key = setting.get("key")
        if key == "screen_lock":
            current = self.prefs.get_string("screen_lock", "off")
            new_value = "on" if current == "off" else "off"
            editor = self.prefs.edit()
            editor.put_string("screen_lock", new_value)
            editor.commit()
            value_label = setting.get("value_label")
            if value_label:
                value_label.set_text(_screen_lock_label(self.prefs))
        elif key == "combined_balance":
            # DisplayWallet.onResume picks the change up.
            current = self.prefs.get_string("combined_balance", "off")
            editor = self.prefs.edit()
            editor.put_string("combined_balance", "on" if current == "off" else "off")
            editor.commit()
            value_label = setting.get("value_label")
            if value_label:
                value_label.set_text(_combined_balance_label(self.prefs))
        elif key == "__switch_active_wallet":
            # Flip the active wallet slot and drop back to the main display so
            # the user sees the switch happen. The actual wallet swap is
            # handled in DisplayWallet.onResume (which detects the
            # (wallet_type, slot) change and restarts the wallet cleanly).
            current = self.prefs.get_string("active_wallet_slot", "1")
            new_value = "2" if current == "1" else "1"
            editor = self.prefs.edit()
            editor.put_string("active_wallet_slot", new_value)
            editor.commit()
            self.finish()
        else:
            super().startSettingActivity(setting)


class DenominationSettingsActivity(Activity):
    """Custom denomination picker with 2-column radio button layout."""
    DENOMINATIONS = [
        ("sats", "sats"),
        # Both label and stored value are "\u20bf symbol" \u2014 the previous "symbol"
        # internal value rendered cryptically in the Customise \u2192 Balance
        # Denomination placeholder (no glyph, no clue what it meant). Old
        # prefs with the legacy "symbol" value are auto-migrated in
        # DisplayWallet.onCreate.
        (message("\u20bf symbol"), "\u20bf symbol"),
        ("bits", "bits"),
        ("micro-BTC", "ubtc"),
        ("milli-BTC", "mbtc"),
        ("BTC", "btc"),
    ]

    def onCreate(self):
        extras = self.getIntent().extras or {}
        self.prefs = extras.get("prefs")
        self.setting = extras.get("setting")
        # Use the slot-aware key passed by CustomiseSettingsActivity
        # (e.g. "balance_denomination_2" for slot 2) — see _resolve_denom_key
        # for the contract.
        self._denom_key = _resolve_denom_key(self.setting)
        current = self.prefs.get_string(self._denom_key, "sats")

        screen = lv.obj()
        screen.set_style_pad_all(DisplayMetrics.pct_of_width(2), lv.PART.MAIN)
        screen.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        screen.set_style_border_width(0, lv.PART.MAIN)
        _apply_screen_theme(screen)

        title = lv.label(screen)
        title.set_text(tr("Balance Denomination"))
        title.set_style_text_font(FontManager.getFont(size=16), lv.PART.MAIN)

        # 2-column grid for radio buttons
        grid = lv.obj(screen)
        grid.set_width(lv.pct(100))
        grid.set_height(lv.SIZE_CONTENT)
        grid.set_style_border_width(0, lv.PART.MAIN)
        grid.set_style_pad_all(0, lv.PART.MAIN)
        grid.set_flex_flow(lv.FLEX_FLOW.ROW_WRAP)

        self.active_index = -1
        self.checkboxes = []
        for i, (label_text, value) in enumerate(self.DENOMINATIONS):
            cb = lv.checkbox(grid)
            cb.set_text(tr(label_text))
            cb.set_width(lv.pct(48))
            # Radio style (circular indicator)
            style_radio = lv.style_t()
            style_radio.init()
            style_radio.set_radius(lv.RADIUS_CIRCLE)
            cb.add_style(style_radio, lv.PART.INDICATOR)
            style_radio_chk = lv.style_t()
            style_radio_chk.init()
            style_radio_chk.set_bg_image_src(None)
            cb.add_style(style_radio_chk, lv.PART.INDICATOR | lv.STATE.CHECKED)
            cb.add_event_cb(lambda e, idx=i: self._radio_clicked(idx), lv.EVENT.VALUE_CHANGED, None)
            if current == value:
                cb.add_state(lv.STATE.CHECKED)
                self.active_index = i
            self.checkboxes.append(cb)

        # Save / Cancel buttons
        btn_cont = lv.obj(screen)
        btn_cont.set_width(lv.pct(100))
        btn_cont.set_style_border_width(0, lv.PART.MAIN)
        btn_cont.set_height(lv.SIZE_CONTENT)
        btn_cont.set_flex_flow(lv.FLEX_FLOW.ROW)
        btn_cont.set_style_flex_main_place(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.PART.MAIN)

        cancel_btn = lv.button(btn_cont)
        cancel_btn.set_size(lv.pct(45), lv.SIZE_CONTENT)
        cancel_btn.set_style_opa(lv.OPA._70, lv.PART.MAIN)
        cancel_label = lv.label(cancel_btn)
        cancel_label.set_text(tr("Cancel"))
        cancel_label.center()
        cancel_btn.add_event_cb(lambda e: self.finish(), lv.EVENT.CLICKED, None)

        save_btn = lv.button(btn_cont)
        save_btn.set_size(lv.pct(45), lv.SIZE_CONTENT)
        save_label = lv.label(save_btn)
        save_label.set_text(tr("Save"))
        save_label.center()
        save_btn.add_event_cb(lambda e: self._save(), lv.EVENT.CLICKED, None)

        # Register all interactive elements with focus group
        focusgroup = lv.group_get_default()
        if focusgroup:
            for cb in self.checkboxes:
                focusgroup.add_obj(cb)
            focusgroup.add_obj(cancel_btn)
            focusgroup.add_obj(save_btn)

        self.setContentView(screen)

    def _radio_clicked(self, clicked_index):
        if self.active_index >= 0 and self.active_index != clicked_index:
            self.checkboxes[self.active_index].remove_state(lv.STATE.CHECKED)
        self.active_index = clicked_index

    def _save(self):
        if self.active_index >= 0:
            new_value = self.DENOMINATIONS[self.active_index][1]
            old_value = self.prefs.get_string(self._denom_key)
            editor = self.prefs.edit()
            editor.put_string(self._denom_key, new_value)
            editor.commit()
            # Update the value label on the parent settings screen
            value_label = self.setting.get("value_label") if self.setting else None
            if value_label:
                value_label.set_text(tr(new_value))
            self.finish()
            # Call changed_callback
            changed_callback = self.setting.get("changed_callback") if self.setting else None
            if changed_callback and old_value != new_value:
                changed_callback(new_value)
        else:
            self.finish()



class PaymentSoundSettingsActivity(Activity):
    """Payment sound picker where a tap both selects and samples the sound.

    The stock radio-button screen (InputActivity) only hands the value back
    on Save, so previewing there is impossible. Here every tap persists the
    choice immediately and plays it via the changed_callback (Random plays
    one of the two, like a real payment would; Off is silent). There is no
    Cancel/Save pair: tapping is the decision, Done just leaves.
    """

    # The "update MicroPythonOS" popup while it is open (see _choose).
    popup_modal = None

    def onCreate(self):
        extras = self.getIntent().extras or {}
        self.prefs = extras.get("prefs")
        self.setting = extras.get("setting") or {}
        current = self.prefs.get_string("payment_sound", "off")

        screen = lv.obj()
        screen.set_style_pad_all(DisplayMetrics.pct_of_width(2), lv.PART.MAIN)
        screen.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        screen.set_style_border_width(0, lv.PART.MAIN)
        _apply_screen_theme(screen)

        title = lv.label(screen)
        title.set_text(tr("Payment Sound"))
        title.set_style_text_font(FontManager.getFont(size=16), lv.PART.MAIN)

        hint = lv.label(screen)
        hint.set_text(tr("Tap an option to hear it"))
        hint.set_style_text_opa(lv.OPA._70, lv.PART.MAIN)

        col = lv.obj(screen)
        col.set_width(lv.pct(100))
        col.set_height(lv.SIZE_CONTENT)
        col.set_style_border_width(0, lv.PART.MAIN)
        col.set_style_pad_all(0, lv.PART.MAIN)
        col.set_flex_flow(lv.FLEX_FLOW.COLUMN)

        self.active_index = -1
        self.checkboxes = []
        for i, (label_text, value) in enumerate(PAYMENT_SOUND_OPTIONS):
            cb = lv.checkbox(col)
            cb.set_text(tr(label_text))
            cb.set_width(lv.pct(100))
            style_radio = lv.style_t()
            style_radio.init()
            style_radio.set_radius(lv.RADIUS_CIRCLE)
            cb.add_style(style_radio, lv.PART.INDICATOR)
            style_radio_chk = lv.style_t()
            style_radio_chk.init()
            style_radio_chk.set_bg_image_src(None)
            cb.add_style(style_radio_chk, lv.PART.INDICATOR | lv.STATE.CHECKED)
            cb.add_event_cb(lambda e, idx=i: self._choose(idx), lv.EVENT.VALUE_CHANGED, None)
            if current == value:
                cb.add_state(lv.STATE.CHECKED)
                self.active_index = i
            self.checkboxes.append(cb)

        done_btn = lv.button(screen)
        done_btn.set_size(lv.pct(100), lv.SIZE_CONTENT)
        done_label = lv.label(done_btn)
        done_label.set_text(tr("Done"))
        done_label.center()
        done_btn.add_event_cb(lambda e: self.finish(), lv.EVENT.CLICKED, None)

        focusgroup = lv.group_get_default()
        if focusgroup:
            for cb in self.checkboxes:
                focusgroup.add_obj(cb)
            focusgroup.add_obj(done_btn)

        self.setContentView(screen)

    def onPause(self, screen):
        # The popup lives on the top layer, so it would outlive this screen.
        self._close_popup()
        super().onPause(screen)

    def _choose(self, idx):
        label_text, new_value = PAYMENT_SOUND_OPTIONS[idx]
        release = _os_release()
        if not _sound_playable(new_value, release):
            # This firmware cannot play it: keep the current choice (undo the
            # tap's own check mark) and ask for a firmware update instead.
            if idx == self.active_index:
                self.checkboxes[idx].add_state(lv.STATE.CHECKED)
            else:
                self.checkboxes[idx].remove_state(lv.STATE.CHECKED)
            self._show_update_popup(label_text, release)
            return
        # Keep exactly one radio checked. Re-tapping the active one keeps it
        # checked (a checkbox would otherwise toggle off) and samples again.
        if self.active_index >= 0 and self.active_index != idx:
            self.checkboxes[self.active_index].remove_state(lv.STATE.CHECKED)
        self.checkboxes[idx].add_state(lv.STATE.CHECKED)
        self.active_index = idx

        editor = self.prefs.edit()
        editor.put_string("payment_sound", new_value)
        editor.commit()
        value_label = self.setting.get("value_label")
        if value_label:
            value_label.set_text(tr(label_text))
        # Always call it, even for a re-tap of the same value: the callback
        # is the preview, and hearing it again is the point.
        changed_callback = self.setting.get("changed_callback")
        if changed_callback:
            changed_callback(new_value)

    def _show_update_popup(self, label_text, release):
        self._close_popup()
        mbox = lv.msgbox()
        mbox.set_width(DisplayMetrics.pct_of_width(75))
        mbox.add_title(tr("Update MicroPythonOS"))
        mbox.add_text(tr(
            "\"{}\" needs MicroPythonOS {} or later, and this device runs {}. "
            "Update the firmware with the OSUpdate app to use this sound.").format(
                tr(label_text), ".".join(str(n) for n in MP3_MIN_RELEASE),
                release or tr("an older version")))
        ok_btn = mbox.add_footer_button(tr("OK"))
        ok_btn.add_event_cb(self._close_popup, lv.EVENT.CLICKED, None)
        # Boards driven by buttons need the OK button in the focus group.
        focusgroup = lv.group_get_default()
        if focusgroup:
            focusgroup.add_obj(ok_btn)
            lv.group_focus_obj(ok_btn)
        self.popup_modal = mbox

    def _close_popup(self, event=None):
        mbox = self.popup_modal
        self.popup_modal = None
        if mbox:
            try:
                mbox.close()
            except Exception:
                pass

class HeroImageSettingsActivity(Activity):
    """Hero picker: the characters of HERO_SECTIONS listed under their section
    headings, with a preview of the chosen hero beside the list.

    Like the payment sound picker, a tap is the decision: it saves the active
    slot's hero at once (the main display updates through the
    changed_callback) and Done just leaves.
    """

    def onCreate(self):
        extras = self.getIntent().extras or {}
        self.prefs = extras.get("prefs")
        self.setting = extras.get("setting") or {}
        # Slot-aware key from CustomiseSettingsActivity ("hero_image_2" for slot 2).
        self._key = self.setting.get("key") or "hero_image"
        # The slot's own image sits under the same suffix ("hero_custom_2").
        self._suffix = self._key[len("hero_image"):]
        self._custom_key = CUSTOM_HERO_KEY + self._suffix
        self.popup_modal = None
        self._import_timer = None
        self._preview_image = None
        # Saved heroes neither wallet points to (a reset while saving, say).
        piggy_hero_import.remove_unused_heroes(
            piggy_hero_import.IMPORT_DIR,
            [self.prefs.get_string(CUSTOM_HERO_KEY + s) for s in ("", "_2")])
        # The imported file may be gone: then the slot shows the default hero.
        current = _shown_hero(self.prefs, self._suffix)
        has_custom = self._custom_image_path() is not None
        self._factor = _hero_size_factor(DisplayMetrics.width(), DisplayMetrics.height())
        preview_w = int(HERO_BASE_W * self._factor)
        preview_h = int(HERO_BASE_H * self._factor)

        screen = lv.obj()
        screen.set_style_pad_all(DisplayMetrics.pct_of_width(2), lv.PART.MAIN)
        screen.set_style_border_width(0, lv.PART.MAIN)
        screen.set_flex_flow(lv.FLEX_FLOW.ROW)
        screen.remove_flag(lv.obj.FLAG.SCROLLABLE)
        _apply_screen_theme(screen)

        # Left: title, then the scrollable list of sections and options.
        options_col = lv.obj(screen)
        options_col.set_flex_grow(1)
        options_col.set_height(lv.pct(100))
        options_col.set_style_border_width(0, lv.PART.MAIN)
        options_col.set_style_pad_all(0, lv.PART.MAIN)
        options_col.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        options_col.set_flex_flow(lv.FLEX_FLOW.COLUMN)

        title = lv.label(options_col)
        title.set_text(tr("Hero Image"))
        title.set_style_text_font(FontManager.getFont(size=16), lv.PART.MAIN)

        # One shared pair of radio styles for every option.
        self._radio_style = lv.style_t()
        self._radio_style.init()
        self._radio_style.set_radius(lv.RADIUS_CIRCLE)
        self._radio_checked_style = lv.style_t()
        self._radio_checked_style.init()
        self._radio_checked_style.set_bg_image_src(None)

        self.active_index = -1
        self.checkboxes = []
        self._options = []
        for section_title, options in HERO_SECTIONS:
            self._add_section_heading(options_col, section_title)
            for option in options:
                self._add_option(options_col, current, option)
        # The user's own picture: a radio once one is imported, and a button
        # that opens the file picker on the SD card or the device's storage.
        self._add_section_heading(options_col, message("Your Own"))
        self._custom_index = len(self.checkboxes)
        self._add_option(options_col, current, (CUSTOM_HERO_LABEL, CUSTOM_HERO_VALUE))
        if not has_custom:
            self.checkboxes[self._custom_index].add_flag(lv.obj.FLAG.HIDDEN)
        self.choose_btn = lv.button(options_col)
        self.choose_label = lv.label(self.choose_btn)
        self.choose_label.set_text(tr(CHOOSE_IMAGE_TEXT))
        self.choose_label.center()
        self.choose_btn.add_event_cb(self._choose_image_file, lv.EVENT.CLICKED, None)
        # On boards with a camera: take a photo instead.
        self.photo_btn = None
        self.photo_label = None
        if piggy_hero_camera.available():
            self.photo_btn = lv.button(options_col)
            self.photo_label = lv.label(self.photo_btn)
            self.photo_label.set_text(tr(TAKE_PHOTO_TEXT))
            self.photo_label.center()
            self.photo_btn.add_event_cb(self._take_photo, lv.EVENT.CLICKED, None)
        self._add_section_heading(options_col, "")
        self._add_option(options_col, current, HERO_OPTIONS[-1])  # "None", last in HERO_OPTIONS

        # Right: the preview at the main display's hero size, Done below it.
        side_col = lv.obj(screen)
        side_col.set_size(preview_w, lv.pct(100))
        side_col.set_style_border_width(0, lv.PART.MAIN)
        side_col.set_style_pad_all(0, lv.PART.MAIN)
        side_col.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        side_col.remove_flag(lv.obj.FLAG.SCROLLABLE)
        side_col.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        side_col.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)

        preview_box = lv.obj(side_col)
        preview_box.set_size(preview_w, preview_h)
        preview_box.set_style_border_width(0, lv.PART.MAIN)
        preview_box.set_style_pad_all(0, lv.PART.MAIN)
        preview_box.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        preview_box.remove_flag(lv.obj.FLAG.SCROLLABLE)
        self.preview = lv.image(preview_box)
        self._show_preview(current)

        done_btn = lv.button(side_col)
        done_btn.set_size(lv.pct(100), lv.SIZE_CONTENT)
        done_label = lv.label(done_btn)
        done_label.set_text(tr("Done"))
        done_label.center()
        done_btn.add_event_cb(lambda e: self.finish(), lv.EVENT.CLICKED, None)

        # Lay out before touching focus: focusing a checkbox scrolls the list
        # to it, and before layout that scroll lands in the wrong place.
        screen.update_layout()
        focusgroup = lv.group_get_default()
        if focusgroup:
            # Screen order: the Choose and photo buttons follow the "Your
            # image" radio.
            split = self._custom_index + 1
            buttons = [self.choose_btn] + ([self.photo_btn] if self.photo_btn else [])
            for obj in self.checkboxes[:split] + buttons + self.checkboxes[split:]:
                focusgroup.add_obj(obj)
            focusgroup.add_obj(done_btn)
            if self.active_index >= 0:
                lv.group_focus_obj(self.checkboxes[self.active_index])

        # Open with the current choice in view, even far down the list; the
        # first option opens at the top, title included.
        if self.active_index > 0:
            self.checkboxes[self.active_index].scroll_to_view(False)
        else:
            options_col.scroll_to_y(0, False)

        self.setContentView(screen)

    def _add_section_heading(self, parent, text):
        heading = lv.label(parent)
        heading.set_text(tr(text))
        heading.set_style_text_opa(lv.OPA._70, lv.PART.MAIN)
        heading.set_style_pad_top(6, lv.PART.MAIN)

    def _add_option(self, parent, current, option):
        idx = len(self.checkboxes)
        label_text, value = option
        cb = lv.checkbox(parent)
        cb.set_text(tr(label_text))
        cb.set_width(lv.pct(100))
        cb.add_style(self._radio_style, lv.PART.INDICATOR)
        cb.add_style(self._radio_checked_style, lv.PART.INDICATOR | lv.STATE.CHECKED)
        cb.add_event_cb(lambda e, i=idx: self._choose(i), lv.EVENT.VALUE_CHANGED, None)
        if value == current:
            cb.add_state(lv.STATE.CHECKED)
            self.active_index = idx
        self.checkboxes.append(cb)
        self._options.append(option)

    def _show_preview(self, value):
        if value == "none":
            self.preview.add_flag(lv.obj.FLAG.HIDDEN)
            return
        if value == CUSTOM_HERO_VALUE:
            image = piggy_hero_import.load_hero_image(self.prefs.get_string(self._custom_key))
            if image is not None:
                dsc, _, w, h = image
                self.preview.set_src(dsc)
                self.preview.set_pivot(w // 2, h // 2)
                self.preview.set_scale(_custom_hero_zoom(int(HERO_BASE_W * self._factor), w))
                self.preview.center()
                self.preview.remove_flag(lv.obj.FLAG.HIDDEN)
                # LVGL draws straight from these bytes: keep them referenced.
                self._preview_image = image
                return
            value = "lightningpiggy"
        src, zoom = _resolve_hero_src(DisplayWallet.ICON_PATH, value, self._factor,
                                      DisplayWallet._asset_exists)
        self.preview.set_src(src)
        self._preview_image = None
        # Same pivot/scale handling as DisplayWallet._update_hero_image.
        self.preview.set_pivot(*_hero_pivot(self._factor, zoom))
        self.preview.set_scale(zoom)
        self.preview.center()
        self.preview.remove_flag(lv.obj.FLAG.HIDDEN)

    def _choose(self, idx, force=False):
        # Keep exactly one radio checked. Re-tapping the active one keeps it
        # checked (a checkbox would otherwise toggle off).
        if self.active_index >= 0 and self.active_index != idx:
            self.checkboxes[self.active_index].remove_state(lv.STATE.CHECKED)
        self.checkboxes[idx].add_state(lv.STATE.CHECKED)
        self.active_index = idx

        label_text, new_value = self._options[idx]
        self._show_preview(new_value)
        old_value = self.prefs.get_string(self._key, "lightningpiggy")
        # force: a newly imported image replaces the one the slot showed.
        if new_value == old_value and not force:
            return
        editor = self.prefs.edit()
        editor.put_string(self._key, new_value)
        editor.commit()
        value_label = self.setting.get("value_label")
        if value_label:
            value_label.set_text(tr(label_text))
        # The Customise screen rebuilds its rows from the placeholder when it
        # comes back, so the row shows the new choice there too.
        self.setting["placeholder"] = tr(label_text)
        changed_callback = self.setting.get("changed_callback")
        if changed_callback:
            changed_callback(new_value)

    def _custom_image_path(self):
        """The slot's imported image file, or None if it has none."""
        return _custom_hero_path(self.prefs, self._suffix)

    def _choose_image_file(self, event=None):
        try:
            from mpos import FileExplorerActivity
        except ImportError:
            self._show_popup("Update MicroPythonOS", MSG_NO_FILE_PICKER)
            return
        intent = Intent(activity_class=FileExplorerActivity, extras={
            "mode": "pick",
            "start_dir": piggy_hero_import.picker_start_dir(),
            "path_pattern": list(piggy_hero_import.IMAGE_PATTERNS),
        })
        self.startActivityForResult(intent, self._on_image_file_picked)

    def _on_image_file_picked(self, result):
        if not result or not result.get("result_code"):
            return
        path = piggy_hero_import.first_image_path((result.get("data") or {}).get("paths"))
        if path is None:
            self._show_popup(message("Choose an image"), MSG_PICK_A_FILE)
            return
        self._set_importing(True)
        # The decode blocks the screen for a few seconds, so start it once
        # this screen has finished sliding back in over the file picker
        # (IMPORT_DELAY_MS) and shows "Loading image...".
        self._import_timer = lv.timer_create(lambda t: self._import_image(path), IMPORT_DELAY_MS, None)
        self._import_timer.set_repeat_count(1)

    def _import_image(self, path):
        self._import_timer = None
        box_w = int(HERO_BASE_W * self._factor)
        box_h = int(HERO_BASE_H * self._factor)
        try:
            new_path = piggy_hero_import.import_image(path, self._suffix, box_w, box_h)
        except piggy_hero_import.HeroImportError as e:
            self._set_importing(False)
            self._show_popup(message("Can't use this image"), str(e))
            return
        except Exception as e:
            print("hero image import failed: {}".format(e))
            self._set_importing(False)
            self._show_popup(message("Can't use this image"), piggy_hero_import.MSG_UNREADABLE)
            return
        self._use_new_image(new_path)

    def _take_photo(self, event=None):
        intent = Intent(activity_class=piggy_hero_camera.HeroCameraActivity)
        self.startActivityForResult(intent, self._on_photo_taken)

    def _on_photo_taken(self, result):
        if not result or not result.get("result_code"):
            return
        photo = result.get("data") or {}
        self._set_importing(True, self.photo_label, SAVING_PHOTO_TEXT)
        # Like a picked file: start once the camera screen has slid away.
        self._import_timer = lv.timer_create(lambda t: self._import_photo(photo), IMPORT_DELAY_MS, None)
        self._import_timer.set_repeat_count(1)

    def _import_photo(self, photo):
        self._import_timer = None
        box_w = int(HERO_BASE_W * self._factor)
        box_h = int(HERO_BASE_H * self._factor)
        try:
            new_path = piggy_hero_import.import_photo(
                photo.get("frame"), photo.get("width") or 0, photo.get("height") or 0,
                photo.get("cf"), photo.get("rotation") or 0, self._suffix, box_w, box_h)
        except piggy_hero_import.HeroImportError as e:
            self._set_importing(False)
            self._show_popup(message("Can't use this photo"), str(e))
            return
        except Exception as e:
            print("hero photo import failed: {}".format(e))
            self._set_importing(False)
            self._show_popup(message("Can't use this photo"), piggy_hero_import.MSG_PHOTO_UNUSABLE)
            return
        self._use_new_image(new_path)

    def _use_new_image(self, new_path):
        """Make a newly imported image (file or photo) the slot's hero."""
        old_path = self.prefs.get_string(self._custom_key)
        old_hero = self.prefs.get_string(self._key, "lightningpiggy")
        editor = self.prefs.edit()
        editor.put_string(self._custom_key, new_path)
        editor.put_string(self._key, CUSTOM_HERO_VALUE)
        editor.commit()
        if not piggy_hero_import.saved_to_storage(
                self.prefs, {self._custom_key: new_path, self._key: CUSTOM_HERO_VALUE}):
            # Storage full: the image fitted but the settings didn't, and the
            # failed write may have emptied the settings file. Give the
            # image's space back and save the settings again as they were.
            piggy_hero_import.remove_quietly(new_path)
            editor = self.prefs.edit()
            editor.put_string(self._custom_key, old_path or "")
            editor.put_string(self._key, old_hero)
            editor.commit()
            self._set_importing(False)
            self._show_popup(message("Not enough storage"), piggy_hero_import.MSG_NO_SPACE)
            return
        if old_path != new_path:
            piggy_hero_import.remove_quietly(old_path)
        self._set_importing(False)
        self.checkboxes[self._custom_index].remove_flag(lv.obj.FLAG.HIDDEN)
        self._choose(self._custom_index, force=True)
        self.checkboxes[self._custom_index].scroll_to_view(False)

    def _set_importing(self, importing, label=None, text=LOADING_IMAGE_TEXT):
        """Disable the Choose and photo buttons while an image is imported,
        with `text` on the one that was used (`label`, the Choose button's by
        default)."""
        buttons = [(self.choose_btn, self.choose_label, CHOOSE_IMAGE_TEXT)]
        if self.photo_btn:
            buttons.append((self.photo_btn, self.photo_label, TAKE_PHOTO_TEXT))
        for button, button_label, idle_text in buttons:
            if importing:
                button.add_state(lv.STATE.DISABLED)
            else:
                button_label.set_text(tr(idle_text))
                button.remove_state(lv.STATE.DISABLED)
        if importing:
            (label or self.choose_label).set_text(tr(text))

    def onPause(self, screen):
        # The popup lives on the top layer, so it would outlive this screen.
        self._close_popup()
        # Leaving before the import started: drop it rather than touch
        # widgets that are going away.
        if self._import_timer:
            self._import_timer.delete()
            self._import_timer = None
            self._set_importing(False)
        super().onPause(screen)

    def _show_popup(self, title, text):
        self._close_popup()
        mbox = lv.msgbox()
        mbox.set_width(DisplayMetrics.pct_of_width(75))
        mbox.add_title(tr(title))
        mbox.add_text(tr(text))
        ok_btn = mbox.add_footer_button(tr("OK"))
        ok_btn.add_event_cb(self._close_popup, lv.EVENT.CLICKED, None)
        # Boards driven by buttons need the OK button in the focus group.
        focusgroup = lv.group_get_default()
        if focusgroup:
            focusgroup.add_obj(ok_btn)
            lv.group_focus_obj(ok_btn)
        self.popup_modal = mbox

    def _close_popup(self, event=None):
        mbox = self.popup_modal
        self.popup_modal = None
        if mbox:
            try:
                mbox.close()
            except Exception:
                pass


class DisplayWallet(Activity):

    # MicroPythonOS with a PowerManager switches the screen off without this.
    keep_screen_on = True
    wallet = None
    # Combined Balance: the wallet in the slot that isn't on screen, kept
    # running for its balance only. See _sync_other_wallet.
    _other_wallet = None
    _other_wallet_key = None  # its _wallet_config_key, None while nothing is added
    _other_balance = None  # its last known balance, None until there is one
    _other_success_ts = None  # like _last_success_ts, for the other wallet
    _custom_hero = None  # the user's own hero image while it shows (load_hero_image)
    receive_qr_data = None
    destination = None
    # The full-screen QR covers this screen and payment alerts are on.
    _behind_qr = False
    receive_qr_pct_of_display = 30 # could be a setting
    # balance denomination is now stored in prefs as "balance_denomination"
    # Default cycle position 1 → font_montserrat_16, matching the visible
    # font on first launch under the old (7-entry) cycle which defaulted
    # to position 2 → font_montserrat_16. Shifted down by one because
    # the two lv.font_unscii_* entries were removed (they're ASCII-only
    # and don't include the ₿ glyph U+20BF, so a transaction line like
    # "₿1,234: comment" rendered as "1,234: comment" with a missing
    # glyph or substituted box). Cycle now: 10 → 16 → 24 → 28.
    payments_label_current_font = _PAYMENTS_FONT_DEFAULT
    payments_label_fonts = [FontManager.getFont(size=size, emoji=True) for size in _PAYMENTS_FONT_SIZES]
    _big_balance_fonts = []  # filled in onCreate on xhdpi screens

    # screens:
    main_screen = None

    # widgets
    balance_label = None
    receive_qr = None
    payments_label = None

    # welcome screen
    welcome_container = None
    wallet_container_widgets = []

    # splash screen
    splash_container = None
    splash_shown = False

    # confetti:
    confetti = None
    confetti_duration = 15000
    head_zoom = None
    effects = None
    ICON_PATH = "M:apps/com.lightningpiggy.displaywallet/"
    ASSET_PATH = ICON_PATH + "res/drawable-mdpi/"
    CONFETTI_ASSET_PATH = ASSET_PATH + "confetti/"

    # Stale-data indicator — if the wallet has been producing only errors
    # (no successful balance/payments refresh) for this long, surface a
    # coloured dot under the mascot. Two tiers so the user can tell the
    # difference between "might be slightly behind" and "definitely old":
    #   WARN  (orange) after 10 minutes of error streak
    #   ERROR (red)    after 60 minutes of error streak
    # Thresholds are deliberately generous so transient blips (WiFi hiccup,
    # TLS retry, one failed poll) don't flash the indicator.
    STALE_WARN_THRESHOLD_S = 600   # 10 minutes → orange
    STALE_ERROR_THRESHOLD_S = 3600 # 60 minutes → red

    # Auto-scroll the payments area back to the top after this many ms of
    # no screen contact, so the device naturally re-presents the most
    # recent transactions to anyone who walks up after the previous user
    # scrolled down to inspect older entries.
    AUTO_SCROLL_PAYMENTS_INACTIVITY_MS = 120000   # 2 minutes

    # activities
    fullscreenqr = FullscreenQR() # need a reference to be able to finish() it

    # Pixels by which the wallet-type indicator's clickable area is extended
    # on every side, to make the small ⚡/chain glyph a realistic triple-tap
    # target for the hidden easter egg (see the indicator setup in onCreate).
    # 18 gives a generous ~51×65 (bolt) / ~64×64 (chain) target. The right
    # edge does reach a little into the QR's left quiet-zone tap region
    # (fullscreen-on-tap), but only the non-scannable margin — acceptable.
    EGG_EXT_CLICK = 18
    # Max gap (ms) between consecutive indicator taps for them to count
    # toward the triple-tap. A tap more than this after the previous one
    # resets the counter to 1. 2000 ms is forgiving enough that a deliberate
    # (if unhurried) triple-tap registers without being so loose that random
    # taps accumulate.
    EGG_TAP_WINDOW_MS = 2000

    def onCreate(self):
        self.prefs = SharedPreferences("com.lightningpiggy.displaywallet")
        self._language = piggy_i18n.configure(self.prefs)
        # Hidden easter egg: triple-tap the wallet-type indicator to play.
        self._egg_count = 0
        self._egg_last = 0
        # Run any required pref migrations before any code path reads
        # `balance_denomination` / `balance_denomination_2`. The helper
        # covers both slot keys (slot 2's pref couldn't have been the
        # legacy "symbol" value in practice, but the helper handles both
        # for symmetry).
        _migrate_legacy_symbol_denom(self.prefs)
        # Register the LodePNG decoder so lv.image.set_src() of a .png file
        # actually produces pixels. MPOS compiles LV_USE_LODEPNG=1 but
        # doesn't call lv.lodepng_init() at framework startup, which leaves
        # the decoder pipeline wired up but inactive — set_src() returns
        # success, the image widget stays at 0×0, and nothing renders.
        # Symptom: hero / chain-link / confetti PNGs all invisible despite
        # the files being present and the widget being unhidden.
        # Idempotent on subsequent calls; wrapped in try/except so an
        # already-registered decoder or a missing symbol on a future
        # MPOS build doesn't crash app startup.
        try:
            lv.lodepng_init()
        except Exception as _e:
            print("displaywallet: lv.lodepng_init() failed: {}".format(_e))
        self.main_screen = lv.obj()
        # Disable scrolling on the screen itself — overflowing widgets are
        # supposed to scroll in-place (the payments_container below has its
        # own vertical scroll). Without this, a growing payments_label
        # used to drag the whole screen along with it.
        self.main_screen.set_scroll_dir(lv.DIR.NONE)
        self.main_screen.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
        # Track the timestamp of the most recent screen contact (any touch
        # on any interactive widget). Drives the auto-scroll-to-top
        # behaviour for the payments area after AUTO_SCROLL_PAYMENTS_INACTIVITY_MS
        # of no user input. NB: in LVGL 9 events DON'T bubble to ancestors
        # by default — a PRESSED on a child widget never reaches the screen
        # unless we either set the EVENT_BUBBLE flag on the child OR
        # register a listener on the child directly. Going with direct
        # registration (in _install_contact_tracker) since it's robust
        # against any widget that lacks EVENT_BUBBLE.
        self._last_screen_contact_ms = None
        if not AppearanceManager.is_light_mode():
            self.main_screen.set_style_bg_color(lv.color_black(), lv.PART.MAIN)
        else:
            self.main_screen.set_style_bg_color(lv.color_white(), lv.PART.MAIN)
        self.main_screen.set_style_pad_all(0, lv.PART.MAIN)
        # This line needs to be drawn first, otherwise it's over the balance label and steals all the clicks!
        balance_line = lv.line(self.main_screen)
        self._big_balance_fonts = _load_big_balance_fonts(self.ICON_PATH)
        _uy = self._balance_line_y()
        balance_line.set_points([{'x':2,'y':_uy},{'x':DisplayMetrics.pct_of_width(100-self.receive_qr_pct_of_display*1.2),'y':_uy}],2)
        # Balance is split into two labels: a big number (this label) and a
        # smaller unit suffix ("sats" / "bits" / "micro-BTC" / etc.) just
        # to its right. Two reasons:
        #
        # 1. Header real-estate. With a single large font for the entire
        #    "12,345 sats" string, longer numbers (millions of sats, or
        #    spelled-out denominations like "milli-BTC") would push the
        #    text into the wallet-type indicator (⚡ / chain-link icon)
        #    or even into the QR area. Shrinking just the unit suffix
        #    gives the number itself another ~40 px to grow into.
        # 2. Visual hierarchy. The balance NUMBER is the headline; the
        #    unit is metadata. Typographically that's how it should look.
        #
        # SIZE_CONTENT in both axes so the label hugs the text exactly. The
        # opaque occlusion panel (added further below) fills the whole label
        # box, so the box must not extend past the text — otherwise the panel
        # would cover the balance underline that sits just below at y=35.
        self.balance_label = lv.label(self.main_screen)
        self.balance_label.set_text("")
        self.balance_label.align(lv.ALIGN.TOP_LEFT, 2, 0)
        self.balance_label.set_style_text_font(_density_font(24), lv.PART.MAIN)
        self.balance_label.set_size(lv.SIZE_CONTENT, lv.SIZE_CONTENT)
        self.balance_label.add_flag(lv.obj.FLAG.CLICKABLE)
        self.balance_label.add_event_cb(self.balance_label_clicked_cb, lv.EVENT.CLICKED, None)
        add_focus_border(self.balance_label)
        # Smaller unit suffix. Font 16 vs the number's 24 — half-size-ish.
        # Both labels hug their text (SIZE_CONTENT) and the unit is bottom-
        # aligned to the number via OUT_RIGHT_BOTTOM (dy=0) so their baselines
        # share a bottom edge. Hugging the text keeps each one's occlusion
        # panel above the balance underline at y=35 instead of covering it.
        self.balance_unit_label = lv.label(self.main_screen)
        self.balance_unit_label.set_text("")
        self.balance_unit_label.set_style_text_font(_density_font(16), lv.PART.MAIN)
        self.balance_unit_label.set_height(lv.SIZE_CONTENT)
        self.balance_unit_label.align_to(self.balance_label, lv.ALIGN.OUT_RIGHT_BOTTOM, -2, 0)
        self.balance_unit_label.add_flag(lv.obj.FLAG.CLICKABLE)
        self.balance_unit_label.add_event_cb(self.balance_label_clicked_cb, lv.EVENT.CLICKED, None)
        add_focus_border(self.balance_unit_label)
        self.receive_qr = lv.qrcode(self.main_screen)
        self.receive_qr.set_size(DisplayMetrics.pct_of_width(self.receive_qr_pct_of_display)) # bigger QR results in simpler code (less error correction?)
        dark, light = self._qr_colors()
        self.receive_qr.set_dark_color(dark)
        self.receive_qr.set_light_color(light)
        # Inset by 8 px from the top and right edges so the QR has visible
        # quiet zone on those sides (the widget itself sits flush against
        # the corner with TOP_RIGHT(0,0), leaving no room for the QR-spec's
        # 4-module quiet zone on top + right). The chain_link / lightning_bolt
        # icons align OUT_LEFT_TOP of receive_qr so they shift with it.
        self.receive_qr.align(lv.ALIGN.TOP_RIGHT, -8, 8)
        self.receive_qr.set_style_border_color(light, lv.PART.MAIN)
        # No styled border. The QR widget itself already has an internal
        # margin from LVGL's qrcode-vs-widget centering logic (modules
        # don't always divide evenly into widget width — leftover pixels
        # become a centered margin). With `set_quiet_zone(True)` below,
        # LVGL also reserves 4 modules of quiet zone inside that margin —
        # exactly matching the QR-spec recommendation. Adding a styled
        # border on top of that produced an over-quoted ~9-module white
        # zone around the actual QR pattern.
        self.receive_qr.set_style_border_width(0, lv.PART.MAIN);
        self.receive_qr.set_quiet_zone(True)
        self.receive_qr.add_flag(lv.obj.FLAG.CLICKABLE)
        self.receive_qr.add_event_cb(self.qr_clicked_cb,lv.EVENT.CLICKED,None)
        add_focus_border(self.receive_qr)
        # Wallet-type indicator on the right side of the balance area, rendered
        # behind the balance text: yellow ⚡ for Lightning (LNBits, NWC),
        # pink chain link for on-chain. Exactly one is visible at a time;
        # _update_wallet_type_indicator() flips them based on active slot.
        # Sits behind the balance label so the split big-number + small-unit
        # typography (0.4.1) can flow over the indicator if the balance
        # string is long.
        self.lightning_bolt = lv.label(self.main_screen)
        self.lightning_bolt.set_text(lv.SYMBOL.CHARGE)
        self.lightning_bolt.set_style_text_font(_density_font(24), lv.PART.MAIN)
        self.lightning_bolt.set_style_text_color(lv.color_hex(0xFFD700), lv.PART.MAIN)
        # dx=0 → icon's right edge flush against the QR's left edge.
        # Previously dx=-4 left a small gap; balance strings in longer
        # denominations (milli-BTC, micro-BTC) extended into that gap and
        # collided with the icon. Now the icon sits as far right as it can
        # without touching the QR's quiet-zone border.
        # dy is 2 less than it would be otherwise — nudges the icon up by
        # 2 px to visually balance against the balance number's baseline.
        self.lightning_bolt.align_to(self.receive_qr, lv.ALIGN.OUT_LEFT_TOP, 0, -4)
        self.lightning_bolt.add_flag(lv.obj.FLAG.HIDDEN)
        # Hidden easter egg: tapping the wallet-type indicator three times in
        # quick succession launches the Lightning Piggy Jump mini-game. The
        # glyph is small (~15×29 px) so `set_ext_click_area` enlarges the
        # touch target into the empty gap below/left of it. NOTE: the balance
        # labels are moved to the foreground below so a long balance string
        # (millions of sats, ₿/milli-BTC denominations) renders OVER the logo
        # instead of behind it. In that overlap a tap lands on the balance
        # label, but the indicator's uncovered glyph plus its extended click
        # area still reach the egg, and short balances don't overlap at all.
        self.lightning_bolt.add_flag(lv.obj.FLAG.CLICKABLE)
        self.lightning_bolt.set_ext_click_area(self.EGG_EXT_CLICK)
        self.lightning_bolt.add_event_cb(self._egg_tap, lv.EVENT.CLICKED, None)
        add_focus_border(self.lightning_bolt)
        self.chain_link = lv.image(self.main_screen)
        self.chain_link.set_src(f"{self.ASSET_PATH}chain_link.png")
        self.chain_link.align_to(self.receive_qr, lv.ALIGN.OUT_LEFT_TOP, 0, -4)
        self.chain_link.add_flag(lv.obj.FLAG.HIDDEN)
        self.chain_link.add_flag(lv.obj.FLAG.CLICKABLE)
        self.chain_link.set_ext_click_area(self.EGG_EXT_CLICK)
        self.chain_link.add_event_cb(self._egg_tap, lv.EVENT.CLICKED, None)
        add_focus_border(self.chain_link)
        # The balance number is the headline and must stay readable: bring the
        # balance + unit labels to the front so a long value renders in front
        # of the ⚡/chain-link wallet-type indicator instead of disappearing
        # behind it. (Both indicators were created after these labels, which
        # had put them on top; move_foreground() overrides that draw order.)
        self.balance_label.move_foreground()
        self.balance_unit_label.move_foreground()
        # Where a long balance overlaps the ⚡/chain-link logo, give the
        # balance + unit labels an opaque panel the same colour as the home
        # screen, with a little horizontal padding. The logo no longer shows
        # through the gaps between glyphs — the text sits on a clean plate
        # that hides the logo behind it — and the panel is invisible
        # elsewhere because it matches the screen background. The colour is
        # refreshed on theme toggle in _apply_qr_theme.
        plate = self._balance_plate_color()
        for _bal in (self.balance_label, self.balance_unit_label):
            _bal.set_style_bg_opa(lv.OPA.COVER, lv.PART.MAIN)
            _bal.set_style_bg_color(plate, lv.PART.MAIN)
            _bal.set_style_pad_left(1, lv.PART.MAIN)
            _bal.set_style_pad_right(1, lv.PART.MAIN)
            # No vertical padding: the panel must hug the text top-to-bottom
            # so it never reaches down into the balance underline at y=35.
            _bal.set_style_pad_top(0, lv.PART.MAIN)
            _bal.set_style_pad_bottom(0, lv.PART.MAIN)
            _bal.set_style_radius(8, lv.PART.MAIN)
        # The labels now hug their text so the panel clears the underline, but
        # tapping the balance (cycles denomination) wants a generous target.
        # Extend only the CLICK area — this doesn't affect drawing/the panel —
        # to restore the previous ~45 px tall touch zone.
        self.balance_label.set_ext_click_area(8)        # ~29 px text -> ~45 px
        self.balance_unit_label.set_ext_click_area(13)  # ~19 px text -> ~45 px
        # Payments live inside a fixed-height container that scrolls
        # vertically when the text overflows. Without this wrapper, a
        # long zap comment or many on-chain tx lines would push the
        # payments_label past the bottom of the screen and the whole
        # main_screen would gain a scrollbar — disorienting because
        # the balance + QR + hero would all scroll along with the
        # transactions list. With the wrapper, ONLY the transactions
        # area scrolls and the rest of the screen stays put.
        # Width is slightly narrower than 100% - QR (the *1.1) to leave
        # room for the wallet-type indicator icon that sits just left of
        # the QR; without that nudge the indicator would visually crowd
        # the right edge of long transaction lines.
        payments_container_width = DisplayMetrics.pct_of_width(100-self.receive_qr_pct_of_display*1.1)
        payments_container_height = DisplayMetrics.height() - 50 - (_uy - _balance_underline_y(_screen_density_factor()))
        self.payments_container = lv.obj(self.main_screen)
        self.payments_container.align_to(balance_line, lv.ALIGN.OUT_BOTTOM_LEFT, 2, 10)
        self.payments_container.set_size(payments_container_width, payments_container_height)
        self.payments_container.set_style_border_width(0, lv.PART.MAIN)
        self.payments_container.set_style_pad_all(0, lv.PART.MAIN)
        self.payments_container.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        # Vertical scroll only — horizontal would clash with the wrap.
        # SCROLLBAR_MODE.OFF hides the bar entirely (the container is still
        # scrollable via touch drag) so the few pixels the AUTO scrollbar
        # used to reserve on the right edge are reclaimed for transaction
        # text. The bar would also have been visually distracting on a
        # 320×240 display.
        self.payments_container.set_scroll_dir(lv.DIR.VER)
        self.payments_container.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
        # Tap-to-cycle-font must work anywhere in the transactions area, not
        # just on the text glyphs. The payments_label sizes to its content
        # (set_width 100% but content-height), so with few transactions and
        # the smallest font it's a tiny strip — taps below it would miss.
        # Making the fixed-height CONTAINER clickable (and routing its CLICKED
        # to the same handler) means the whole ~190 px region responds. A
        # scroll drag still scrolls (LVGL only fires CLICKED on a clean
        # press+release), so the two gestures don't conflict. This is what
        # made tapping the on-chain wallet's short list fail at the smallest
        # font while the longer Lightning list still worked.
        self.payments_container.add_flag(lv.obj.FLAG.CLICKABLE)
        self.payments_container.add_event_cb(self.payments_label_clicked, lv.EVENT.CLICKED, None)
        add_focus_border(self.payments_container)
        self.payments_label = lv.label(self.payments_container)
        self.payments_label.set_text("")
        # Label width follows its container (the 1.1× narrowing now
        # lives on the container; the label fills it).
        self.payments_label.set_width(lv.pct(100))
        self.payments_label_current_font = _payments_font_index(self.prefs)
        self.update_payments_label_font()
        # Force word-wrap as a belt-and-braces against any line that does
        # exceed the label width (long zap comments, long Bitcoin tx labels
        # in future).
        self.payments_label.set_long_mode(lv.label.LONG_MODE.WRAP)
        self.payments_label.add_flag(lv.obj.FLAG.CLICKABLE)
        self.payments_label.add_event_cb(self.payments_label_clicked,lv.EVENT.CLICKED,None)
        add_focus_border(self.payments_label)
        # Hero image below QR code
        # Hero image area — container is always clickable, image inside may be hidden
        self.hero_container = lv.obj(self.main_screen)
        self.hero_container.set_size(80, 100)
        self.hero_container.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        self.hero_container.set_style_border_width(0, lv.PART.MAIN)
        self.hero_container.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
        self.hero_container.add_flag(lv.obj.FLAG.CLICKABLE)
        self.hero_container.add_event_cb(self.hero_image_clicked_cb, lv.EVENT.CLICKED, None)
        add_focus_border(self.hero_container)
        self.hero_image = lv.image(self.hero_container)
        self.hero_image.center()
        self._update_hero_image()

        # Stale indicator — a small dot that appears beneath the mascot
        # when the wallet has been failing to refresh. Colour tiers the
        # severity: orange after STALE_WARN_THRESHOLD_S, red after
        # STALE_ERROR_THRESHOLD_S. Purely a visual cue that the
        # balance/payments currently showing may be out of date. Hidden
        # by default; toggled by _set_stale_indicator. Positioned relative
        # to the hero container in _update_hero_image so it follows the
        # mascot if the hero image is changed.
        # Parent the dot on main_screen. Earlier versions of this widget
        # were positioned on the mascot and needed lv.layer_top() to draw
        # over the hero image — but the current position (end of the
        # balance underline) is in a clear area, so parent-level z-order
        # suffices. Using main_screen also means the dot is automatically
        # hidden when another Activity (Settings, FullscreenQR) covers this
        # screen; lv.layer_top() is a global overlay that would leak the
        # dot onto those screens.
        self.stale_indicator_dot = lv.obj(self.main_screen)
        # 8-pixel diameter circle. lv.obj has non-zero default padding that
        # eats into the drawn area, so explicitly zero it out — without
        # `set_style_pad_all(0)` a 10x10 widget renders as a ~2-pixel sliver.
        self.stale_indicator_dot.set_size(8, 8)
        self.stale_indicator_dot.set_style_pad_all(0, lv.PART.MAIN)
        self.stale_indicator_dot.set_style_border_width(0, lv.PART.MAIN)
        # Explicit default colour so the widget isn't relying on a theme-
        # inherited bg (which can be transparent or match the screen bg and
        # render invisibly). `_set_stale_indicator` overrides this for the
        # warn/error tiers; this value is what would render if we ever un-
        # hid without setting a colour first.
        self.stale_indicator_dot.set_style_bg_color(lv.color_hex(0xDD2222), lv.PART.MAIN)
        self.stale_indicator_dot.set_style_bg_opa(lv.OPA.COVER, lv.PART.MAIN)
        self.stale_indicator_dot.set_style_radius(lv.RADIUS_CIRCLE, lv.PART.MAIN)
        self.stale_indicator_dot.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
        # Float the dot so it renders over whatever happens to be below it
        # in the stack (the mascot image, in particular). Without FLOATING
        # the dot's screen position can end up occluded by the hero image
        # or clipped by the screen edge on some displays.
        self.stale_indicator_dot.add_flag(lv.obj.FLAG.FLOATING)
        self.stale_indicator_dot.add_flag(lv.obj.FLAG.HIDDEN)
        # Dot position is a fixed offset (end of the balance underline),
        # not dependent on runtime layout — safe to compute and apply
        # immediately.
        self._reposition_stale_indicator()

        # User-set free-text label placed below the hero image, horizontally
        # centred on the hero's centre column. Lets the user name each
        # wallet ("Savings", "Spending"…) so the same hardware piece can
        # sit on a shelf alongside another and be told apart. Per-slot
        # pref `hero_name<suffix>`; empty → label hidden.
        #
        # Geometry: `_layout_hero_name` sizes and places the label once the
        # settings cog exists: centred under the hero, slid left so it
        # never runs under the gear glyph, a font step smaller if the name
        # is too wide, and "..." only if it still doesn't fit (see
        # `_hero_name_layout`).
        # Text aligned CENTER inside the widget so the visible content
        # sits centred under the hero.
        self.hero_name_label = lv.label(self.main_screen)
        self.hero_name_label.set_style_text_font(_density_font(12), lv.PART.MAIN)
        # CLIP enforces a hard pixel boundary so nothing escapes the widget
        # bounds. Width, font and long mode here are placeholders until
        # `_layout_hero_name` runs.
        self.hero_name_label.set_long_mode(lv.label.LONG_MODE.CLIP)
        self.hero_name_label.set_width(84)
        self.hero_name_label.set_style_text_align(lv.TEXT_ALIGN.CENTER, lv.PART.MAIN)
        self.hero_name_label.set_style_text_color(self._icon_color(), lv.PART.MAIN)
        # Initial placement, centred just below the hero;
        # `_layout_hero_name` sets the final position.
        self.hero_name_label.align_to(self.hero_container, lv.ALIGN.OUT_BOTTOM_MID, 0, 5)
        self.hero_name_label.set_text("")
        self._update_hero_name()

        settings_button = lv.button(self.main_screen)
        settings_button.set_size(DisplayMetrics.pct_of_height(17), DisplayMetrics.pct_of_height(17))
        settings_button.align(lv.ALIGN.BOTTOM_RIGHT, 0, 0)
        settings_button.add_flag(lv.obj.FLAG.CLICKABLE)
        settings_button.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        settings_button.set_style_shadow_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        settings_button.set_style_border_width(0, lv.PART.MAIN)
        settings_button.add_event_cb(self.settings_button_tap,lv.EVENT.CLICKED,None)
        self.settings_icon = lv.label(settings_button)
        self.settings_icon.set_text(lv.SYMBOL.SETTINGS)
        self.settings_icon.set_style_text_font(_density_font(18), lv.PART.MAIN)
        self.settings_icon.set_style_text_color(self._icon_color(), lv.PART.MAIN)
        # Nudge the gear glyph 4 px right + 4 px down inside its 40×40
        # widget (vs `.center()`), freeing a sliver of breathing room on
        # the left edge for the hero_name label without making the gear
        # itself look uncomfortably close to the screen corner. Widget
        # bounds (and therefore the tap target) are unchanged.
        self.settings_icon.align(lv.ALIGN.CENTER, 4, 4)
        self._layout_hero_name()

        # Track wallet-mode widgets so they can be hidden/shown as a group
        self.wallet_container_widgets = [balance_line, self.balance_label, self.balance_unit_label, self.receive_qr, self.lightning_bolt, self.chain_link, self.payments_container, self.hero_container, self.hero_name_label, settings_button]
        # Install the screen-contact tracker on every interactive widget.
        # LVGL 9 doesn't bubble events to ancestors by default, so a single
        # listener on main_screen would miss touches that originate on
        # child widgets (the empirical observation: monitor showed
        # "no contact recorded" even after the user scrolled the payments
        # container twice). Registering on each widget directly is robust
        # against the lack of EVENT_BUBBLE.
        for _w in (self.main_screen, balance_line, self.balance_label, self.balance_unit_label,
                   self.receive_qr, self.lightning_bolt, self.chain_link,
                   self.payments_container, self.payments_label,
                   self.hero_container, self.hero_image, settings_button):
            try:
                _w.add_event_cb(self._on_screen_contact, lv.EVENT.PRESSED, None)
            except Exception as _e:
                print("Could not install contact tracker on widget: {}".format(_e))

        # === Welcome Screen (shown when wallet is not configured) ===
        self.welcome_container = lv.obj(self.main_screen)
        self.welcome_container.set_size(lv.pct(100), lv.pct(100))
        self.welcome_container.set_style_border_width(0, lv.PART.MAIN)
        self.welcome_container.set_style_pad_all(DisplayMetrics.pct_of_width(5), lv.PART.MAIN)
        self.welcome_container.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        self.welcome_container.set_flex_align(lv.FLEX_ALIGN.START, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
        self.welcome_container.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
        self.welcome_container.add_flag(lv.obj.FLAG.HIDDEN)
        # Opaque welcome screen bg follows the theme (pure black in dark mode,
        # pure white in light) — otherwise LVGL's default dark-grey shows through.
        _apply_screen_theme(self.welcome_container)

        welcome_title = lv.label(self.welcome_container)
        welcome_title.set_text("Lightning Piggy")
        welcome_title.set_style_text_font(FontManager.getFont(size=24), lv.PART.MAIN)
        welcome_title.set_style_margin_top(DisplayMetrics.pct_of_height(2), lv.PART.MAIN)
        welcome_title.add_flag(lv.obj.FLAG.CLICKABLE)

        welcome_subtitle = lv.label(self.welcome_container)
        self.welcome_subtitle = welcome_subtitle
        welcome_subtitle.set_style_text_font(FontManager.getFont(size=12), lv.PART.MAIN)
        welcome_subtitle.set_style_text_color(lv.color_hex(0x888888), lv.PART.MAIN)
        welcome_subtitle.set_long_mode(lv.label.LONG_MODE.WRAP)
        welcome_subtitle.set_width(lv.pct(90))
        welcome_subtitle.set_style_text_align(lv.TEXT_ALIGN.CENTER, lv.PART.MAIN)
        welcome_subtitle.add_flag(lv.obj.FLAG.CLICKABLE)

        welcome_instructions = lv.label(self.welcome_container)
        self.welcome_instructions = welcome_instructions
        welcome_instructions.set_style_text_font(FontManager.getFont(size=12), lv.PART.MAIN)
        welcome_instructions.set_long_mode(lv.label.LONG_MODE.WRAP)
        welcome_instructions.set_width(lv.pct(90))
        welcome_instructions.set_style_text_align(lv.TEXT_ALIGN.CENTER, lv.PART.MAIN)
        welcome_instructions.set_style_margin_top(DisplayMetrics.pct_of_height(2), lv.PART.MAIN)
        welcome_instructions.add_flag(lv.obj.FLAG.CLICKABLE)

        welcome_qr_label = lv.label(self.welcome_container)
        self.welcome_qr_label = welcome_qr_label
        welcome_qr_label.set_style_text_font(FontManager.getFont(size=10), lv.PART.MAIN)
        welcome_qr_label.set_style_text_color(lv.color_hex(0x888888), lv.PART.MAIN)
        welcome_qr_label.set_style_margin_top(DisplayMetrics.pct_of_height(2), lv.PART.MAIN)
        welcome_qr_label.add_flag(lv.obj.FLAG.CLICKABLE)

        welcome_qr = lv.qrcode(self.welcome_container)
        welcome_qr.set_size(round(DisplayMetrics.min_dimension() * 0.25))
        dark, light = self._qr_colors()
        welcome_qr.set_dark_color(dark)
        welcome_qr.set_light_color(light)
        welcome_qr.set_style_border_color(light, lv.PART.MAIN)
        welcome_qr.set_style_border_width(4, lv.PART.MAIN)
        welcome_url = "https://lightningpiggy.com/build"
        welcome_qr.update(welcome_url, len(welcome_url))
        welcome_qr.add_flag(lv.obj.FLAG.CLICKABLE)

        welcome_setup_btn = lv.button(self.welcome_container)
        welcome_setup_btn.set_size(lv.pct(60), lv.SIZE_CONTENT)
        welcome_setup_btn.set_style_margin_top(DisplayMetrics.pct_of_height(2), lv.PART.MAIN)
        welcome_setup_btn.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        welcome_setup_btn.set_style_border_width(1, lv.PART.MAIN)
        welcome_setup_btn.set_style_border_color(self._icon_color(), lv.PART.MAIN)
        welcome_setup_btn.add_event_cb(self.settings_button_tap, lv.EVENT.CLICKED, None)
        add_focus_border(welcome_setup_btn)
        welcome_setup_label = lv.label(welcome_setup_btn)
        self.welcome_setup_label = welcome_setup_label
        welcome_setup_label.set_style_text_font(FontManager.getFont(size=16), lv.PART.MAIN)
        welcome_setup_label.set_style_text_color(self._icon_color(), lv.PART.MAIN)
        welcome_setup_label.center()
        self._translate_welcome()

        # === Splash Screen (logo shown for 2 seconds on first launch) ===
        self.splash_container = lv.obj(self.main_screen)
        self.splash_container.set_size(lv.pct(100), lv.pct(100))
        self.splash_container.set_style_border_width(0, lv.PART.MAIN)
        # Splash bg is opaque and follows the theme — pure black in dark mode,
        # pure white in light. Without this, LVGL's default dark-grey leaks
        # through on first boot before _apply_qr_theme has had a chance to run.
        self.splash_container.set_style_bg_opa(lv.OPA.COVER, lv.PART.MAIN)
        _apply_screen_theme(self.splash_container)
        self.splash_container.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        self.splash_container.set_flex_align(lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
        self.splash_container.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
        self.splash_container.add_flag(lv.obj.FLAG.HIDDEN)

        splash_logo = lv.image(self.splash_container)
        splash_logo.set_src(f"{self.ASSET_PATH}lightningpiggy-logo.png")
        # Scale logo to 80% of screen width (original is 467x190)
        splash_target_width = DisplayMetrics.pct_of_width(80)
        splash_scale = splash_target_width / 467
        splash_logo.set_scale(round(splash_scale * 256))
        splash_logo.set_size(round(467 * splash_scale), round(190 * splash_scale))

        self.setContentView(self.main_screen)

    def onStart(self, main_screen):
        self.main_ui_set_defaults()

        # Initialize Confetti
        self.confetti = Confetti(main_screen, self.ICON_PATH, self.CONFETTI_ASSET_PATH, self.confetti_duration)

        # (The ESP32 BOOT-button watcher is started from onResume — the
        # framework always fires onResume right after onStart on launch,
        # and onResume alone when returning from the background, so one
        # call site covers both paths.)

        # Periodic stale-indicator check — runs every 60 s so the dot
        # appears even across periods with no wallet events (e.g. WiFi
        # offline with cached data on screen). Idempotent: fires
        # _refresh_stale_indicator which also runs on every success and
        # every error, so this is purely a safety net.
        self._stale_timer = lv.timer_create(self._stale_timer_tick, 60000, None)

    def _translate_welcome(self):
        self.welcome_subtitle.set_text(tr("An electronic piggy bank that accepts\nBitcoin sent over lightning"))
        self.welcome_instructions.set_text(tr(
            "To get started you will first need to setup a "
            "bitcoin enabled wallet, and then connect to it "
            "in this app. Visit lightningpiggy.com/build/ "
            "for instructions."
        ))
        self.welcome_qr_label.set_text(tr("Scan for more info:"))
        self.welcome_setup_label.set_text(lv.SYMBOL.SETTINGS + " " + tr("Setup"))

    _status = None

    def _show_status(self, template, *args):
        rendered = tr(template).format(*args)
        self._status = (template, args, rendered)
        self.payments_label.set_text(rendered)

    def _refresh_status(self):
        # A payment or a cached list may have replaced the last status.
        # Only redraw the original message if it is still on screen.
        if self._status:
            template, args, rendered = self._status
            if self.payments_label.get_text() == rendered:
                self._show_status(template, *args)

    def onResume(self, main_screen):
        super().onResume(main_screen)
        self._behind_qr = False
        piggy_notifications.clear()
        language = piggy_i18n.configure(self.prefs)
        if language != self._language:
            self._language = language
            self._translate_welcome()
            self._refresh_status()
        # Start — or re-attach — the ESP32 BOOT-button watcher (short press
        # swaps the active wallet, long press opens Settings; no-op on
        # desktop builds without machine.Pin). This is the only call site:
        # the framework fires onResume right after onStart on launch, and
        # onResume alone when LP returns from the background — where the
        # watcher task may have died while another activity was in the
        # foreground (observed on-device after a trip through the WiFi
        # settings screen). `_start_boot_button_watcher` is idempotent
        # (task-handle + heartbeat check) so the common already-running
        # case is a cheap no-op.
        self._start_boot_button_watcher()
        # Ensure the app's effective theme (local override or OS) is applied.
        # This never writes to OS prefs — see _apply_displaywallet_theme.
        _apply_displaywallet_theme(self.prefs)
        # Detect wallet config change EARLY (before _apply_qr_theme and before
        # the else branch below) so we can wipe the display state before any
        # code path repaints the previous wallet's data onto the now-visible
        # screen. In particular: the 15-second balance WidgetAnimator started
        # by balance_updated_cb keeps calling display_balance on each tick —
        # without lv.anim_delete() the animator overwrites our SYMBOL.REFRESH
        # for up to 15 seconds, which is exactly the "old balance lingers for
        # seconds after wallet switch" symptom.
        config_changed_old_wallet = None
        if self.splash_shown and ((self.wallet and self.wallet.is_running())
                                  or getattr(self, "_monitoring", False)):
            _current_key = self._wallet_config_key()
            if getattr(self, '_active_wallet_key', None) != _current_key:
                # Log only the wallet_type transition, NOT the full key tuples —
                # those contain URLs/readkeys/NWC secrets which would leak to
                # the serial console.
                _prev_type = (self._active_wallet_key[0]
                              if getattr(self, '_active_wallet_key', None) else None)
                _new_type = _current_key[0] if _current_key else None
                print("wallet config changed ({} -> {}) — restarting wallet".format(
                    _prev_type, _new_type))
                config_changed_old_wallet = self.wallet
                if config_changed_old_wallet:
                    config_changed_old_wallet.stop()
                else:
                    config_changed_old_wallet = piggy_notifications.stop()
                self._monitoring = False
                self._stop_other_wallet()
                self.wallet = None
                self._active_wallet_key = None
                # Drop cached display state so _apply_qr_theme's tail (which
                # re-renders self._last_balance and QR data) is a no-op.
                if hasattr(self, '_last_balance'):
                    del self._last_balance
                self.receive_qr_data = None
                # Cancel any in-flight balance animation on balance_label —
                # otherwise WidgetAnimator.change_widget keeps ticking
                # display_balance for the remainder of its duration (15s by
                # default), continuously resetting the label to the PREVIOUS
                # wallet's balance and overwriting our SYMBOL.REFRESH below.
                lv.anim_delete(self.balance_label, None)
                self.balance_label.set_text(lv.SYMBOL.REFRESH)
                self.balance_unit_label.set_text("")
                self.payments_label.set_text("")
                # Hide the QR widget until the new wallet emits a static
                # receive code. redraw_static_receive_code_cb un-hides it
                # when it has fresh data to draw. show_wallet_screen()
                # below specifically skips un-hiding receive_qr when
                # self.receive_qr_data is empty, so this hide persists
                # across went_online → show_wallet_screen.
                self.receive_qr.add_flag(lv.obj.FLAG.HIDDEN)
                # Config-change restart implies the previous error streak
                # (if any) is no longer meaningful for the new wallet —
                # reset so the red dot doesn't persist past the swap.
                self._reset_stale_tracking()
        # Re-apply theme-dependent styles (screen bg, QR colors) right away —
        # onCreate set these based on is_light_mode at construction time, before
        # our app-local override had a chance to flip it. On first launch after
        # a theme override is active, the onCreate bg colour is wrong; this
        # corrects it before the splash even runs.
        self._apply_qr_theme()
        cm = ConnectivityManager.get()
        cm.register_callback(self.network_changed)
        if not self.splash_shown:
            # First launch: show splash for 2 seconds, then proceed
            self.splash_shown = True
            self.splash_container.remove_flag(lv.obj.FLAG.HIDDEN)
            self._splash_timer = lv.timer_create(self._splash_done, 2000, None)
            self._splash_timer.set_repeat_count(1)
        else:
            # Returning from settings or other activity
            self._update_hero_image()
            self._update_hero_name()
            if config_changed_old_wallet is not None:
                # Starting the new wallet synchronously now would race against
                # the old wallet's async socket teardown — on ESP32 that
                # exhausts the TCP pool and the new connection fails. Defer
                # the restart until old_wallet.is_stopped() reports cleanup
                # is fully done.
                TaskManager.create_task(self._await_old_and_reconnect(config_changed_old_wallet))
                return
            if self.wallet and self.wallet.is_running():
                # Wallet already running — just redisplay, no re-fetch
                self._sync_other_wallet()
                if hasattr(self, '_last_balance'):
                    self.display_balance(self._last_balance)
                if self.wallet.payment_list and len(self.wallet.payment_list) > 0:
                    self.payments_label.set_text(str(self.wallet.payment_list))
            else:
                # Wallet not running — reconnect
                self.network_changed(cm.is_online())

    async def _await_old_and_reconnect(self, old_wallet):
        """Poll the old wallet's is_stopped() flag, then start the new one.

        Keeps a cap on the wait so a stuck teardown (e.g. a relay that
        won't close cleanly) doesn't lock out a reconnect. 5s is enough
        for a clean NWC relay close (WebSocket CLOSE + TCP FIN handshake);
        past that we proceed and hope the sockets are released by the
        time the new wallet actually opens connections."""
        for _ in range(50):
            if old_wallet.is_stopped():
                break
            await TaskManager.sleep(0.1)
        else:
            print("WARN: old wallet didn't fully stop in 5s; reconnecting anyway")
        cm = ConnectivityManager.get()
        self.network_changed(cm.is_online())

    def _slot_has_credentials(self, slot):
        """True iff slot has both a wallet_type AND the credentials its
        type requires (i.e. the wallet can actually run).

        Needed because `wallet_type<slot>` alone isn't enough: opening
        Wallet 2 settings pre-seeds wallet_type_2 = "onchain" so the lone
        on-chain radio renders pre-selected, but the user may back out
        before entering an xpub. From the main settings screen's
        perspective, that slot is NOT yet "configured" — the "Add an
        on-chain wallet" row should still show, not "Switch to On-chain".

        Per-type required fields:
            lnbits  → url + readkey   (LN address is optional)
            nwc     → nwc_url         (LN address is optional)
            onchain → xpub OR address (blockbook_url defaults; receive
                                       addr is optional; the
                                       `onchain_xpub` pref key holds
                                       either form, classified at
                                       wallet construction)
        """
        return _slot_credentials_present(self.prefs, slot)

    def _active_slot_and_suffix(self):
        """Return (slot_str, suffix) for the currently active wallet slot.
        Falls back to slot 1 if slot 2 is set active but unconfigured —
        e.g. user deleted slot 2's wallet_type or its credentials without
        flipping the active slot back. Uses `_slot_has_credentials` rather
        than just checking wallet_type_2, so a half-set-up slot 2 (type
        pre-seeded but xpub missing) is still treated as not-active-ready."""
        slot = self.prefs.get_string("active_wallet_slot", "1")
        if slot == "2" and not self._slot_has_credentials(2):
            print("Active slot 2 not configured, falling back to slot 1")
            editor = self.prefs.edit()
            editor.put_string("active_wallet_slot", "1")
            editor.commit()
            slot = "1"
        return slot, _slot_suffix(slot)

    def _wallet_config_key(self, slot=None):
        """Tuple uniquely identifying the active wallet's config. Changes
        to any of these prefs invalidate the running wallet — onResume uses
        this to detect when the user changed settings (or flipped the active
        slot) and restart cleanly.

        The optional receive-address override IS included for each wallet
        type so that if the override is changed through a code path that
        doesn't fire `changed_callback` (programmatic prefs write, a
        settings migration, a future settings UI), onResume still catches
        the change and forces a wallet restart — pessimistic but always
        correct. For the common UI-edit case,
        `_on_static_receive_code_changed` already handles the redraw and
        bumps `_active_wallet_key` to the new tuple, so onResume sees no
        change and skips the wallet restart entirely. Result: live update
        via the callback (no socket churn) with the config-key check as a
        defence-in-depth safety net.

        Only the active slot's override is included — changes to the
        inactive slot's override shouldn't restart the running wallet.
        The inactive slot's override takes effect on next slot switch
        (which re-reads prefs in went_online).

        `slot` gives the key of that slot instead of the active one."""
        if slot is None:
            slot, s = self._active_slot_and_suffix()
        else:
            s = _slot_suffix(slot)
        wt = self.prefs.get_string("wallet_type" + s)
        if wt == "lnbits":
            return (wt, slot,
                    self.prefs.get_string("lnbits_url" + s),
                    self.prefs.get_string("lnbits_readkey" + s),
                    self.prefs.get_string("lnbits_static_receive_code" + s))
        if wt == "nwc":
            return (wt, slot,
                    self.prefs.get_string("nwc_url" + s),
                    self.prefs.get_string("nwc_static_receive_code" + s))
        if wt == "onchain":
            # Pointing the same xpub at a different Blockbook is a real
            # config change — must trigger a wallet restart.
            return (wt, slot,
                    self.prefs.get_string("onchain_xpub" + s),
                    self.prefs.get_string("onchain_blockbook_url" + s),
                    self.prefs.get_string("onchain_static_receive_code" + s))
        return (wt, slot)

    def onPause(self, main_screen):
        leaving_app = self.destination not in (FullscreenQR, MainSettingsActivity)
        if leaving_app and getattr(self, "_splash_timer", None) is not None:
            # Do not let a paused screen claim a background wallet.
            self._splash_timer.delete()
            self._splash_timer = None
            self.splash_container.add_flag(lv.obj.FLAG.HIDDEN)
        # Settings or the full-screen QR can go straight to another app
        # without the main screen ever getting a second onPause.
        monitor = self.prefs.get_string("background_payments", "off") in ("notify", "oink")
        # A payment closes the full-screen QR and is celebrated, so there the
        # wallet stays with this screen (see balance_updated_cb).
        self._behind_qr = monitor and self.destination == FullscreenQR
        hand_over = leaving_app or (monitor and not self._behind_qr)
        if self.wallet and hand_over:
            self._leave_wallet()
        if hand_over:
            self._stop_other_wallet()
        if leaving_app:
            # The zoom covers the whole screen, so it must not follow the
            # user out of the app.
            if self.head_zoom:
                self.head_zoom.stop()
            if self.effects:
                self.effects.stop()
            # Restore the OS-level theme so the launcher and other apps see the
            # user's OS preference unmodified (our theme override only applies
            # while displaywallet is foregrounded).
            try:
                AppearanceManager.init(SharedPreferences("com.micropythonos.settings"))
            except Exception as e:
                print("displaywallet: failed to restore OS theme:", e)
        self.destination = None
        cm = ConnectivityManager.get()
        cm.unregister_callback(self.network_changed)

    def _on_background_changed(self, setting):
        piggy_notifications.change(setting, _background_oink)
        if setting in ("notify", "oink") and self.wallet and self.wallet.is_running():
            self._leave_wallet()
            self._stop_other_wallet()

    def _leave_wallet(self):
        setting = self.prefs.get_string("background_payments", "off")
        if setting != "off" and getattr(self, "_active_wallet_key", None) != self._wallet_config_key():
            setting = "off"
        if piggy_notifications.leave(self.wallet, setting, _background_oink):
            self._monitoring = True
            self.wallet = None

    def onDestroy(self, main_screen):
        # Home from settings/QR can destroy the wallet without another pause.
        if self.wallet and self.wallet.is_running():
            self._leave_wallet()
        self._stop_other_wallet()
        # Stop the BOOT button watcher (its task checks
        # self._boot_button_keep_running every 50 ms, so this will exit on
        # the next tick — no hard kill needed).
        self._boot_button_keep_running = False
        # Stop the periodic stale-indicator timer so it doesn't fire on a
        # dead Activity instance.
        if getattr(self, '_stale_timer', None) is not None:
            try:
                self._stale_timer.delete()
            except Exception:
                pass
            self._stale_timer = None
        if self.head_zoom:
            self.head_zoom.stop()
        if self.effects:
            self.effects.stop()
        # would be good to cleanup lv.layer_top() of those confetti images

    # ---- ESP32 BOOT button (GPIO0) handling ----------------------------------

    _BOOT_GPIO = 0
    _BOOT_GPIO_ESP32P4 = 35
    _BOOT_LONG_PRESS_MS = 800
    _BOOT_DEBOUNCE_MS = 30
    # Minimum gap between two accepted presses. Guards against a single
    # physical press being registered twice (mechanical release bounce),
    # which otherwise flipped the active wallet slot and immediately flipped
    # it back ("bounces back and doesn't switch").
    _BOOT_PRESS_COOLDOWN_MS = 400

    def _start_boot_button_watcher(self):
        """Wire up GPIO0 (BOOT button) for short/long press detection. Silent
        no-op on desktop builds without machine.Pin.

        Idempotent: safe to call repeatedly. Checks for a still-alive watcher
        task before starting a new one — without this, calling from both
        onStart and onResume would spawn racing watchers that would each
        flip `active_wallet_slot` on every press (back-and-forth), cancelling
        the user's swap. The check uses the stored task handle's `.done()`
        plus the `_boot_button_alive_ms` heartbeat the watcher loop updates
        every iteration; a stale heartbeat means the task died silently
        (the LP `MemoryError` traceback case from #45 demonstrated this is
        possible) and we should restart it.
        """
        try:
            from machine import Pin
        except ImportError:
            # Desktop build — no GPIO. Silently skip.
            self._boot_button_keep_running = False
            return

        # Idempotency: if we have a task handle and it's not done, AND the
        # heartbeat is recent (within 500 ms), the existing watcher is alive
        # and there's nothing to do. Otherwise fall through and (re-)start.
        existing = getattr(self, "_boot_button_task", None)
        last_alive = getattr(self, "_boot_button_alive_ms", None)
        if existing is not None:
            try:
                still_alive = not existing.done()
            except Exception:
                still_alive = True  # can't tell → assume alive, don't double-start
            if still_alive and last_alive is not None:
                if time.ticks_diff(time.ticks_ms(), last_alive) < 500:
                    return
            # Either the task is done or its heartbeat is stale — flag the
            # old loop to exit, then fall through to start a fresh one.
            self._boot_button_keep_running = False

        is_esp32p4 = "P4" in sys.implementation._machine.upper()
        gpio = DisplayWallet._BOOT_GPIO_ESP32P4 if is_esp32p4 else DisplayWallet._BOOT_GPIO
        try:
            self._boot_button_pin = Pin(gpio, Pin.IN, Pin.PULL_UP)
        except Exception as e:
            print("BOOT button: could not init GPIO{}: {}".format(gpio, e))
            self._boot_button_keep_running = False
            return
        self._boot_button_keep_running = True
        self._boot_button_alive_ms = time.ticks_ms()
        self._boot_button_task = TaskManager.create_task(self._boot_button_watcher_task())
        print("BOOT button: watcher started on GPIO{}".format(gpio))

    async def _boot_button_watcher_task(self):
        """Polling watcher with short/long press detection. Runs until onDestroy.

        Wrapped in try/except so any transient exception inside a press-handler
        (e.g. a prefs read failing during the first ~second of boot, an
        `lv.async_call` from a not-yet-attached widget, etc.) gets logged +
        skipped rather than silently killing the task. Earlier observation:
        on the very first cold boot the task occasionally showed up as
        `done:True` in `TaskManager.list_tasks()` with no visible error — most
        likely an unhandled exception in `_on_boot_button_*_press` firing
        during early startup. Hardening so even if the cause recurs the
        button keeps working.
        """
        pin = self._boot_button_pin
        debounce_s = self._BOOT_DEBOUNCE_MS / 1000
        while self._boot_button_keep_running:
            # Heartbeat for the idempotency check in _start_boot_button_watcher
            # — onResume reads this to decide whether the watcher is still
            # alive or needs a restart. A stale value means we silently died.
            self._boot_button_alive_ms = time.ticks_ms()
            try:
                if pin.value() == 0:  # active LOW: pressed
                    await TaskManager.sleep(debounce_s)
                    if pin.value() != 0:
                        # bounce — released too fast
                        continue
                    in_front = get_foreground_app() == self.appFullName
                    t0 = time.ticks_ms()
                    # Wait for a DEBOUNCED release: the button only counts as
                    # up once the pin reads HIGH and stays HIGH for one debounce
                    # window. The old code broke out on the first HIGH reading
                    # and handled the press while the button was still bouncing,
                    # so release bounce was seen as a second press.
                    while self._boot_button_keep_running:
                        if pin.value() == 0:          # pressed / bounced low
                            await TaskManager.sleep(0.02)
                            continue
                        await TaskManager.sleep(debounce_s)
                        if pin.value() != 0:          # still HIGH -> stably released
                            break
                    duration = time.ticks_diff(time.ticks_ms(), t0)
                    # Cooldown guard: ignore a press that lands within
                    # _BOOT_PRESS_COOLDOWN_MS of the previous one, so any
                    # residual double-detection can't flip-flop the wallet.
                    now = time.ticks_ms()
                    last = getattr(self, "_boot_last_press_ms", None)
                    if not in_front:
                        print("BOOT: another app is in front, ignoring")
                    elif last is not None and time.ticks_diff(now, last) < self._BOOT_PRESS_COOLDOWN_MS:
                        print("BOOT: press within {}ms cooldown, ignoring".format(self._BOOT_PRESS_COOLDOWN_MS))
                    else:
                        self._boot_last_press_ms = now
                        if duration >= self._BOOT_LONG_PRESS_MS:
                            self._on_boot_button_long_press()
                        else:
                            self._on_boot_button_short_press()
            except Exception as e:
                # Don't let one bad press tear out the whole watcher — log
                # and continue. The next iteration polls the pin again.
                print("BOOT watcher: caught exception, continuing: {}".format(e))
                import sys
                sys.print_exception(e)
            await TaskManager.sleep(0.05)
        # Helpful log if the loop ever exits cleanly (= onDestroy fired
        # or keep_running was flipped). Without this an unexpected exit
        # looked indistinguishable from a silent crash.
        print("BOOT watcher: loop exited (keep_running={})".format(
            self._boot_button_keep_running))

    def _on_boot_button_short_press(self):
        """Short press: switch active wallet, but only if a second wallet is configured."""
        if not self.prefs.get_string("wallet_type_2"):
            print("BOOT short press: no second wallet configured, ignoring")
            return
        current = self.prefs.get_string("active_wallet_slot", "1")
        new_value = "2" if current == "1" else "1"
        editor = self.prefs.edit()
        editor.put_string("active_wallet_slot", new_value)
        editor.commit()
        print("BOOT short press: switching active wallet {} -> {}".format(current, new_value))
        # UI work must run on the LVGL thread
        lv.async_call(self._restart_active_wallet, None)

    def _on_boot_button_long_press(self):
        """Long press: open Settings (same as tapping the cog)."""
        print("BOOT long press: opening Settings")
        lv.async_call(lambda *args: self.settings_button_tap(None), None)

    def _restart_active_wallet(self, *args):
        """Stop current wallet, repaint with the new slot's cached data,
        fire network_changed to start the new wallet. Mirrors the swap path
        in onResume — used when the swap is triggered from outside the
        Settings round-trip (e.g. by the BOOT button)."""
        if self.wallet:
            self.wallet.stop()
        self._stop_other_wallet()
        self.wallet = None
        self._active_wallet_key = None
        if hasattr(self, '_last_balance'):
            del self._last_balance
        self.receive_qr_data = None
        # Cancel any in-flight balance animation so the OLD wallet's animator
        # doesn't keep ticking display_balance during the swap.
        lv.anim_delete(self.balance_label, None)
        self.balance_label.set_text(lv.SYMBOL.REFRESH)
        self.payments_label.set_text("")
        # Hide the previous wallet's QR until the new slot's static_receive_code
        # is loaded (from cache or fresh fetch).
        self.receive_qr.add_flag(lv.obj.FLAG.HIDDEN)
        # New slot might have a different hero image / wallet type icon /
        # hero name — repaint all three. The wallet-type indicator is
        # repainted via went_online's _update_wallet_type_indicator call.
        self._update_hero_image()
        self._update_hero_name()
        cm = ConnectivityManager.get()
        self.network_changed(cm.is_online())

    def network_changed(self, online):
        print("displaywallet.py network_changed, now:", "ONLINE" if online else "OFFLINE")
        if online:
            self.went_online()
        else:
            self.went_offline()

    def _paint_from_cache(self, wallet_type, slot=None):
        """Paint balance, payments and QR from the on-disk cache slot for
        the given (`wallet_type`, `slot`) pair, if the cached fingerprints
        still match the current prefs. Returns True if anything was painted.

        `slot` defaults to whatever `_active_slot_and_suffix()` returns,
        so callers that don't care about cross-slot reads can omit it.

        Called from went_online() before wallet.start() so the UI shows
        the last-known data instantly while the network fetch is in
        flight. Any field whose fingerprint doesn't match comes back None
        and is left in its default (spinner / Connecting... text)."""
        if slot is None:
            slot, _ = self._active_slot_and_suffix()
        slot_key = wallet_cache.compute_slot_key(wallet_type, slot)
        creds_fp, qr_fp = wallet_cache.compute_fingerprints(wallet_type, self.prefs, slot=slot)
        cached = wallet_cache.load_slot(slot_key, creds_fp, qr_fp)
        painted_anything = False
        if cached["balance"] is not None:
            self.display_balance(cached["balance"])
            painted_anything = True
        if cached["payments"] is not None:
            self.payments_label.set_text(str(cached["payments"]))
            painted_anything = True
        if cached["static_receive_code"] is not None:
            self.receive_qr_data = cached["static_receive_code"]
            self.receive_qr.update(self.receive_qr_data, len(self.receive_qr_data))
            self.receive_qr.remove_flag(lv.obj.FLAG.HIDDEN)
            painted_anything = True
        if painted_anything:
            print("Cache: painted slot '{}' from disk".format(slot_key))
            # Seed the stale-tracking timer from the cache's last_updated so
            # the indicator reflects true age of the painted data, across
            # app restarts. If the slot is weeks old, the user sees an
            # orange/red dot the moment the app opens.
            #
            # Fallback: slots written by older builds (pre last_updated
            # support) don't have a timestamp. Treat those as "fresh right
            # now" so the dot doesn't appear immediately on cached data we
            # can't date — the next successful refresh will stamp a real
            # last_updated and future paints will use it.
            lu = cached.get("last_updated")
            if lu is None:
                lu = int(time.time())
                print("Cache: slot has no last_updated, seeding as now")
            self._last_success_ts = lu
            self._refresh_stale_indicator()
        return painted_anything

    # Colour palette for the stale indicator. Applied to the lightning_bolt
    # label's text color and as a recolor-overlay on the chain_link image —
    # the wallet-type icon doubles as the freshness signal so users don't
    # have to look at two different visual elements.
    _BOLT_COLOR_FRESH = 0xFFD700   # bright yellow — matches the initial style in onCreate
    _STALE_COLOR_WARN = 0xE69B1F   # amber / Bitcoin-orange
    _STALE_COLOR_ERROR = 0xDD2222  # red

    def _reposition_stale_indicator(self, timer=None):
        """Place the dot at the right end of the balance underline,
        centered vertically on it. That's the line drawn at y=35 from x=2
        to x=pct_of_width(100 - receive_qr_pct_of_display * 1.2), i.e. the
        visible separator under the balance text. Dot is 8x8 so we subtract
        half-size to centre it on the line endpoint."""
        if not hasattr(self, 'stale_indicator_dot'):
            return
        try:
            line_end_x = DisplayMetrics.pct_of_width(
                100 - self.receive_qr_pct_of_display * 1.2)
            line_y = self._balance_line_y()
            dot_half = 4
            # Nudge 6px up from the line centre so the dot sits cleanly in
            # the gap above the line, not overlapping the stroke.
            self.stale_indicator_dot.set_pos(
                line_end_x - dot_half, line_y - dot_half - 6)
        except Exception as e:
            print("stale_indicator: reposition exception:", e)

    def _set_stale_indicator(self, level):
        """Paint the wallet-type icon's color to convey fetch freshness.

        Reuses the existing ⚡ (lightning_bolt) / chain_link icon — no
        separate dot widget needed. Whichever icon is currently visible
        for the active slot's wallet type takes the color; the other is
        hidden by `_update_wallet_type_indicator` anyway so its recolor
        state is moot.

        `level` is one of:
            None / False / ''  — fresh (bolt → yellow, chain → native PNG colors)
            'warn'             — orange (>= 10 min since last update)
            'error'            — red    (>= 60 min since last update)

        Legacy stale_indicator_dot widget kept hidden permanently — code
        in onCreate that created it is left in place to avoid a churny
        diff, but it never reappears via this method.
        """
        if not hasattr(self, 'lightning_bolt'):
            return
        try:
            if level == 'error':
                color = self._STALE_COLOR_ERROR
            elif level == 'warn':
                color = self._STALE_COLOR_WARN
            else:
                color = self._BOLT_COLOR_FRESH
            # ⚡ is an lv.label — text color sets the glyph color directly.
            self.lightning_bolt.set_style_text_color(lv.color_hex(color), lv.PART.MAIN)
            # chain_link is an lv.image of a PNG — recolor + recolor_opa
            # tints all opaque pixels with `color` while preserving the
            # PNG's alpha mask. Clearing recolor_opa (TRANSP) restores
            # the native PNG appearance for the fresh state.
            if level in ('warn', 'error'):
                self.chain_link.set_style_image_recolor(lv.color_hex(color), lv.PART.MAIN)
                self.chain_link.set_style_image_recolor_opa(lv.OPA.COVER, lv.PART.MAIN)
            else:
                self.chain_link.set_style_image_recolor_opa(lv.OPA.TRANSP, lv.PART.MAIN)
            # Ensure the legacy dot stays hidden — superseded by the
            # icon-tint approach.
            if hasattr(self, 'stale_indicator_dot'):
                self.stale_indicator_dot.add_flag(lv.obj.FLAG.HIDDEN)
        except Exception as e:
            print("stale_indicator: exception:", e)

    def _note_successful_update(self):
        """Called whenever a balance or payments refresh lands successfully
        (including after a paint-from-cache with a fresh `last_updated`).
        Bumps _last_success_ts and refreshes the indicator."""
        self._last_success_ts = time.time()
        self._refresh_stale_indicator()

    def _reset_stale_tracking(self):
        """Called on a fresh wallet construction. Treats the construction
        itself as a reset point; the indicator stays hidden until
        STALE_WARN_THRESHOLD_S has elapsed with no successful update."""
        self._note_successful_update()

    def _refresh_stale_indicator(self):
        """Compute stale tier from time-since-last-successful-update and
        paint the dot. Called on every success, every error, and from a
        periodic lv.timer so the dot appears even while the wallet is
        stopped (e.g. offline with cached data on screen)."""
        last = getattr(self, '_last_success_ts', None)
        if last is None:
            # Never had a successful update or a cache hit this session —
            # don't show the dot; the spinner/"Connecting..." messaging
            # is already communicating state.
            self._set_stale_indicator(None)
            return
        # A combined balance is as old as the older of its two halves.
        if self._other_wallet_key is not None and self._other_success_ts is not None:
            last = min(last, self._other_success_ts)
        elapsed = time.time() - last
        if elapsed >= self.STALE_ERROR_THRESHOLD_S:
            tier = 'error'
        elif elapsed >= self.STALE_WARN_THRESHOLD_S:
            tier = 'warn'
        else:
            tier = None
        self._set_stale_indicator(tier)

    def _on_screen_contact(self, event):
        """Record the time of any touch on the screen. Used by
        _maybe_auto_scroll_payments_to_top to decide when to reset the
        payments view back to the most recent transactions. In LVGL 9
        events do NOT bubble to ancestors by default, so this callback
        has to be registered on every interactive widget directly (see
        the registration loop near the end of onCreate). A single
        screen-level listener would miss touches on child widgets."""
        try:
            self._last_screen_contact_ms = time.ticks_ms()
        except Exception:
            # time.ticks_ms() can fail on some boards; treat absence as
            # "never touched" — auto-scroll just won't fire, no crash.
            pass

    def _maybe_auto_scroll_payments_to_top(self):
        """If the user scrolled the payments area down and then hasn't
        touched the screen for AUTO_SCROLL_PAYMENTS_INACTIVITY_MS, scroll
        the list back to the top so the most recent transactions are the
        ones a passer-by sees. No-op if already at top, no-op if the
        screen has never been touched (fresh boot, nothing to revert)."""
        if not hasattr(self, 'payments_container'):
            return
        last = getattr(self, '_last_screen_contact_ms', None)
        if last is None:
            return
        try:
            elapsed = time.ticks_diff(time.ticks_ms(), last)
        except Exception:
            return
        if elapsed < self.AUTO_SCROLL_PAYMENTS_INACTIVITY_MS:
            return
        if self.payments_container.get_scroll_y() == 0:
            return
        print("DisplayWallet: auto-scrolling payments back to top after {}s inactivity".format(elapsed // 1000))
        # `True` = animated, so the user (if they happen to glance back)
        # sees the slide rather than a hard snap. Matches the cue we use
        # in redraw_payments_cb on new transactions.
        self.payments_container.scroll_to_y(0, True)

    def _stale_timer_tick(self, timer):
        self._refresh_stale_indicator()
        self._maybe_auto_scroll_payments_to_top()

    def went_online(self):
        if self.wallet and self.wallet.is_running():
            print("wallet is already running, nothing to do") # might have come from the QR activity
            # Make sure the config key is stamped while a wallet is running.
            # If it's None here (e.g. went_online was re-entered via the
            # onResume network-callback registration before the previous start
            # finished stamping it), onResume's "_active_wallet_key != key"
            # check would read None != key on every settings round-trip and
            # needlessly restart the wallet — repainting the stale cached
            # balance before the fresh fetch (the "balance momentarily
            # changes" flicker).
            if getattr(self, '_active_wallet_key', None) is None:
                self._active_wallet_key = self._wallet_config_key()
            self._sync_other_wallet()
            return
        slot, s = self._active_slot_and_suffix()
        wallet_type = self.prefs.get_string("wallet_type" + s)
        if not wallet_type:
            piggy_notifications.stop()
            self.show_welcome_screen()
            return # nothing is configured, nothing to do
        self.show_wallet_screen()
        # Know the other wallet's cached balance before painting. This also
        # stops the other wallet if it is the one about to become active:
        # two running NWCWallets would share NostrManager's callbacks.
        self._sync_other_wallet(run=False)
        # Paint from cache before constructing the wallet, so the user sees
        # last-known data immediately. Fingerprint mismatch (config change)
        # returns nothing painted and we fall through to the spinner.
        painted_from_cache = self._paint_from_cache(wallet_type, slot)
        if self.prefs.get_string("background_payments", "off") not in ("notify", "oink"):
            piggy_notifications.stop()
        self._monitoring = False
        resumed = piggy_notifications.take(
            wallet_cache.compute_slot_key(wallet_type, slot),
            wallet_cache.compute_fingerprints(wallet_type, self.prefs, slot=slot))
        if resumed is not None:
            self.wallet = resumed
            self._active_wallet_key = self._wallet_config_key()
            resumed.balance_updated_cb = self.balance_updated_cb
            resumed.payments_updated_cb = self.redraw_payments_cb
            resumed.static_receive_code_updated_cb = self.redraw_static_receive_code_cb
            resumed.error_cb = self.error_cb
            resumed.poll_success_cb = self._note_successful_update
            self._update_wallet_type_indicator()
            self.redraw_static_receive_code_cb()
            # Restoring a session is not a successful network poll. In
            # particular, do not advance the cached last-success timestamp.
            if resumed.last_known_balance is not None:
                self.display_balance(resumed.last_known_balance)
            elif getattr(self, "_last_balance", None) is None:
                self._show_connecting(wallet_type)
            if resumed.payment_list:
                self.payments_label.set_text(str(resumed.payment_list))
            elif resumed.last_known_balance is not None:
                self._show_status("Connected.\nNo payments yet.")
            last = getattr(resumed, "last_poll_success", None)
            if last is not None:
                self._last_success_ts = last
            self._refresh_stale_indicator()
            count = self._payments_to_show()
            if resumed.PAYMENTS_TO_SHOW != count:
                resumed.payments_refetch_wanted = count > resumed.PAYMENTS_TO_SHOW
                resumed.PAYMENTS_TO_SHOW = count
            try:
                resumed.request_refresh()
            except Exception as e:
                self.error_cb(e)
            self._sync_other_wallet()
            piggy_notifications.clear()
            return
        if wallet_type == "lnbits":
            try:
                self.wallet = LNBitsWallet(
                    self.prefs.get_string("lnbits_url" + s),
                    self.prefs.get_string("lnbits_readkey" + s))
                # ensure_lightning_prefix wraps the LNURL/lud16 with
                # `lightning:` for QR-scanner compatibility (idempotent
                # on already-prefixed values; passes empty through).
                self.wallet.static_receive_code = ensure_lightning_prefix(
                    self.prefs.get_string("lnbits_static_receive_code" + s))
                self.redraw_static_receive_code_cb()
            except Exception as e:
                self.error_cb(tr("Couldn't initialize LNBits wallet because: {}").format(e))
                return
        elif wallet_type == "nwc":
            try:
                self.wallet = NWCWallet(self.prefs.get_string("nwc_url" + s))
                self.wallet.static_receive_code = ensure_lightning_prefix(
                    wallet_cache.nwc_receive_override(self.prefs, s))
                self.redraw_static_receive_code_cb()
            except Exception as e:
                self.error_cb(tr("Couldn't initialize NWC Wallet because: {}").format(e))
                return
        elif wallet_type == "onchain":
            try:
                blockbook_url = self.prefs.get_string("onchain_blockbook_url" + s) or None
                self.wallet = OnchainWallet(
                    self.prefs.get_string("onchain_xpub" + s),
                    blockbook_url=blockbook_url,
                )
                # Settings override (a user-supplied BIP21 URI / static address)
                # wins; otherwise the wallet auto-rotates per-poll.
                self.wallet.static_receive_code = self.prefs.get_string("onchain_static_receive_code" + s)
                self.redraw_static_receive_code_cb()
            except Exception as e:
                self.error_cb(tr("Couldn't initialize On-chain wallet because: {}").format(e))
                return
        else:
            self.error_cb(tr("No or unsupported wallet type configured: '{}'").format(wallet_type))
            return
        # Per-slot user setting overrides each wallet class's hard-coded
        # `PAYMENTS_TO_SHOW = 21` default. LNBits / NWC use this as the
        # `limit=` parameter on their list_transactions backend call;
        # onchain fetches all transactions from Blockbook regardless,
        # so the cap there is enforced at display time via head_str
        # rather than at fetch time.
        self.wallet.PAYMENTS_TO_SHOW = self._payments_to_show()
        # Stamp the (per-wallet-type, per-slot) cache identity onto the wallet
        # so its handle_new_* writes land in the correct slot with matching
        # fingerprints. slot_key = "{type}_{slot}" → e.g. "lnbits_1", "onchain_2".
        self.wallet.slot_key = wallet_cache.compute_slot_key(wallet_type, slot)
        self.wallet.creds_fingerprint, self.wallet.qr_fingerprint = \
            wallet_cache.compute_fingerprints(wallet_type, self.prefs, slot=slot)
        # Stamp the config key so onResume can detect future changes.
        self._active_wallet_key = self._wallet_config_key()
        # Fresh wallet session — reset stale tracking.
        self._reset_stale_tracking()
        # Re-apply conditional wallet-type indicator visibility (was hidden
        # during the cache-paint phase to avoid showing the previous
        # wallet's icon during a slot/type switch).
        self._update_wallet_type_indicator()
        if not painted_from_cache and not (hasattr(self, '_last_balance') and self._last_balance):
            self._show_connecting(wallet_type)
        # by now, self.wallet can be assumed
        self.wallet.start(self.balance_updated_cb, self.redraw_payments_cb, self.redraw_static_receive_code_cb, self.error_cb)
        # Hook the per-poll success signal so the stale indicator resets
        # even when balance/payments don't change across polls. `start()`
        # doesn't take this as a positional arg to keep the signature
        # stable for existing callers; DisplayWallet attaches it after.
        self.wallet.poll_success_cb = self._note_successful_update
        self._sync_other_wallet()

    def _show_connecting(self, wallet_type):
        self.balance_label.set_text(lv.SYMBOL.REFRESH)
        self.balance_unit_label.set_text("")
        self._show_status("\nConnecting to {} backend.\n\nIf this takes too long, it might be down or something's wrong with the settings.", wallet_type)

    # ---- Combined Balance ----------------------------------------------------

    def _slot_to_add(self):
        """The slot whose balance is added to the active wallet's: the other
        one, or None when Combined Balance is off or no wallet is set up
        there."""
        if self.prefs.get_string("combined_balance", "off") != "on":
            return None
        slot, _ = self._active_slot_and_suffix()
        other = "1" if slot == "2" else "2"
        return other if self._slot_has_credentials(other) else None

    def _sync_other_wallet(self, run=True):
        """Bring the other wallet in line with the settings: load its cached
        balance when it is new here, stop it when it is no longer wanted, and
        start it if `run` and it isn't running yet."""
        slot = self._slot_to_add()
        key = self._wallet_config_key(slot) if slot else None
        if key != self._other_wallet_key:
            self._stop_other_wallet()
            self._other_wallet_key = key
            self._other_balance = None
            self._other_success_ts = None
            if key:
                creds_fp, qr_fp = wallet_cache.compute_fingerprints(key[0], self.prefs, slot=slot)
                cached = wallet_cache.load_slot(
                    wallet_cache.compute_slot_key(key[0], slot), creds_fp, qr_fp)
                self._other_balance = cached["balance"]
                self._other_success_ts = cached["last_updated"]
        if key and run and self._other_wallet is None:
            self._start_other_wallet(key[0], slot)

    def _start_other_wallet(self, wallet_type, slot):
        s = _slot_suffix(slot)
        try:
            if wallet_type == "lnbits":
                other = LNBitsWallet(
                    self.prefs.get_string("lnbits_url" + s),
                    self.prefs.get_string("lnbits_readkey" + s))
            elif wallet_type == "nwc":
                other = NWCWallet(self.prefs.get_string("nwc_url" + s))
                other.static_receive_code = ensure_lightning_prefix(
                    wallet_cache.nwc_receive_override(self.prefs, s))
                other.PAYMENTS_TO_SHOW = self._payments_to_show(s)
            else:
                other = OnchainWallet(
                    self.prefs.get_string("onchain_xpub" + s),
                    blockbook_url=self.prefs.get_string("onchain_blockbook_url" + s) or None)
        except Exception as e:
            print("Combined Balance: couldn't initialize the other wallet: {}".format(e))
            return
        other.balance_only = True
        other.slot_key = wallet_cache.compute_slot_key(wallet_type, slot)
        other.creds_fingerprint, other.qr_fingerprint = \
            wallet_cache.compute_fingerprints(wallet_type, self.prefs, slot=slot)
        self._other_wallet = other
        # A fresh start, as _reset_stale_tracking does for the active wallet.
        self._other_success_ts = time.time()
        other.start(self._other_balance_updated_cb, None, None, self._other_error_cb)
        other.poll_success_cb = self._note_other_success

    def _stop_other_wallet(self):
        if self._other_wallet:
            self._other_wallet.stop()
            self._other_wallet = None

    def _other_balance_updated_cb(self, sats_added=0):
        """The other wallet's balance is known or changed: redraw the sum. No
        confetti or sound: those belong to the wallet on screen, whose
        payments list shows what came in."""
        if self._other_wallet is None or self._other_wallet.last_known_balance is None:
            return
        self._other_balance = self._other_wallet.last_known_balance
        if hasattr(self, '_last_balance'):
            self.display_balance(self._last_balance)

    def _note_other_success(self):
        self._other_success_ts = time.time()
        self._refresh_stale_indicator()

    def _other_error_cb(self, error):
        print("Combined Balance: the other wallet reports: {}".format(error))
        self._refresh_stale_indicator()

    def went_offline(self):
        monitor = self.prefs.get_string("background_payments", "off") in ("notify", "oink")
        if not monitor:
            piggy_notifications.stop()
        # Check the ACTIVE slot's wallet_type, not slot 1's: a user with slot 2
        # active but slot 1 unconfigured would otherwise see the welcome
        # screen instead of the offline message. Mirrors went_online's pattern.
        slot, s = self._active_slot_and_suffix()
        wallet_type = self.prefs.get_string("wallet_type" + s)
        if not wallet_type:
            piggy_notifications.stop()
            self.show_welcome_screen()
            return
        if self.wallet:
            # Keep the existing retry loop available if Home is pressed
            # before Wi-Fi recovers. No new wallet is created offline.
            if monitor and self.wallet.is_running():
                self._leave_wallet()
            else:
                self.wallet.stop()
        self._stop_other_wallet()
        self._sync_other_wallet(run=False)
        if hasattr(self, '_last_balance'):
            # Combined Balance may have been switched while offline.
            self.display_balance(self._last_balance)
        # Cold-boot-offline path: the app just launched and WiFi isn't up
        # yet, so went_online hasn't run. Paint from cache here too so the
        # user still sees their last-known balance/QR while offline.
        if not (hasattr(self, '_last_balance') and self._last_balance):
            self.show_wallet_screen()
            self._paint_from_cache(wallet_type, slot)
        # Don't overwrite cached data with offline message
        if not (hasattr(self, '_last_balance') and self._last_balance):
            self._show_status("WiFi is not connected, can't talk to wallet...")

    def show_welcome_screen(self):
        """Hide wallet widgets, show welcome container."""
        for w in self.wallet_container_widgets:
            w.add_flag(lv.obj.FLAG.HIDDEN)
        # Hide the stale-indicator dot too — it lives outside
        # wallet_container_widgets so it isn't auto-shown when we return
        # to the wallet screen, but when we go to the welcome screen it
        # must explicitly hide.
        if hasattr(self, 'stale_indicator_dot'):
            self.stale_indicator_dot.add_flag(lv.obj.FLAG.HIDDEN)
        self.welcome_container.remove_flag(lv.obj.FLAG.HIDDEN)
        WidgetAnimator.show_widget(self.welcome_container)

    def show_wallet_screen(self):
        """Hide welcome container, show wallet widgets."""
        self.welcome_container.add_flag(lv.obj.FLAG.HIDDEN)
        for w in self.wallet_container_widgets:
            # Leave the receive-QR hidden if we don't yet have data for it —
            # otherwise a wallet restart (NWC → LNBits or vice versa) would
            # un-hide the QR widget with the PREVIOUS wallet's pixels still
            # rendered, showing the old QR for however long it takes the new
            # wallet to emit its own static_receive_code. redraw_static_receive_code_cb
            # will un-hide it when fresh data arrives.
            if w is self.receive_qr and not self.receive_qr_data:
                continue
            # The wallet-type indicators are mutually exclusive — let
            # _update_wallet_type_indicator() decide which one to show
            # based on the active wallet, rather than un-hiding both here.
            if w is self.lightning_bolt or w is self.chain_link:
                continue
            w.remove_flag(lv.obj.FLAG.HIDDEN)
        # Re-apply mutually-exclusive indicator visibility AFTER the blanket
        # un-hide above (otherwise both would briefly appear together).
        self._update_wallet_type_indicator()

    def _update_wallet_type_indicator(self):
        """Show exactly one wallet-type icon next to the QR area, based on
        the active slot's wallet type. Lightning (LNBits/NWC) → yellow ⚡;
        on-chain → pink chain-link. Anything else → both hidden."""
        if not hasattr(self, 'lightning_bolt'):
            return  # Called before onCreate completed (test path)
        _, s = self._active_slot_and_suffix()
        wt = self.prefs.get_string("wallet_type" + s)
        if wt in ("lnbits", "nwc"):
            self.lightning_bolt.remove_flag(lv.obj.FLAG.HIDDEN)
            self.chain_link.add_flag(lv.obj.FLAG.HIDDEN)
        elif wt == "onchain":
            self.lightning_bolt.add_flag(lv.obj.FLAG.HIDDEN)
            self.chain_link.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self.lightning_bolt.add_flag(lv.obj.FLAG.HIDDEN)
            self.chain_link.add_flag(lv.obj.FLAG.HIDDEN)

    def _splash_done(self, timer):
        """Called after splash duration. Fade out splash and show appropriate screen.

        network_changed → went_online/went_offline both call
        _paint_from_cache, so the on-disk cache is replayed instantly
        for the currently-configured wallet type before (or in place of)
        the network fetch. Per-slot caching + fingerprint invalidation
        means there's no cross-wallet leakage: if the user switched
        wallet_type or changed credentials since the last run, the
        fingerprint won't match and the cache returns empty."""
        self._splash_timer = None
        WidgetAnimator.hide_widget(self.splash_container, duration=500)
        cm = ConnectivityManager.get()
        self.network_changed(cm.is_online())


    def _icon_color(self):
        """Return icon color based on current theme."""
        if not AppearanceManager.is_light_mode():
            return lv.color_white()
        return lv.color_black()

    @staticmethod
    def _asset_exists(path):
        import os
        try:
            os.stat(path)
            return True
        except OSError:
            return False

    def _update_hero_image(self):
        """Show or hide the hero image based on the active slot's settings."""
        _, s = self._active_slot_and_suffix()
        hero = self.prefs.get_string("hero_image" + s, "lightningpiggy")
        # Always position the container in the same spot
        qr_size = DisplayMetrics.pct_of_width(self.receive_qr_pct_of_display)
        qr_bottom_y = qr_size + 16
        screen_h = DisplayMetrics.height()
        # Density-aware mascot size: native 80x100 on classic screens,
        # 1.5x (120x150) on hdpi-class screens so the hero keeps its
        # intended share of a bigger panel instead of shrinking.
        # 2x (160x200) on xhdpi-class screens.
        factor = _hero_size_factor(DisplayMetrics.width(), screen_h)
        container_w = int(HERO_BASE_W * factor)
        container_h = int(HERO_BASE_H * factor)
        self.hero_container.set_size(container_w, container_h)
        gap = (screen_h - qr_bottom_y - container_h) // 2
        # `gap - 6` (was gap - 10) gives the hero an extra ~4 px of
        # clearance below the QR widget, so the QR's bottom quiet zone
        # reaches the spec-recommended 4 modules even though the QR widget
        # is anchored near the top-right of the screen.
        self.hero_container.align_to(self.receive_qr, lv.ALIGN.OUT_BOTTOM_MID, 0, gap - 6)
        custom = None
        if hero == CUSTOM_HERO_VALUE:
            custom = piggy_hero_import.load_hero_image(self.prefs.get_string(CUSTOM_HERO_KEY + s))
            if custom is None:
                # The imported file is gone: show the default hero instead.
                hero = "lightningpiggy"
        if custom is not None:
            dsc, _, image_w, image_h = custom
            self.hero_image.set_src(dsc)
            self.hero_image.set_pivot(image_w // 2, image_h // 2)
            self.hero_image.set_scale(_custom_hero_zoom(container_w, image_w))
            self.hero_image.center()
            self.hero_image.remove_flag(lv.obj.FLAG.HIDDEN)
            # LVGL draws straight from these bytes: keep them referenced.
            self._custom_hero = custom
        elif hero and hero != "none":
            src, zoom = _resolve_hero_src(self.ICON_PATH, hero, factor,
                                          self._asset_exists)
            self.hero_image.set_src(src)
            self._custom_hero = None
            # zoom != 256 only on the mdpi-fallback path: scale around the
            # source image's center so the art stays centered in the
            # container. Always set both so switching hero/screen never
            # inherits a stale zoom from a previous selection.
            # (With xhdpi the fallback can also be the hdpi file.)
            self.hero_image.set_pivot(*_hero_pivot(factor, zoom))
            self.hero_image.set_scale(zoom)
            self.hero_image.center()
            self.hero_image.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self.hero_image.add_flag(lv.obj.FLAG.HIDDEN)
        self._layout_hero_name()
        # Re-anchor the stale-indicator dot on the (new) mascot position.
        # Go through _reposition_stale_indicator so the layout-flush +
        # coord read logic is shared between onCreate and hero-image swaps.
        self._reposition_stale_indicator()

    def _play_payment_sound(self, setting=None):
        """Play the configured payment sound. Never raises: no speaker, a
        missing file, or an older MPOS without AudioManager just means
        silence, the balance update must not be affected. Returns the
        player, or None for silence."""
        try:
            if setting is None:
                setting = self.prefs.get_string("payment_sound", "off")
            path = _pick_payment_sound(setting)
            if not path:
                return
            from mpos import AudioManager
            output = _payment_sound_output(AudioManager)
            if output is None:
                return
            player = AudioManager.player(
                file_path=path,
                stream_type=AudioManager.STREAM_NOTIFICATION,
                output=output,
            )
            player.start()
            return player
        except Exception as e:
            print(f"payment sound failed: {e}")

    def _start_animation(self, choice, sound):
        """Start the animation for `choice` (the payment_animation pref, ""
        while nothing was chosen) and `sound`, the payment sound that plays
        ("random" already resolved). The Biiiit... cooooin! sound gets a
        zoom into its head's mouth, unless one of the effects was chosen.
        A zoom that can't start (too little memory) falls back to the
        confetti or the default effect. Returns True for a zoom."""
        if not _payment_animation_enabled(choice):
            return False
        if choice not in _PAYMENT_EFFECTS:
            zoom = _PAYMENT_SOUND_ZOOM.get(sound)
            if zoom and self._start_head_zoom(zoom):
                return True
        if choice == "confetti":
            if self.effects:
                self.effects.stop()
            self.confetti.start()
            return False
        self._start_effect(choice if choice in _PAYMENT_EFFECTS else PAYMENT_ANIMATION_DEFAULT)
        return False

    def _start_effect(self, effect):
        """Start (or restart) one of the effects of piggy_payment_effects.py,
        in place of an animation that still runs."""
        if self.head_zoom:
            self.head_zoom.stop()
        self._clear_confetti()
        try:
            if self.effects is None:
                self.effects = PaymentEffects()
            self.effects.start(effect)
        except Exception as e:
            print(f"payment effect failed: {e}")

    def _clear_confetti(self):
        if self.confetti:
            self.confetti.stop()
            self.confetti._clear_confetti()

    def _start_head_zoom(self, zoom):
        """Start (or restart) the head zoom; False if it didn't start."""
        try:
            if self.head_zoom is None:
                self.head_zoom = HeadZoom(
                    self.ASSET_PATH + zoom["image"], zoom["size"], zoom["centre"],
                    zoom["mouth"], zoom["opening"], zoom["closeup"], zoom["duration"])
            if not self.head_zoom.start():
                return False
        except Exception as e:
            print(f"head zoom failed: {e}")
            return False
        # Confetti from an earlier payment would keep falling under the
        # zoom, drawn for nothing.
        self._clear_confetti()
        if self.effects:
            self.effects.stop()
        return True

    def _celebrate_payment(self):
        """Animation and sound for a received payment. The sound is chosen
        once, so with "random" the animation follows the sound that plays."""
        sound = _resolve_payment_sound(self.prefs.get_string("payment_sound", "off"))
        zoom = self._start_animation(self.prefs.get_string("payment_animation", ""), sound)
        player = self._play_payment_sound(sound)
        if zoom:
            self.head_zoom.follow(player)

    def _on_payment_animation_changed(self, new_value):
        # Preview: the new animation runs once so the choice is
        # visible right away (the stock radio screen reports after Save).
        # No sound plays here, so with "random" Confetti previews the usual
        # confetti.
        if _payment_animation_enabled(new_value) and self.confetti:
            try:
                self._start_animation(new_value, self.prefs.get_string("payment_sound", "off"))
            except Exception as e:
                print(f"animation preview failed: {e}")

    def _on_payment_sound_changed(self, new_value):
        # Preview the newly chosen sound so the user hears what they picked
        # (for "random" that is one of the two, like a real payment would).
        self._play_payment_sound(new_value)

    def _on_hero_image_changed(self, new_value):
        """Called when hero image setting changes."""
        self._update_hero_image()

    def _update_hero_name(self):
        """Read the active slot's `hero_name<suffix>` pref and update the
        label below the hero image. Empty pref → label hidden. Per-slot,
        so switching wallets refreshes the label to the new slot's value.
        Safe to call before the widget exists (no-op via hasattr guard) —
        the slot-switch path runs before onCreate finishes wiring widgets
        on the very first paint.

        The full name is set on the label (no character limit);
        `_layout_hero_name` fits it under the hero, ending it with "..."
        only if it is too wide even in the smaller font."""
        if not hasattr(self, 'hero_name_label'):
            return
        _, s = self._active_slot_and_suffix()
        name = self.prefs.get_string("hero_name" + s) or ""
        self._hero_name_text = name
        self.hero_name_label.set_text(name)
        if name:
            self.hero_name_label.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self.hero_name_label.add_flag(lv.obj.FLAG.HIDDEN)
        self._layout_hero_name()

    def _layout_hero_name(self):
        """Fit the hero name label under the hero, between the payments
        list and the settings gear (see `_hero_name_layout`). A no-op until onCreate has created
        the gear, and for an empty name. Measures the stored name, not
        `get_text()`, because LVGL's DOTS mode rewrites the label's text."""
        if not hasattr(self, 'settings_icon') or not hasattr(self, 'hero_name_label'):
            return
        name = getattr(self, '_hero_name_text', "")
        if not name:
            return
        self.main_screen.update_layout()
        hero, qr, payments, gear = lv.area_t(), lv.area_t(), lv.area_t(), lv.area_t()
        self.hero_container.get_coords(hero)
        self.receive_qr.get_coords(qr)
        self.payments_container.get_coords(payments)
        self.settings_icon.get_coords(gear)
        fonts = [_density_font(b) for b in _HERO_NAME_FONT_BASES]
        sizes = [_text_size(name, f) for f in fonts]
        index, x1, y1, width, dots = _hero_name_layout(
            [w for w, _ in sizes], [h for _, h in sizes],
            hero.x1, hero.x2, hero.y2,
            max(qr.x1, payments.x2 + 1), (gear.x1, gear.y1, gear.y2),
            DisplayMetrics.width(), DisplayMetrics.height())
        label = self.hero_name_label
        label.set_style_text_font(fonts[index], lv.PART.MAIN)
        label.set_long_mode(lv.label.LONG_MODE.DOTS if dots else lv.label.LONG_MODE.CLIP)
        label.set_size(width, sizes[index][1])  # one line, so DOTS can't wrap
        label.align_to(self.hero_container, lv.ALIGN.OUT_BOTTOM_LEFT, x1 - hero.x1, y1 - (hero.y2 + 1))

    def _on_hero_name_changed(self, new_value):
        """Called when the user saves the Hero Name setting. Refreshes
        the on-screen label immediately so the new name shows without
        requiring an app restart."""
        self._update_hero_name()

    PAYMENTS_TO_SHOW_MIN = 1
    PAYMENTS_TO_SHOW_MAX = 42  # keep below UniqueSortedList.MAX_ITEMS (50)
    PAYMENTS_TO_SHOW_DEFAULT = 21

    def _payments_to_show(self, s=None):
        """Return the active slot's `payments_to_show` setting as an int,
        clamped to [PAYMENTS_TO_SHOW_MIN, PAYMENTS_TO_SHOW_MAX]. Falls
        back to PAYMENTS_TO_SHOW_DEFAULT (21) when the pref is empty,
        unset, or non-numeric — keeps the wallet usable even if the
        user types nonsense into the text field. `s` is the suffix of
        another slot to read instead."""
        if s is None:
            _, s = self._active_slot_and_suffix()
        raw = self.prefs.get_string("payments_to_show" + s, "")
        try:
            n = int(raw) if raw else self.PAYMENTS_TO_SHOW_DEFAULT
        except (ValueError, TypeError):
            n = self.PAYMENTS_TO_SHOW_DEFAULT
        if n < self.PAYMENTS_TO_SHOW_MIN:
            n = self.PAYMENTS_TO_SHOW_MIN
        elif n > self.PAYMENTS_TO_SHOW_MAX:
            n = self.PAYMENTS_TO_SHOW_MAX
        return n

    def _on_payments_to_show_changed(self, new_value):
        """Called when the user saves the Transactions Shown setting.

        Validates the raw pref to a clamped integer 1..42, writes the
        normalised value back to prefs (so a "20" entered when the cap
        is 42 sticks, and "100" gets stored as 42 — predictable for the
        next time the user opens the setting), updates the running
        wallet's instance `PAYMENTS_TO_SHOW` (overrides the class
        default; next fetch will request the new count from the
        backend), and re-renders the on-screen list with the new
        limit so the visible count updates immediately rather than
        waiting for the next poll cycle.

        Note: the FETCH count won't drop instantly when the user lowers
        the cap — the existing cached payment_list still has the
        previously-fetched entries until the next poll replaces it. The
        head_str slice below ensures only the new count is shown in the
        meantime."""
        _, s = self._active_slot_and_suffix()
        key = "payments_to_show" + s
        raw = self.prefs.get_string(key, "")
        try:
            n = int(raw) if raw else self.PAYMENTS_TO_SHOW_DEFAULT
        except (ValueError, TypeError):
            n = self.PAYMENTS_TO_SHOW_DEFAULT
        if n < self.PAYMENTS_TO_SHOW_MIN:
            n = self.PAYMENTS_TO_SHOW_MIN
        elif n > self.PAYMENTS_TO_SHOW_MAX:
            n = self.PAYMENTS_TO_SHOW_MAX
        # Persist the clamped value so future reads see the validated
        # form rather than whatever raw string the user typed.
        if str(n) != raw:
            editor = self.prefs.edit()
            editor.put_string(key, str(n))
            editor.commit()
        if self.wallet:
            # A higher limit needs a longer list than the one fetched: ask
            # the wallet's next poll for it (see Wallet.payments_refetch_wanted).
            if n > (getattr(self.wallet, "PAYMENTS_TO_SHOW", 0) or 0):
                self.wallet.payments_refetch_wanted = True
            self.wallet.PAYMENTS_TO_SHOW = n
            # Instant on-screen refresh — slice the existing payment_list
            # to the new limit. UniqueSortedList.head_str(n) handles the
            # truncation; falls back gracefully when payment_list is None
            # or empty (e.g. wallet hasn't completed first fetch yet).
            pl = getattr(self.wallet, "payment_list", None)
            if pl and len(pl) > 0 and hasattr(pl, "head_str"):
                self.payments_label.set_text(pl.head_str(n))

    def _on_static_receive_code_changed(self, new_value):
        """Called when the user edits any "Optional ... Address" override
        in Settings → Wallet — `lnbits_static_receive_code`,
        `nwc_static_receive_code`, or `onchain_static_receive_code`,
        for slot 1 or slot 2.

        Re-syncs the currently-active wallet's `static_receive_code`
        from prefs and triggers an immediate QR redraw, so the new
        value shows up without requiring an app restart.

        Multi-wallet behaviour: only the *active* slot's override is
        read here. If the user edited the *inactive* slot's override,
        the active slot's value is unchanged and this is a no-op for
        the visible state — the inactive slot's new value is correctly
        saved to prefs and will take effect on the next slot switch
        (which already re-reads prefs via `went_online`). The fix is
        therefore safe to wire on every LN-address setting regardless
        of which slot it belongs to.

        Also updates `_active_wallet_key` so the subsequent `onResume`
        doesn't see a "config changed" and waste cycles restarting the
        active wallet — the override change is handled live, no socket
        churn needed.
        """
        if self.wallet:
            _, s = self._active_slot_and_suffix()
            wt = self.prefs.get_string("wallet_type" + s)
            if wt == "lnbits":
                override = self.prefs.get_string("lnbits_static_receive_code" + s)
            elif wt == "nwc":
                override = wallet_cache.nwc_receive_override(self.prefs, s)
            elif wt == "onchain":
                override = self.prefs.get_string("onchain_static_receive_code" + s)
            else:
                override = ""
            if override:
                # For Lightning wallets (LNBits/NWC), normalise via the
                # `lightning:` URI prefix so the user can paste a bare
                # `user@host` or `LNURL1…` and still get a scanner-friendly
                # QR. The helper is a no-op for on-chain `bitcoin:…` URIs
                # so this single line handles all wallet types.
                self.wallet.static_receive_code = ensure_lightning_prefix(override)
        self.redraw_static_receive_code_cb()
        # Keep the active-config key in sync so onResume's "config
        # changed → restart wallet" branch doesn't fire redundantly.
        if hasattr(self, '_active_wallet_key'):
            self._active_wallet_key = self._wallet_config_key()

    def _qr_colors(self):
        """Return (dark_color, light_color) tuple based on current theme."""
        if not AppearanceManager.is_light_mode():
            return (lv.color_white(), lv.color_black())
        return (lv.color_black(), lv.color_white())

    def _balance_plate_color(self):
        """Background colour for the balance-text occlusion panel — matches
        the home screen so the panel is invisible except where it covers the
        wallet-type logo behind a long balance string."""
        return lv.color_white() if AppearanceManager.is_light_mode() else lv.color_black()

    def _apply_qr_theme(self):
        """Reapply theme-dependent styles (screen bg, QR colors, icon tints)."""
        # Screen background follows light/dark mode — otherwise the hardcoded
        # bg from onCreate lingers after a theme toggle.
        if AppearanceManager.is_light_mode():
            self.main_screen.set_style_bg_color(lv.color_white(), lv.PART.MAIN)
        else:
            self.main_screen.set_style_bg_color(lv.color_black(), lv.PART.MAIN)
        # Keep the balance-text occlusion panel matching the (possibly just
        # toggled) screen background.
        plate = self._balance_plate_color()
        self.balance_label.set_style_bg_color(plate, lv.PART.MAIN)
        self.balance_unit_label.set_style_bg_color(plate, lv.PART.MAIN)
        dark, light = self._qr_colors()
        self.receive_qr.set_dark_color(dark)
        self.receive_qr.set_light_color(light)
        self.receive_qr.set_style_border_color(light, lv.PART.MAIN)
        if self.receive_qr_data:
            self.receive_qr.update(self.receive_qr_data, len(self.receive_qr_data))
        # Settings-cog icon colour tracks the theme (white in dark mode, black in light).
        if hasattr(self, 'settings_icon'):
            self.settings_icon.set_style_text_color(self._icon_color(), lv.PART.MAIN)
        # Hero name label colour tracks the theme for the same reason —
        # otherwise a theme flip leaves it the previous colour and either
        # vanishes (e.g. white text on light bg) or stays high-contrast
        # against the wrong backdrop.
        if hasattr(self, 'hero_name_label'):
            self.hero_name_label.set_style_text_color(self._icon_color(), lv.PART.MAIN)
        # Splash + welcome containers are opaque overlays; keep their bg in sync
        # with the screen so a theme flip while either is visible doesn't leave
        # a stale dark-grey rectangle behind.
        if getattr(self, 'splash_container', None) is not None:
            _apply_screen_theme(self.splash_container)
        if getattr(self, 'welcome_container', None) is not None:
            _apply_screen_theme(self.welcome_container)
        # Re-render balance in case denomination setting changed
        if hasattr(self, '_last_balance'):
            self.display_balance(self._last_balance)

    def update_payments_label_font(self):
        self.payments_label.set_style_text_font(self.payments_label_fonts[self.payments_label_current_font], lv.PART.MAIN)

    def payments_label_clicked(self, event):
        if self._is_screen_locked():
            return
        self.payments_label_current_font = (self.payments_label_current_font + 1) % len(self.payments_label_fonts)
        self.update_payments_label_font()
        editor = self.prefs.edit()
        editor.put_string(_PAYMENTS_FONT_PREF, str(_PAYMENTS_FONT_SIZES[self.payments_label_current_font]))
        editor.commit()

    def _balance_line_y(self):
        """y of the line under the balance."""
        if self._big_balance_fonts:
            return _BIG_BALANCE_UNDERLINE_Y
        return _balance_underline_y(_screen_density_factor())

    def _size_big_balance(self, number_text, unit_text):
        """Give the balance the largest fonts that keep it left of the
        wallet-type icon, all on the same baseline. Returns how far the unit
        label moves down from the number's bottom edge to share it too."""
        self.main_screen.update_layout()
        icon_x = min(self.lightning_bolt.get_x(), self.chain_link.get_x())
        limit = icon_x - _BIG_BALANCE_GAP - 2  # the number starts at x=2
        # Each label is 2 px wider than its text and the two overlap by 2 px.
        widths = [_text_size(number_text, number)[0] + _text_size(unit_text, unit)[0] + 2
                  for number, unit in self._big_balance_fonts]
        number_font, unit_font = self._big_balance_fonts[_first_fit(widths, limit)]
        top_font = self._big_balance_fonts[0][0]
        y = _BIG_BALANCE_Y + (top_font.line_height - top_font.base_line) - (number_font.line_height - number_font.base_line)
        self.balance_label.set_style_text_font(number_font, lv.PART.MAIN)
        self.balance_unit_label.set_style_text_font(unit_font, lv.PART.MAIN)
        self.balance_label.align(lv.ALIGN.TOP_LEFT, 2, y)
        return unit_font.base_line - number_font.base_line

    def display_balance(self, balance):
         """Show `balance`, the active wallet's own balance. With Combined
         Balance on, the other wallet's is added here, at the last moment, so
         `_last_balance` and the count-up animation stay the active wallet's."""
         self._last_balance = balance
         other_unknown = False
         if self._other_wallet_key is not None:
             if self._other_balance is None:
                 other_unknown = True
             else:
                 balance += self._other_balance
         # Slot-aware denom read: slot 1 uses `balance_denomination`,
         # slot 2 uses `balance_denomination_2` (multi-wallet).
         _, s = self._active_slot_and_suffix()
         denom = self.prefs.get_string("balance_denomination" + s, "sats")
         Payment.use_symbol = (denom == "\u20bf symbol")
         self.balance_label.align(lv.ALIGN.TOP_LEFT, 2, 0)
         # Split the balance into a big number + a smaller unit suffix.
         # See onCreate for the layout reasoning. Each branch sets
         # `number_text` (rendered in the big font) and `unit_text`
         # (rendered in the small font, to the right). The \u20bf-symbol mode
         # has no unit suffix since the glyph IS the unit indicator.
         if denom == "\u20bf symbol":
             sats = int(round(balance))
             number_text = "\u20bf" + NumberFormat.format_number(sats)
             unit_text = ""
         elif denom == "sats":
             sats = int(round(balance))
             number_text = NumberFormat.format_number(sats)
             unit_text = " sat" if sats == 1 else " sats"
         elif denom == "bits":
             number_text = format_sats_as(balance, 2)
             unit_text = " bit" if balance == 100 else " bits"
         elif denom == "ubtc":
             number_text = format_sats_as(balance, 2)
             unit_text = " micro-BTC"
         elif denom == "mbtc":
             number_text = format_sats_as(balance, 5)
             unit_text = " milli-BTC"
         elif denom == "btc":
             number_text = format_sats_as(balance, 8)
             unit_text = " BTC"
         else:
             # Unknown denomination \u2014 defensive fallback that mirrors the
             # pre-split single-string behaviour (everything in the big font).
             number_text = str(balance)
             unit_text = ""
         if other_unknown:
             # Not the whole sum yet: say so, instead of passing off one
             # wallet's balance as the combined one.
             unit_text += " + " + lv.SYMBOL.REFRESH
         unit_dy = self._size_big_balance(number_text, unit_text) if self._big_balance_fonts else 0
         self.balance_label.set_text(number_text)
         self.balance_unit_label.set_text(unit_text)
         # Re-align the unit label every time we update because the number
         # label's content-fitted width changes with each new value \u2014 the
         # unit needs to follow.
         self.balance_unit_label.align_to(self.balance_label, lv.ALIGN.OUT_RIGHT_BOTTOM, -2, unit_dy)

    def balance_updated_cb(self, sats_added=0):
        print(f"balance_updated_cb(sats_added={sats_added})")

        if self.fullscreenqr.has_foreground():
            self.fullscreenqr.finish()
        elif self._behind_qr and sats_added > 0 and self.wallet:
            # Another app was opened from the full-screen QR: alert there.
            self._behind_qr = False
            self._leave_wallet()
            self._stop_other_wallet()
            if self.wallet is None:
                piggy_notifications.received(sats_added)
                return

        if sats_added > 0:
            self._celebrate_payment()

        balance = self.wallet.last_known_balance
        print(f"balance: {balance}")

        if balance is None:
            print("Not drawing balance because it's None")
            return

        # Successful refresh — bump last-success timestamp and re-evaluate
        # the stale indicator (usually hides the dot).
        self._note_successful_update()

        # Mark as connected even if balance == 0
        if getattr(self.wallet, "payment_list", None) is not None:
            if len(self.wallet.payment_list) == 0:
                # Wallet reports empty — but if we previously painted
                # payments from cache they're still on-screen and accurate
                # for the last session; don't overwrite with "Connected."
                # until fetch_payments has actually run and confirmed.
                # A freshly-constructed wallet has payment_list == [] before
                # its first fetch, so we rely on the fetch_payments triggered
                # inside handle_new_balance to repaint.
                if not (hasattr(self, '_last_balance') and self._last_balance):
                    self._show_status("Connected.\nNo payments yet.")
            else:
                self.payments_label.set_text(str(self.wallet.payment_list))
        else:
            self._show_status("Connected.")

        # Paint the final balance synchronously before handing off to the
        # animator. Two edge cases were leaving the screen blank until the
        # user left the app and came back:
        #   1. Zero-delta animations (sats_added == 0) don't always tick
        #      display_change, so the label kept whatever stale text it had.
        #   2. WidgetAnimator wraps display_change in _safe_widget_access,
        #      which silently swallows LvReferenceError — if the label was
        #      briefly orphaned during a wallet swap, the animator's ticks
        #      would no-op and the balance would never render.
        # Calling display_balance directly first guarantees the label shows
        # the current balance; the animator then rolls from begin -> end
        # over the confetti duration as usual.
        self.display_balance(balance)
        # The count-up animation is only meaningful when sats actually moved,
        # and LVGL's animator stores its values as 32-bit ints. A balance (or
        # its start value) above 2**31-1 sats (~21.47 BTC) overflows: the
        # animator ticks display_balance with the clamped 2147483647, which
        # renders as "21.47 BTC" mid-roll before snapping back to the real
        # value — exactly the "107 -> 21 -> 107" flash on large on-chain
        # balances. Skip the animator in both cases; the display_balance call
        # above already painted the correct full-precision value.
        _INT32_MAX = 2147483647
        begin_value = balance - sats_added
        if sats_added != 0 and balance <= _INT32_MAX and begin_value <= _INT32_MAX:
            WidgetAnimator.change_widget(
                self.balance_label,
                anim_type="interpolate",
                duration=self.confetti_duration,
                delay=0,
                begin_value=begin_value,
                end_value=balance,
                display_change=self.display_balance
            )

    def redraw_payments_cb(self):
        # Called from the wallet's polling task. MicroPython asyncio is
        # single-threaded and cooperative, so this runs on the same event
        # loop as LVGL — direct widget writes are safe between awaits.
        self.payments_label.set_text(str(self.wallet.payment_list))
        # Scroll the transactions area back to the top so any new tx is
        # immediately visible — even if the user had previously scrolled
        # down to inspect older entries. `True` = animated; gives a brief
        # slide-up cue that the list changed. No-op when already at top.
        if hasattr(self, 'payments_container'):
            self.payments_container.scroll_to_y(0, True)
        # Successful payments refresh — bump last-success timestamp.
        self._note_successful_update()

    def redraw_static_receive_code_cb(self):
        # Settings override (for the active slot's wallet type) wins if present.
        _, s = self._active_slot_and_suffix()
        wallet_type = self.prefs.get_string("wallet_type" + s)
        override = None
        if wallet_type == "nwc":
            override = wallet_cache.nwc_receive_override(self.prefs, s)
        elif wallet_type == "lnbits":
            override = self.prefs.get_string("lnbits_static_receive_code" + s)
        elif wallet_type == "onchain":
            override = self.prefs.get_string("onchain_static_receive_code" + s)
        # Normalise the override before it reaches the QR encoder. The pref
        # is stored raw (whatever the user typed); the helper adds the
        # `lightning:` URI scheme for lud16 / LNURL / BOLT11 to improve QR
        # scanner compatibility, and is a no-op for `bitcoin:…` URIs and
        # values that already carry a scheme. Without this, the override
        # bypasses every other prefixing site (wallet construction +
        # `_on_static_receive_code_changed`) because the QR is rendered
        # straight from prefs here.
        override = ensure_lightning_prefix(override)
        # Next, the wallet's own discovered receive code (from backend / NWC lud16).
        wallet_code = self.wallet.static_receive_code if self.wallet else None
        # Pick the first non-empty source; fall through to whatever's already
        # set (e.g. painted from the cache by _paint_from_cache) so we don't
        # wipe a valid QR when neither override nor wallet-side code is
        # populated yet — typical right after went_online, before the wallet
        # has had a chance to fetch_static_receive_code.
        if override:
            self.receive_qr_data = override
        elif wallet_code:
            self.receive_qr_data = wallet_code
        # else: keep self.receive_qr_data as-is
        if not self.receive_qr_data:
            print("Warning: redraw_static_receive_code_cb() did not find one in the settings or the wallet, nothing to show")
            return
        self.receive_qr.update(self.receive_qr_data, len(self.receive_qr_data))
        # Un-hide the QR widget (it's hidden during wallet-switch resets in
        # onResume so the previous wallet's QR doesn't linger on screen).
        self.receive_qr.remove_flag(lv.obj.FLAG.HIDDEN)

    def error_cb(self, error):
        if self.wallet and self.wallet.is_running():
            # Don't overwrite cached payments with error if we have cached data
            if hasattr(self, '_last_balance') and self._last_balance:
                print(f"WARNING: {error} (keeping cached data on screen)")
            else:
                # Avoid retaining the error and its traceback as a status.
                if isinstance(error, piggy_i18n.WalletError):
                    error = error.display_text()
                self.payments_label.set_text(str(error))
        # An error means time-since-last-success keeps growing. Recompute
        # the tier opportunistically so the dot updates without waiting
        # for the next timer tick. The timer still runs in the background
        # as a safety net for periods with no events (e.g. wallet stopped
        # while WiFi is down).
        self._refresh_stale_indicator()

    def settings_button_tap(self, event):
        self.destination = MainSettingsActivity  # prevent wallet.stop() in onPause
        intent = Intent(activity_class=MainSettingsActivity)
        intent.putExtra("prefs", self.prefs)
        intent.putExtra("language", piggy_i18n.configure(self.prefs))
        intent.putExtra("settings", self._settings_rows())
        intent.putExtra("build_rows", self._settings_rows)
        self.startActivity(intent)

    def _settings_rows(self):
        # "Wallet" always points at the *active* slot (so editing this row
        # changes the wallet the user is looking at). One row is
        # contextual: if no slot-2 wallet exists, show "Add wallet" at the
        # bottom (opens slot 2 in WalletSettingsActivity); once slot 2 is
        # configured, show "Switch to <other-type>" above Screen Lock, which
        # flips the active slot on tap and drops back to the main display.
        active_slot, _ = self._active_slot_and_suffix()
        active_slot_int = int(active_slot)
        other_slot = 2 if active_slot_int == 1 else 1
        other_suffix = _slot_suffix(other_slot)
        other_wallet_type = self.prefs.get_string("wallet_type" + other_suffix)
        # Shared callback bundle for both Wallet entries below. Only the
        # static_receive_code (Optional LN Address / Optional Receive
        # Address) override needs live-redraw on save; URL / readkey /
        # NWC URL / xpub / Blockbook URL changes already trip
        # `_wallet_config_key()` and onResume restarts the wallet.
        _wallet_callbacks = {"static_receive_code": self._on_static_receive_code_changed}
        settings_rows = [
            {"title": "Wallet", "key": "wallet_type", "ui": "activity",
             "activity_class": WalletSettingsActivity,
             # Display the active slot's wallet type as a friendly label
             # ("Lightning" for nwc/lnbits, "On-chain" for onchain) rather
             # than the raw stored value. Same helper as the "Switch to X"
             # button below — keeps both rows speaking the same user-
             # facing vocabulary.
             "placeholder": _wallet_row_label(self.prefs, active_slot_int),
             "_label": lambda prefs, slot=active_slot_int: _wallet_row_label(prefs, slot),
             "_slot": active_slot_int,
             "_callbacks": _wallet_callbacks},
            {"title": "Customise", "key": "customise", "ui": "activity",
             "activity_class": CustomiseSettingsActivity,
             "placeholder": tr("Unit, hero image, sound and animation"),
             "_callbacks": {"background_payments": self._on_background_changed,
                            "denomination": self._on_denomination_changed, "hero_image": self._on_hero_image_changed, "hero_name": self._on_hero_name_changed, "payments_to_show": self._on_payments_to_show_changed, "payment_sound": self._on_payment_sound_changed, "payment_animation": self._on_payment_animation_changed}},
            {"title": "Screen Lock", "key": "screen_lock", "activity_class": True,
             "placeholder": _screen_lock_label(self.prefs),
             "_label": _screen_lock_label},
        ]
        # "Configured" needs to mean "credentials present", not just
        # "wallet_type is set" — opening Wallet 2 settings pre-seeds
        # wallet_type_2 = "onchain" before the user has entered an xpub,
        # and we shouldn't flip the row to "Switch to On-chain" until
        # there's actually a wallet there to switch to.
        other_configured = self._slot_has_credentials(other_slot)
        if other_configured and self._slot_has_credentials(active_slot_int):
            # Two wallets to add up. Goes above Screen Lock.
            settings_rows.insert(2, {
                "title": "Combined Balance", "key": "combined_balance", "activity_class": True,
                "placeholder": _combined_balance_label(self.prefs),
                "_label": _combined_balance_label,
            })
        if not other_configured:
            # No second wallet yet — offer to set one up. Slot 2 is locked
            # to on-chain (the wallet-type radio in WalletSettingsActivity
            # offers only that option), so name the row explicitly rather
            # than the vague "Add wallet" — the user learns what they're
            # adding before they tap.
            settings_rows.append({
                "title": "Add an on-chain wallet",
                "key": "wallet_type",
                "ui": "activity",
                "activity_class": WalletSettingsActivity,
                "placeholder": tr("Track an xpub alongside Lightning"),
                "_slot": other_slot,
                "_callbacks": _wallet_callbacks,
            })
        else:
            # Second wallet exists — offer a one-tap switch. Use the
            # friendly display name (e.g. "Lightning" for nwc/lnbits)
            # rather than the raw stored value.
            settings_rows.insert(-1, {
                "title": tr("Switch to {}").format(_friendly_wallet_type(other_wallet_type)),
                "key": "__switch_active_wallet",
                "activity_class": True,  # routed inline by MainSettingsActivity
                "placeholder": tr("Flip the active wallet"),
            })
        _translate_rows(settings_rows)
        settings_rows.insert(2, piggy_i18n.language_setting())
        return settings_rows

    HERO_CYCLE = [value for _, value in HERO_OPTIONS]
    DENOMINATION_CYCLE = ["sats", "₿ symbol", "bits", "ubtc", "mbtc", "btc"]

    def _is_screen_locked(self):
        return self.prefs.get_string("screen_lock", "off") == "on"

    def hero_image_clicked_cb(self, event):
        """Cycle through hero images on tap — writes to the active slot's
        hero_image pref so a per-slot choice (Piggy on slot 1, Penguin on
        slot 2) is preserved across wallet switches."""
        if self._is_screen_locked():
            return
        _, s = self._active_slot_and_suffix()
        key = "hero_image" + s
        current = self.prefs.get_string(key, "lightningpiggy")
        # The slot's own image joins the cycle once it has one.
        cycle = _hero_cycle(self.HERO_CYCLE, _custom_hero_path(self.prefs, s) is not None)
        try:
            idx = cycle.index(current)
        except ValueError:
            idx = 0
        next_hero = cycle[(idx + 1) % len(cycle)]
        editor = self.prefs.edit()
        editor.put_string(key, next_hero)
        editor.commit()
        self._update_hero_image()

    def balance_label_clicked_cb(self, event):
        """Cycle through balance denominations on tap — writes to the active
        slot's denomination pref so each wallet remembers its own display
        format independently."""
        if self._is_screen_locked():
            return
        _, s = self._active_slot_and_suffix()
        key = "balance_denomination" + s
        current = self.prefs.get_string(key, "sats")
        try:
            idx = self.DENOMINATION_CYCLE.index(current)
        except ValueError:
            idx = 0
        next_denom = self.DENOMINATION_CYCLE[(idx + 1) % len(self.DENOMINATION_CYCLE)]
        editor = self.prefs.edit()
        editor.put_string(key, next_denom)
        editor.commit()
        if hasattr(self, '_last_balance'):
            self.display_balance(self._last_balance)
        if self.wallet and self.wallet.payment_list and len(self.wallet.payment_list) > 0:
            self.payments_label.set_text(str(self.wallet.payment_list))

    def _on_denomination_changed(self, new_value):
        """Called when balance denomination setting changes."""
        if hasattr(self, '_last_balance'):
            self.display_balance(self._last_balance)
        if self.wallet and self.wallet.payment_list and len(self.wallet.payment_list) > 0:
            self.payments_label.set_text(str(self.wallet.payment_list))

    def main_ui_set_defaults(self):
        self.balance_label.set_text(tr("Welcome!"))
        self.balance_unit_label.set_text("")
        self.payments_label.set_text(lv.SYMBOL.REFRESH)

    def qr_clicked_cb(self, event):
        print("QR clicked")
        if self._is_screen_locked():
            return
        if not self.receive_qr_data:
            return
        self.destination = FullscreenQR
        self.startActivity(Intent(activity_class=self.fullscreenqr).putExtra("receive_qr_data", self.receive_qr_data))

    def _egg_tap(self, event):
        """Hidden easter egg: three taps on the wallet-type indicator (the ⚡
        bolt or the on-chain link) within ~1.2s launch Lightning Piggy Jump."""
        now = time.ticks_ms()
        if time.ticks_diff(now, self._egg_last) > self.EGG_TAP_WINDOW_MS:
            self._egg_count = 0
        self._egg_last = now
        self._egg_count += 1
        if self._egg_count >= 3:
            self._egg_count = 0
            self._launch_easter_egg()

    def _launch_easter_egg(self):
        # `dino` is imported lazily (only when the egg is triggered) so the
        # ~20 KB game module isn't loaded on every wallet startup. But MPOS
        # only keeps the app's `assets/` dir on sys.path DURING app load and
        # restores (removes) it afterwards — by the time this click handler
        # runs, `assets/` is gone from the path and a bare `from dino import`
        # raises "no module named 'dino'". Re-insert the app's assets dir
        # (derived from __file__ for host-portability) before importing so
        # the lazy import resolves.
        try:
            import sys
            asset_dir = __file__.rsplit("/", 1)[0]
            if asset_dir not in sys.path:
                sys.path.insert(0, asset_dir)
            from dino import DinoJump
            self.startActivity(Intent(activity_class=DinoJump))
        except Exception as e:
            print("easter egg launch failed:", e)
