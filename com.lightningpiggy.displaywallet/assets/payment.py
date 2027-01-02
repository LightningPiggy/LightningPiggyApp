# Payment class — one entry in the on-screen transaction list.
#
# Amounts are always stored as signed integer satoshis (negative = outgoing /
# fee-only self-transfer); the unit shown to the user is always sats too,
# regardless of whether the balance label is set to bits / micro-BTC / etc.
# The only display variation is whether to use the "₿" prefix vs the "sats"
# suffix (`use_symbol` toggle), and the thousands separator follows the
# MicroPythonOS NumberFormat preference (US "1,234", EU "1.234", etc.) so
# transaction amounts match the balance label's separator style.

from piggy_i18n import tr

try:
    from mpos import NumberFormat
    _HAVE_NUMBER_FORMAT = True
except ImportError:
    # Fallback for builds before MPOS 0.9.1 (when NumberFormat was added).
    # str() gives no thousands separator, but the app still renders correctly.
    _HAVE_NUMBER_FORMAT = False


def _format_sats(amount):
    """Render a signed satoshi integer with the user's MPOS-configured
    thousands separator. Falls back to bare str() if NumberFormat isn't
    available (pre-0.9.1 firmware)."""
    if _HAVE_NUMBER_FORMAT:
        return NumberFormat.format_number(int(amount))
    return str(int(amount))


# The two helpers below calculate in integers only. On the ESP32, decimal
# numbers have about 7 digits: too few for a large balance in BTC, or for one
# counted in millisats.

def msat_to_sats(msat):
    """Round millisats to whole sats, with halves going to the even sat like
    round() does."""
    sats, rest = divmod(int(msat), 1000)
    if rest > 500 or (rest == 500 and sats & 1):
        sats += 1
    return sats


def format_sats_as(sats, decimals):
    """Render satoshis in a unit of 10**decimals sats (2: bits, 5: milli-BTC,
    8: BTC), in the user's number format and without trailing zeros."""
    sats = int(round(sats))
    whole, rest = divmod(abs(sats), 10 ** decimals)
    text = ("-" if sats < 0 else "") + NumberFormat.format_number(whole)
    if rest:
        digits = "0" * (decimals - len(str(rest))) + str(rest)
        text += NumberFormat.get_separators()[0] + digits.rstrip("0")
    return text


class Payment:
    use_symbol = False  # When True, use ₿ prefix instead of "sats" suffix

    def __init__(self, epoch_time, amount_sats, comment, generated=False):
        self.epoch_time = epoch_time
        self.amount_sats = amount_sats
        self.comment = comment
        self.generated = generated

    def _display_comment(self):
        # Wallet-generated captions keep their original cache and sort keys.
        # Never pass a sender's memo through the catalogue.
        if not self.generated:
            return self.comment
        if self.comment == "Time to Start Stacking!":
            return tr(self.comment)
        parts = self.comment.split(" ")
        parts[-1] = tr(parts[-1])
        if len(parts) == 3:
            month, day, status = parts
            return tr(month + " {}").format(day) + " " + status
        return " ".join(parts)

    def __str__(self):
        amount_str = _format_sats(self.amount_sats)
        if Payment.use_symbol:
            amount = "₿" + amount_str
        else:
            amount = amount_str + (" sat" if self.amount_sats == 1 else " sats")
        if self.comment:
            return f"{amount}: {self._display_comment()}"
        template = tr("{} received!") if self.amount_sats > 0 else tr("{} spent")
        return template.format(amount)

    def __eq__(self, other):
        if not isinstance(other, Payment):
            return False
        return self.epoch_time == other.epoch_time and self.amount_sats == other.amount_sats and self.comment == other.comment

    def __lt__(self, other):
        if not isinstance(other, Payment):
            return NotImplemented
        return (self.epoch_time, self.amount_sats, self.comment) < (other.epoch_time, other.amount_sats, other.comment)

    def __le__(self, other):
        if not isinstance(other, Payment):
            return NotImplemented
        return (self.epoch_time, self.amount_sats, self.comment) <= (other.epoch_time, other.amount_sats, other.comment)

    def __gt__(self, other):
        if not isinstance(other, Payment):
            return NotImplemented
        return (self.epoch_time, self.amount_sats, self.comment) > (other.epoch_time, other.amount_sats, other.comment)

    def __ge__(self, other):
        if not isinstance(other, Payment):
            return NotImplemented
        return (self.epoch_time, self.amount_sats, self.comment) >= (other.epoch_time, other.amount_sats, other.comment)
