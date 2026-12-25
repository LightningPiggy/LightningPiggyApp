# Lightning Piggy

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/LightningPiggy/LightningPiggyApp)

MicroPythonOS display wallet: shows balance, transactions, a receive QR code,
and more. Supports LNBits, Nostr Wallet Connect, and on-chain (xpub via
Blockbook) wallet types. See https://www.LightningPiggy.com.

App package: `com.lightningpiggy.displaywallet/`.

## Language

Open **Setup** or tap the gear, then choose **Language**. **System default**
follows MicroPythonOS. Select a language to override it for this app on both
wallets. Save to refresh the settings and return to the wallet. The OS keeps
its own language for shared controls such as the system input dialog.

Available languages are English, Français, Español, Magyar and 简体中文.
Use firmware with the corresponding MicroPythonOS font support for accents
and Chinese characters. Simplified Chinese requires the preloaded
`/data/fonts/zh-Hans.ttf` font (about 71 KB). If it is unavailable, the
wallet hides the Chinese option and displays English for a saved Chinese
preference until the font is restored.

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
