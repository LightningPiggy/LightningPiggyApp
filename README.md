# Lightning Piggy

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/LightningPiggy/LightningPiggyApp)

MicroPythonOS display wallet: shows balance, transactions, a receive QR code,
and more. Supports LNBits, Nostr Wallet Connect, and on-chain (xpub via
Blockbook) wallet types. See https://www.LightningPiggy.com.

App package: `com.lightningpiggy.displaywallet/`.

## Background payment alerts

On MicroPythonOS builds with notifications, open **Settings → Customise → Background Payments**. Choose **Notify** for a drawer card or **Notify + 3 oinks** for the card and the pig sound. The OS may also play its own notification sound. The three oinks require an idle I2S speaker and are skipped on buzzer-only boards or during other playback. **Off** is the default.

Open the wallet online once after each restart and let it connect before leaving the app. The selected wallet keeps its connection while you use other apps, including when you leave through Settings or the full-screen QR. Updates and uninstalls stop monitoring. Reopen the wallet after an update. This uses some extra power and network traffic. The other wallet in a combined balance stops when you leave.

Swipe down and tap **Payment received** to reopen Lightning Piggy. New alerts replace the previous card and keep the amount, address and memo private. Alerts depend on the connection and provider. A balance increase seen on the next poll can cover more than one payment.

| Before | After |
| --- | --- |
| ![Empty notification drawer](docs/notifications/before.png) | ![Payment received in the notification drawer](docs/notifications/after.png) |

These MicroPythonOS screenshots show a simulated payment while the wallet screen is closed.

## Language

The wallet is available in English, French and Spanish. Open **Setup** or tap
the gear, then choose **Language**. **System default** follows MicroPythonOS.
Select a language to override it for this app on both wallets. Save to refresh
the settings and return to the wallet. The OS keeps its own language for shared
controls such as the system input dialog.

English is built in. Older firmware without a system language preference
defaults to English. A missing catalogue or message also falls back to English.

### Adding a translation

1. Register the native name and language code in `assets/piggy_i18n.py`.
2. Add a UTF-8 JSON object at `res/values/<code>.json` in the app package.
   Use the English messages as keys. Keep `{}` and `%s` placeholders in order.
   Translate UI text only. Keep preference keys, wallet data and user text unchanged.
3. Run `python3 scripts/check_i18n.py` from the repository root to verify
   catalogue coverage and formatting. Run `bash tests/unittest.sh tests/test_piggy_i18n.py`
   and `bash tests/unittest.sh tests/test_settings_rows_graphical.py` with
   `MPOS_HOME` pointing to a desktop build whose `internal_filesystem/apps/`
   contains the wallet package or a symlink to it.

For new strings, use `tr("English text")` at display time or `message("English text")`
for a constant translated later. Settings row titles are translated automatically.
Only the active language catalogue is read into memory.

## Docs

- [docs/troubleshooting.md](docs/troubleshooting.md) — setup problems and fixes (e.g. the LNbits Pay Link "Invalid URL for LNURL encoding" error on Umbrel).
- [docs/appearance.md](docs/appearance.md) — theming / appearance.
- [docs/assets.md](docs/assets.md) — image/asset format rules (indexed-palette PNGs).
- [docs/dino-easter-egg.md](docs/dino-easter-egg.md) — **handover** for the
  hidden "Lightning Piggy Jump" mini-game (triple-tap the wallet-type indicator
  to launch it). Read this before touching `assets/dino.py`, the wallet-type
  indicator click handling in `assets/displaywallet.py`, or the game sprites —
  `dino.py` is a synced copy of the standalone `com.micropythonos.dinojump` app.
