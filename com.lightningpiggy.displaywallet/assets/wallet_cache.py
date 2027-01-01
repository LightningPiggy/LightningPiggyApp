"""Per-(wallet-type, wallet-slot) on-disk cache of balance, payments and
static-receive-code.

Cache layout (cache.json):
    {
      "version": 2,
      "slots": {
        "<slot_key>": {                     # e.g. "lnbits_1", "nwc_2", "onchain_1"
          "creds_fp": "<hash>",     # fingerprint guarding balance + payments
          "qr_fp":    "<hash>",     # fingerprint guarding static_receive_code
          "balance":              3113,              # optional
          "payments":              [ {epoch_time, amount_sats, comment}, ... ],
          "static_receive_code":   "lightning:..."
        },
        ...
      }
    }

The `slot_key` combines wallet *type* with the user-facing wallet *slot*
(1 or 2 in the multi-wallet feature) so each (type, slot) pair retains its
own balance + payments + QR across reboots and slot-switches. Switching
the active slot in Settings or via the BOOT button → the new slot's data
paints instantly from disk while a fresh fetch is in flight.

Fields are guarded independently — changing the LN-address override only
invalidates `static_receive_code` (qr_fp mismatch); changing URL/readkey/
NWC-string invalidates everything (creds_fp mismatch). Load-side: each
field comes back only if its fingerprint matches; otherwise it's None and
the caller shows a spinner / fetches fresh.

v1 caches (no `version` key, flat {balance, payments, static_receive_code})
are silently discarded on first load; the next successful fetch writes v2.
"""
import hashlib
import time

from mpos import SharedPreferences
from mpos.util import urldecode
from payment import Payment
from unique_sorted_list import UniqueSortedList

_CACHE_VERSION = 2

# Minimum seconds between cache writes that ONLY refresh `last_updated`
# (no balance / payments / receive-code change). Wallet.notify_poll_success
# fires one of these per successful poll — every 60-300 s — and persisting
# each one rewrites cache.json on flash for no benefit: the live stale
# indicator runs off an in-RAM timestamp, and the on-disk copy only matters
# across app restarts, where ±15 min of staleness is invisible (the
# indicator's thresholds are far coarser). Rate-limiting these writes cuts
# ESP32 flash wear by roughly an order of magnitude on a healthy wallet.
# Data writes are never skipped.
TIMESTAMP_ONLY_WRITE_INTERVAL = 900

# slot_key -> time.time() of the last persisted write (any kind). In-RAM
# only; resets on app restart, which just means the first timestamp-only
# write after boot goes through — exactly right.
_last_write_time = {}

_cache = SharedPreferences("com.lightningpiggy.displaywallet", filename="cache.json")


def _fingerprint(*parts):
    """Short hex digest over the concatenation of the given strings. Used as
    an opaque identifier for cache invalidation — we don't store the raw
    credentials in the cache file so a reader of cache.json can't recover
    the LNBits readkey or NWC secret from it."""
    h = hashlib.sha256()
    for p in parts:
        if p is None:
            p = ""
        h.update(p.encode("utf-8") if isinstance(p, str) else p)
    # 16 hex chars = 64 bits of collision resistance; more than enough for
    # a local single-user cache guard.
    return h.digest()[:8].hex()


def slot_suffix(slot):
    """Pref-key suffix for slot 1 ('' — keeps backward-compat with single-wallet
    builds) and slot 2 ('_2'). Used both here and in displaywallet to map a
    UI-facing slot number to the actual pref keys on disk."""
    return "_2" if str(slot) == "2" else ""


_LN_ADDRESS_NAME_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789-_.+"
_LN_ADDRESS_DOMAIN_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789-."


def is_lightning_address(text):
    """True when `text` is a well-formed lightning address (LUD-16):
    `name@domain`, with nothing else in it."""
    if not text or len(text) > 320 or text.count("@") != 1:
        return False
    name, domain = text.lower().split("@")
    if not name or not all(c in _LN_ADDRESS_NAME_CHARS for c in name):
        return False
    if "." not in domain or not all(c in _LN_ADDRESS_DOMAIN_CHARS for c in domain):
        return False
    return all(label and label[0] != "-" and label[-1] != "-" for label in domain.split("."))


