"""Keep one already-connected wallet alive without retaining its screen."""

import sys
import mpos
from piggy_i18n import message, tr

try:
    from mpos import Notification, NotificationManager
except ImportError:  # Older MicroPythonOS builds
    NotificationManager = None

APP = "com.lightningpiggy.displaywallet"
RECEIPT = APP + ".payment"
OPTIONS = [(message("Off"), "off"), (message("Notify"), "notify"), (message("Notify + 3 oinks"), "oink")]

# A wallet's task or NostrManager owns the connection. Transfer its callbacks
# instead of starting another poll loop or retaining a destroyed LVGL screen.
# AppManager removes app modules on upgrade/uninstall but leaves their tasks
# alive. Keep only a revocation callback on the OS module while monitoring.
# Re-import must stop the old code before a new wallet can use NostrManager.
_SLOT = "_lightningpiggy_stop_background"
_previous = getattr(mpos, _SLOT, None)
if _previous:
    _previous()
del _previous
_wallet = None
_play_oink = None
_watch = None


def _current():
    module = sys.modules.get(__name__)
    if getattr(module, "stop", None) is not stop:
        stop()
        return False
    return True


async def _watch_install(marker):
    # Uninstall has no subsequent launch. Revoke even on a quiet wallet.
    while marker is _watch and _current():
        await mpos.TaskManager.sleep(5)


def change(setting, play_oink):
    global _play_oink
    if setting not in ("notify", "oink"):
        stop()
        clear()
    elif _wallet is not None:
        _play_oink = play_oink if setting == "oink" else None


def received(delta):
    if delta <= 0 or _wallet is None or not _current():
        return
    try:
        # The OS persists the drawer. No amount, memo, address or wallet ID.
        NotificationManager.notify(Notification(
            notification_id=RECEIPT, title="Lightning Piggy",
            text=tr("Payment received"), app_fullname=APP, auto_cancel=True))
    except Exception as e:
        print("Payment notification unavailable:", type(e).__name__)
    if _play_oink:
        try:
            _play_oink()
        except Exception as e:
            print("Payment sound unavailable:", type(e).__name__)


def leave(wallet, setting, play_oink):
    global _wallet, _play_oink, _watch
    if not _current():
        wallet.stop()
        return False
    if _wallet is not None and _wallet is not wallet:
        stop()
    if (NotificationManager is None or setting not in ("notify", "oink")
            or not wallet.is_running()):
        if wallet is _wallet:
            _detach()
        wallet.stop()
        return False
    if _wallet is None:
        setattr(mpos, _SLOT, stop)
        _watch = object()
        mpos.TaskManager.create_task(_watch_install(_watch))
    _wallet = wallet
    _play_oink = play_oink if setting == "oink" else None
    wallet.balance_updated_cb = received
    wallet.payments_updated_cb = None
    wallet.static_receive_code_updated_cb = None
    wallet.error_cb = None
    wallet.poll_success_cb = None
    return True


def _detach():
    global _wallet, _play_oink, _watch
    wallet = _wallet
    _wallet = _play_oink = _watch = None
    if getattr(mpos, _SLOT, None) is stop:
        setattr(mpos, _SLOT, None)
    if wallet is not None:
        wallet.balance_updated_cb = None
    return wallet


def take(slot_key, fingerprints):
    """Only hand the session back to the same configured wallet."""
    wallet = _detach()
    if wallet is None:
        return None
    if (not wallet.is_running() or wallet.slot_key != slot_key or
            (wallet.creds_fingerprint, wallet.qr_fingerprint) != fingerprints):
        wallet.stop()
        return None
    return wallet


def stop():
    wallet = _detach()
    if wallet is not None:
        wallet.stop()
    return wallet


def clear():
    if NotificationManager is not None:
        try:
            NotificationManager.cancel(RECEIPT)
        except Exception as e:
            print("Could not clear payment notification:", type(e).__name__)
