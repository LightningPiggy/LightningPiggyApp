# nwc_wallet.py — NWCWallet thin wrapper around NostrManager.
# The relay connection, event loop, and NWC polling are handled by
# NostrManager (a boot-service singleton in nostr_service.py).
# This class keeps the Wallet base-class interface (callbacks, cache,
# balance/payment tracking) so DisplayWallet can treat it identically
# to LNBitsWallet.

import json
import time

from piggy_i18n import tr
from mpos.util import urldecode

from nostr_service import NostrManager

from wallet import Wallet, ensure_lightning_prefix
from payment import Payment, msat_to_sats
from unique_sorted_list import UniqueSortedList


class NWCWallet(Wallet):

    relays = []
    secret = None
    wallet_pubkey = None

    # Some NWC wallet services never answer list_transactions for a long
    # list: LNbits' NWC provider, asked for 30 or more of a wallet's
    # transactions, sent neither a reply nor an error while it kept
    # answering get_balance, so the list stopped updating. NostrManager asks
    # for the balance and the list together at every poll, so balance
    # replies with no list reply in between mean those polls' lists went
    # unanswered. At the third such balance reply (the lists of the two
    # polls before it never came), ask for NWC_LIST_FALLBACK transactions
    # instead, until the user saves Transactions Shown again.
    NWC_LIST_FALLBACK = 21
    BALANCE_REPLIES_BEFORE_LIST_FALLBACK = 3
    _balance_replies_without_list = 0
    _list_fallback_active = False

    # The actual list_transactions fetch happens inside NostrManager (it owns
    # the relay connection and the periodic poll loop), so the user's
    # "Transactions Shown" slider value has to be forwarded there. Expose
    # PAYMENTS_TO_SHOW as a property whose setter pushes the value into the
    # manager — DisplayWallet stamps `wallet.PAYMENTS_TO_SHOW = n` both at
    # wallet construction and on live slider changes, and this keeps NWC at
    # parity with LNBits (limit=) and on-chain (pageSize=), which read the
    # attribute at fetch time.
    @property
    def PAYMENTS_TO_SHOW(self):
        return self._payments_to_show_value

    @PAYMENTS_TO_SHOW.setter
    def PAYMENTS_TO_SHOW(self, n):
        self._payments_to_show_value = n
        # A newly saved value gets a fresh try at its full length.
        self._list_fallback_active = False
        self._balance_replies_without_list = 0
        # The NostrManager singleton may come from the MPOS nostr app's
        # own copy of nostr_service.py (its boot_completed service imports
        # first, winning the sys.modules slot) — and that copy may predate
        # set_nwc_list_limit. Degrade gracefully: the limit stays at the
        # manager's default instead of crashing wallet construction.
        try:
            NostrManager.get_instance().set_nwc_list_limit(n)
        except AttributeError:
            print("NWCWallet: NostrManager lacks set_nwc_list_limit "
                  "(older copy loaded) — list limit stays at its default")

    def __init__(self, nwc_url):
        super().__init__()
        self._recent_receipts = []
        self._early_receipt = None
        self._polled_gain = None
        self._payments_to_show_value = 21
        self.nwc_url = nwc_url
        if not nwc_url:
            raise ValueError("NWC URL is not set.")
        self.slot_key = "nwc"
        self.relays, self.wallet_pubkey, self.secret, self.lud16 = self.parse_nwc_url(self.nwc_url)
        if not self.relays:
            raise ValueError("Missing relay in NWC URL.")
        if not self.wallet_pubkey:
            raise ValueError("Missing public key in NWC URL.")
        if not self.secret:
            raise ValueError('Missing "secret" in NWC URL.')

    def start(self, balance_updated_cb, payments_updated_cb,
              static_receive_code_updated_cb=None, error_cb=None):
        self.keep_running = True
        self.balance_updated_cb = balance_updated_cb
        self.payments_updated_cb = payments_updated_cb
        self.static_receive_code_updated_cb = static_receive_code_updated_cb
        self.error_cb = error_cb

        mgr = NostrManager.get_instance()
        if not mgr.is_running():
            mgr.start()

        mgr.set_nwc_callbacks(
            balance_cb=self._mgr_balance_cb,
            payments_cb=self._mgr_payments_cb,
            notification_cb=self._mgr_notification_cb,
        )
        # Route NostrManager errors (relay failures, and NIP-47 error replies
        # like UNAUTHORIZED for a retired connection) to the wallet error
        # callback. Without this the manager had nowhere to send them and the
        # UI sat on "Connecting to nwc backend..." forever.
        mgr.set_error_callback(self._mgr_error_cb)

        try:
            mgr.configure_nwc(self.nwc_url)
        except Exception as e:
            self.handle_error(tr("Couldn't configure NWC: {}").format(e))
            import sys
            sys.print_exception(e)

    def _request_balance(self):
        try:
            NostrManager.get_instance().nwc_fetch_balance()
        except Exception as e:
            # The periodic poll retries if the relay just disconnected.
            print("NWC balance refresh unavailable:", type(e).__name__)

    def request_refresh(self):
        mgr = NostrManager.get_instance()
        if not mgr.is_running():
            mgr.start()
        # The same URL wakes the relay retry without duplicating connections.
        mgr.configure_nwc(self.nwc_url)
        self._request_balance()
        try:
            mgr.nwc_fetch_payments()
        except Exception as e:
            # Not connected yet: the first poll asks for both.
            print("NWC payments refresh unavailable:", type(e).__name__)

    def _mgr_error_cb(self, message):
        self.handle_error(tr("Could not connect to any Nostr relay.")
                          if message == "Could not connect to any Nostr relay." else message)

    def _mgr_balance_cb(self, new_balance):
        self._count_balance_reply()
        # A reply already in flight can give us a pre-payment baseline.
        # Only reconcile the very next reply and only for the exact sum
        # we just announced. Still paint and cache the authoritative total.
        announced = False
        if self._early_receipt and self.last_known_balance is not None:
            amount, at = self._early_receipt
            self._early_receipt = None
            announced = (new_balance is not None and
                         new_balance - self.last_known_balance == amount and
                         0 <= time.ticks_diff(time.ticks_ms(), at) < 10000)
        before = self.last_known_balance
        self.handle_new_balance(new_balance, already_notified=announced)
        if (not announced and before is not None and new_balance is not None
                and new_balance > before):
            self._polled_gain = (new_balance - before, time.ticks_ms())
        self.notify_poll_success()

    def _counted_by_poll(self, amount):
        """True if a balance reply already brought this payment, so that its
        own notification doesn't add and announce it a second time."""
        if self._polled_gain is None:
            return False
        gain, at = self._polled_gain
        if gain != amount or not 0 <= time.ticks_diff(time.ticks_ms(), at) < 10000:
            return False
        self._polled_gain = None
        return True

    def _count_balance_reply(self):
        """Count a balance reply that came without a list reply since the
        last one, and fall back to a shorter list once the longer one has
        gone unanswered for two polls (see NWC_LIST_FALLBACK)."""
        if self._list_fallback_active:
            return
        if self._payments_to_show_value <= self.NWC_LIST_FALLBACK:
            return
        self._balance_replies_without_list += 1
        if self._balance_replies_without_list < self.BALANCE_REPLIES_BEFORE_LIST_FALLBACK:
            return
        print("NWCWallet: no reply to a list of {} transactions in two polls, "
              "asking for {} instead".format(self._payments_to_show_value,
                                             self.NWC_LIST_FALLBACK))
        self._list_fallback_active = True
        self._balance_replies_without_list = 0
        try:
            NostrManager.get_instance().set_nwc_list_limit(self.NWC_LIST_FALLBACK)
        except AttributeError:
            return
        # handle_new_balance runs right after this and fetches the shorter
        # list now instead of at the next poll.
        self.payments_refetch_wanted = True

    def _mgr_payments_cb(self, transactions):
        self._balance_replies_without_list = 0
        new_payment_list = UniqueSortedList()
        for transaction in transactions:
            amount = msat_to_sats(transaction["amount"])
            # NIP-47 list_transactions amounts are unsigned msats with a
            # separate "type" field; render outgoing payments as negative
            # so a send doesn't show up looking like a receive.
            if transaction.get("type") == "outgoing":
                amount = -amount
            comment = self.getCommentFromTransaction(transaction)
            epoch_time = transaction["created_at"]
            payment_obj = Payment(epoch_time, amount, comment)
            new_payment_list.add(payment_obj)
        if len(new_payment_list) > 0:
            self.handle_new_payments(new_payment_list)
        self.notify_poll_success()

    def _mgr_notification_cb(self, notification):
        if not self.keep_running:
            return
        if "static_receive_code" in notification:
            self.handle_new_static_receive_code(notification["static_receive_code"])
            return
        amount = msat_to_sats(notification["amount"])
        ntype = notification["type"]
        if ntype == "outgoing":
            # The balance poll can arrive before this event. Subtracting
            # again makes the next correction look like an incoming payment.
            amount = -amount
            self._early_receipt = None
            self._request_balance()
            epoch_time = notification["created_at"]
            comment = self.getCommentFromTransaction(notification)
            payment_obj = Payment(epoch_time, amount, comment)
            self.handle_new_payment(payment_obj)
            self.notify_poll_success()
        elif ntype == "incoming":
            # A relay may deliver the same payment again on reconnect.
            payment_hash = notification.get("payment_hash")
            if payment_hash:
                if payment_hash in self._recent_receipts:
                    return
                self._recent_receipts.append(payment_hash)
                if len(self._recent_receipts) > 32:
                    self._recent_receipts.pop(0)
            if self.last_known_balance is None:
                # The amount of a live payment is not the wallet balance.
                # Celebrate immediately, but leave the cached total alone
                # until get_balance arrives (its initial delta will be 0).
                if self.balance_updated_cb and amount > 0:
                    previous = self._early_receipt[0] if self._early_receipt else 0
                    self._early_receipt = (previous + amount, time.ticks_ms())
                    self.balance_updated_cb(amount)
                self._request_balance()
            elif self._counted_by_poll(amount):
                # Ask again, in case this is a second payment of that amount.
                self._request_balance()
            else:
                self._early_receipt = None
                self.handle_new_balance(self.last_known_balance + amount, False)
            epoch_time = notification["created_at"]
            comment = self.getCommentFromTransaction(notification)
            payment_obj = Payment(epoch_time, amount, comment)
            self.handle_new_payment(payment_obj)
        else:
            print("NWCWallet: invalid notification type {}, ignoring.".format(ntype))

    def stop(self):
        super().stop()
        mgr = NostrManager.get_instance()
        mgr.set_nwc_callbacks()
        # The shared service can outlive an app update. Release its last
        # reference to this wallet without clearing another app's handler.
        if getattr(mgr, "_error_cb", None) == self._mgr_error_cb:
            mgr.set_error_callback(None)

    async def fetch_balance(self):
        NostrManager.get_instance().nwc_fetch_balance()

    async def fetch_payments(self):
        NostrManager.get_instance().nwc_fetch_payments()

    def getCommentFromTransaction(self, transaction):
        comment = ""
        try:
            comment = transaction["description"]
            if comment is None:
                return comment
            if isinstance(comment, str) and comment.lstrip().startswith("["):
                json_comment = json.loads(comment)
                for field in json_comment:
                    if field[0] == "text/plain":
                        comment = field[1]
                        break
                else:
                    print("text/plain field is missing from JSON description")
        except Exception as e:
            print("Info: comment {} is not JSON, using as-is ({})".format(comment, e))
        comment = super().try_parse_as_zap(comment)
        return comment

    # async_wallet_manager_task, fetch_balance, fetch_payments removed
    # in 0.5.0 refactor — relay/event-loop/polling is handled by
    # NostrManager (nostr_service.py).
    def parse_nwc_url(self, nwc_url):
        print("DEBUG: Starting to parse NWC URL")
        try:
            if nwc_url.startswith("nostr+walletconnect://"):
                nwc_url = nwc_url[22:]
            elif nwc_url.startswith("nwc:"):
                nwc_url = nwc_url[4:]
            else:
                raise ValueError("Invalid NWC URL: missing 'nostr+walletconnect://' or 'nwc:' prefix")
            nwc_url = urldecode(nwc_url)
            parts = nwc_url.split("?")
            pubkey = parts[0]
            print("DEBUG: Extracted pubkey (content redacted)")
            if len(pubkey) != 64 or not all(c in "0123456789abcdef" for c in pubkey):
                raise ValueError("Invalid NWC URL: pubkey must be 64 hex characters")
            relays = []
            lud16 = None
            secret = None
            if len(parts) > 1:
                print("DEBUG: Query parameters found")
                params = parts[1].split("&")
                for param in params:
                    if param.startswith("relay="):
                        relay = param[6:]
                        print("DEBUG: Extracted relay: {}".format(relay))
                        relays.append(relay)
                    elif param.startswith("secret="):
                        secret = param[7:]
                        print("DEBUG: Extracted secret (content redacted)")
                    elif param.startswith("lud16="):
                        lud16 = param[6:]
                        print("DEBUG: Extracted lud16: {}".format(lud16))
            if not pubkey or not len(relays) > 0 or not secret:
                raise ValueError("Invalid NWC URL: missing required fields (pubkey, relay, or secret)")
            if len(secret) != 64 or not all(c in "0123456789abcdef" for c in secret):
                raise ValueError("Invalid NWC URL: secret must be 64 hex characters")
            print("DEBUG: Parsed NWC data - Relays: {}, lud16: {}".format(relays, lud16))
            return relays, pubkey, secret, lud16
        except Exception as e:
            raise RuntimeError("Exception parsing NWC URL: {}".format(e))