def nwc_url_lud16(nwc_url):
    """The lightning address in an NWC URL's `lud16` parameter, or None.

    Never raises: the URL is whatever was typed or scanned, and this runs
    while the settings screen is built. The value is returned only when it
    is a well-formed lightning address, so nothing else from a malformed
    URL (its secret, for one) can reach the display or the receive QR.
    With several `lud16` parameters the last one counts, as in
    NWCWallet.parse_nwc_url.
    """
    if not nwc_url:
        return None
    if nwc_url.startswith("nostr+walletconnect://"):
        nwc_url = nwc_url[22:]
    elif nwc_url.startswith("nwc:"):
        nwc_url = nwc_url[4:]
    else:
        return None
    try:
        parts = urldecode(nwc_url).split("?")
    except Exception:
        # A "%" that is not followed by two hex digits.
        return None
    if len(parts) < 2:
        return None
    lud16 = None
    for param in parts[1].split("&"):
        if param.startswith("lud16="):
            lud16 = param[6:]
    if is_lightning_address(lud16):
        return lud16
    return None


def nwc_receive_override(prefs, suffix=""):
    """The NWC wallet's receive address: the lud16 in its NWC URL when the
    URL has one, otherwise the Optional LN Address setting."""
    return (nwc_url_lud16(prefs.get_string("nwc_url" + suffix))
            or prefs.get_string("nwc_static_receive_code" + suffix))


def compute_slot_key(wallet_type, slot=1):
    """Return the cache slot_key for a (wallet_type, slot) pair, e.g.
    'lnbits_1', 'nwc_2', 'onchain_1'. The slot is always appended so the
    cache file structure is uniform regardless of how many wallets the user
    has configured."""
    return "{}_{}".format(wallet_type, slot)


def compute_fingerprints(wallet_type, prefs, slot=1):
    """Return (creds_fp, qr_fp) for the wallet of `wallet_type` configured
    in `slot` (1 or 2), reading from `prefs` (a SharedPreferences instance).
    Slot is encoded into the fingerprint inputs so two slots with identical
    LNBits URLs / NWC URLs (the "same wallet in both slots" edge case)
    still get distinct cache entries.

    Returns (None, None) for unknown wallet types.
    """
    s = slot_suffix(slot)
    if wallet_type == "lnbits":
        url = prefs.get_string("lnbits_url" + s) or ""
        readkey = prefs.get_string("lnbits_readkey" + s) or ""
        override = prefs.get_string("lnbits_static_receive_code" + s) or ""
        creds_fp = _fingerprint("lnbits", str(slot), url, readkey)
        qr_fp = _fingerprint("lnbits", str(slot), url, readkey, override)
        return creds_fp, qr_fp
    if wallet_type == "nwc":
        nwc_url = prefs.get_string("nwc_url" + s) or ""
        override = nwc_receive_override(prefs, s) or ""
        creds_fp = _fingerprint("nwc", str(slot), nwc_url)
        qr_fp = _fingerprint("nwc", str(slot), nwc_url, override)
        return creds_fp, qr_fp
    if wallet_type == "onchain":
        xpub = prefs.get_string("onchain_xpub" + s) or ""
        blockbook_url = prefs.get_string("onchain_blockbook_url" + s) or ""
        override = prefs.get_string("onchain_static_receive_code" + s) or ""
        # Both xpub and the indexer URL participate: pointing the same
        # xpub at a different Blockbook is a valid config change and must
        # invalidate cached balance + payments.
        creds_fp = _fingerprint("onchain", str(slot), xpub, blockbook_url)
        qr_fp = _fingerprint("onchain", str(slot), xpub, blockbook_url, override)
        return creds_fp, qr_fp
    return None, None


def _load_slots():
    """Return the slots dict from disk, discarding v1 caches silently."""
    if _cache.get_int("version", 0) != _CACHE_VERSION:
        return {}
    return _cache.get_dict("slots") or {}


