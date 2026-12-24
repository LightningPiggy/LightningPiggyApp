"""Keep one already-connected wallet alive without retaining its screen."""

try:
    from mpos import Notification, NotificationManager
except ImportError:  # Older MicroPythonOS builds
    NotificationManager = None

APP = "com.lightningpiggy.displaywallet"
RECEIPT = APP + ".payment"
OPTIONS = [("Off", "off"), ("Notify", "notify"), ("Notify + 3 oinks", "oink")]

# A wallet's task or NostrManager owns the connection. Transfer its callbacks
# instead of starting another poll loop or retaining a destroyed LVGL screen.
_wallet = None
_play_oink = None


def _received(delta):
    if delta <= 0 or _wallet is None:
        return
    try:
        # The OS persists the drawer. No amount, memo, address or wallet ID.
        NotificationManager.notify(Notification(
            notification_id=RECEIPT, title="Lightning Piggy",
            text="Payment received", app_fullname=APP, auto_cancel=True))
    except Exception as e:
        print("Payment notification unavailable:", type(e).__name__)
    if _play_oink:
        try:
            _play_oink()
        except Exception as e:
            print("Payment sound unavailable:", type(e).__name__)


def leave(wallet, setting, play_oink):
    global _wallet, _play_oink
    if _wallet is not None and _wallet is not wallet:
        stop()
    if (NotificationManager is None or setting not in ("notify", "oink")
            or not wallet.is_running()):
        wallet.stop()
        return False
    _wallet = wallet
    _play_oink = play_oink if setting == "oink" else None
    wallet.balance_updated_cb = _received
    wallet.payments_updated_cb = None
    wallet.static_receive_code_updated_cb = None
    wallet.error_cb = None
    wallet.poll_success_cb = None
    return True


def take(slot_key, fingerprints):
    """Only hand the session back to the same configured wallet."""
    global _wallet, _play_oink
    wallet = _wallet
    _wallet = _play_oink = None
    if wallet is None:
        return None
    if (not wallet.is_running() or wallet.slot_key != slot_key or
            (wallet.creds_fingerprint, wallet.qr_fingerprint) != fingerprints):
        wallet.stop()
        return None
    wallet.balance_updated_cb = None
    return wallet


def stop():
    global _wallet, _play_oink
    wallet = _wallet
    _wallet = _play_oink = None
    if wallet is not None:
        wallet.stop()


def clear():
    if NotificationManager is not None:
        try:
            NotificationManager.cancel(RECEIPT)
        except Exception as e:
            print("Could not clear payment notification:", type(e).__name__)
