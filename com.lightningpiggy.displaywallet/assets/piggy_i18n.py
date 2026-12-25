"""Wallet UI text. English lives at the call sites. Load just one catalogue."""
import json

LANGUAGES = (
    ("English", "en"),
    ("Français", "fr"),
    ("Español", "es"),
    ("Magyar", "hu"),
    ("简体中文", "zh-Hans"),
)
PREFERENCE = "language_override"
_CATALOGUE_DIR = "apps/com.lightningpiggy.displaywallet/res/values/"
_language = "en"
_messages = {}


def _system_language():
    try:
        from mpos.i18n import get_language
        return get_language()
    except ImportError:
        # Also works on firmware predating mpos.i18n.
        from mpos import SharedPreferences
        return SharedPreferences("com.micropythonos.settings").get_string("language", "en")


def _available_languages():
    # The Chinese font lives on the data partition and may be absent
    # after a wipe or when the app is installed on older firmware.
    from mpos import FontManager
    supports = getattr(FontManager, "supports_chinese", None)
    if supports and supports():
        return LANGUAGES
    return tuple(pair for pair in LANGUAGES if pair[1] != "zh-Hans")


def resolve_language(preference, system_language):
    code = system_language if preference == "system" else preference
    for _, supported in _available_languages():
        if code == supported:
            return code
    return "en"


def _read_catalogue(code):
    if code == "en":
        return {}
    with open(_CATALOGUE_DIR + code + ".json") as source:
        messages = json.load(source)
    if not isinstance(messages, dict):
        raise ValueError("invalid catalogue")
    return messages


def configure(prefs):
    """Call at app start and on resume. Never write the OS preference."""
    global _language, _messages
    preference = prefs.get_string(PREFERENCE, "system")
    code = resolve_language(preference, _system_language() if preference == "system" else None)
    if code != _language:
        _messages = {}
        try:
            _messages = _read_catalogue(code)
        except (OSError, ValueError, MemoryError):
            code = "en"
        _language = code
    return code


def message(text):
    """Mark a constant for translation later, when the UI is displayed."""
    return text


def tr(text):
    translated = _messages.get(text)
    if isinstance(translated, str) and translated:
        return translated
    return text


def language_label(prefs, active_code):
    # Display the effective language, including after an unavailable or
    # corrupt catalogue caused an English fallback.
    for name, code in _available_languages():
        if active_code == code:
            if prefs.get_string(PREFERENCE, "system") == "system":
                return tr("System default") + " (" + name + ")"
            return name
    return "English"


def language_setting():
    return {
        "title": tr("Language"), "key": PREFERENCE, "ui": "radiobuttons",
        "ui_options": [(tr("System default"), "system")] + list(_available_languages()),
        "default_value": "system",
    }


class WalletError(RuntimeError):
    """Keep the original diagnostic for logs, translating only on screen."""
    def __init__(self, template, *values):
        super().__init__(template.format(*values))
        self.template = template
        self.values = values

    def display_text(self):
        return tr(self.template).format(*self.values)