def save_slot(slot_key, creds_fp=None, qr_fp=None,
              balance=None, payments=None, static_receive_code=None):
    """Write one or more fields into the slot for `slot_key`.

    Only the fields you pass are updated. Fingerprints are stamped on the
    slot so a later `load_slot` can decide which fields are still valid
    after a config change. Pass the fingerprint corresponding to the
    field you're updating (creds_fp when writing balance/payments, qr_fp
    when writing static_receive_code).

    Every write bumps `last_updated` so the stale-data indicator can
    compute time-since-last-success across app restarts.

    Timestamp-only writes (no data fields passed) are rate-limited to one
    per TIMESTAMP_ONLY_WRITE_INTERVAL per slot — see the constant's comment
    for the flash-wear rationale. Data writes always go through.
    """
    data_write = (balance is not None or payments is not None
                  or static_receive_code is not None)
    now = time.time()
    if not data_write:
        if now - _last_write_time.get(slot_key, 0) < TIMESTAMP_ONLY_WRITE_INTERVAL:
            return
    _last_write_time[slot_key] = now
    slots = _load_slots()
    slot = slots.get(slot_key, {})
    if ((balance is not None or payments is not None)
            and creds_fp is not None and slot.get("creds_fp") != creds_fp):
        # What is stored belongs to the wallet that was set up here before.
        slot.pop("balance", None)
        slot.pop("payments", None)
    if balance is not None:
        slot["balance"] = int(balance)
        if creds_fp is not None:
            slot["creds_fp"] = creds_fp
    if payments is not None:
        slot["payments"] = [
            {"epoch_time": p.epoch_time, "amount_sats": p.amount_sats, "comment": p.comment}
            for p in payments
        ]
        if creds_fp is not None:
            slot["creds_fp"] = creds_fp
    if static_receive_code is not None:
        slot["static_receive_code"] = static_receive_code
        if qr_fp is not None:
            slot["qr_fp"] = qr_fp
    slot["last_updated"] = int(time.time())
    slots[slot_key] = slot
    editor = _cache.edit()
    editor.put_int("version", _CACHE_VERSION)
    editor.put_dict("slots", slots)
    editor.commit()
    print("Cache: saved slot '{}'".format(slot_key))


def load_slot(slot_key, expected_creds_fp, expected_qr_fp):
    """Return a dict of cached fields for `slot_key`, with any field whose
    fingerprint doesn't match the expected value returned as None.

    Shape:
        {"balance": int|None,
         "payments": UniqueSortedList|None,
         "static_receive_code": str|None,
         "last_updated": int|None}  # unix timestamp of the most recent
                                     # successful write to this slot
    """
    slots = _load_slots()
    slot = slots.get(slot_key)
    result = {"balance": None, "payments": None, "static_receive_code": None,
              "last_updated": None}
    if not slot:
        return result
    creds_ok = (slot.get("creds_fp") == expected_creds_fp
                and expected_creds_fp is not None)
    qr_ok = (slot.get("qr_fp") == expected_qr_fp
             and expected_qr_fp is not None)
    if creds_ok:
        if "balance" in slot:
            try:
                result["balance"] = int(slot["balance"])
            except (TypeError, ValueError):
                pass
        raw_payments = slot.get("payments")
        if raw_payments:
            payment_list = UniqueSortedList()
            for p in raw_payments:
                try:
                    # Only Blockbook captions and LNBits' empty-wallet marker
                    # are generated by the wallet. Leave real memos untouched.
                    generated = slot_key.startswith("onchain_") or (
                        slot_key.startswith("lnbits_") and p["epoch_time"] == 1751987292
                        and p["amount_sats"] == 0 and p["comment"] == "Time to Start Stacking!")
                    payment_list.add(Payment(p["epoch_time"], p["amount_sats"], p["comment"], generated))
                except Exception:
                    pass
            if len(payment_list) > 0:
                result["payments"] = payment_list
    if qr_ok:
        src = slot.get("static_receive_code")
        if src:
            result["static_receive_code"] = src
    # last_updated is only meaningful if the slot is still valid (at least
    # the credentials fingerprint matches); an invalidated slot's timestamp
    # would be misleading.
    if creds_ok or qr_ok:
        try:
            lu = slot.get("last_updated")
            if lu is not None:
                result["last_updated"] = int(lu)
        except (TypeError, ValueError):
            pass
    return result
