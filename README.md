# Lightning Piggy

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/LightningPiggy/LightningPiggyApp)

MicroPythonOS display wallet: shows balance, transactions, a receive QR code,
and more. Supports LNBits, Nostr Wallet Connect, and on-chain (xpub via
Blockbook) wallet types. See https://www.LightningPiggy.com.

App package: `com.lightningpiggy.displaywallet/`.

## Docs

- [docs/troubleshooting.md](docs/troubleshooting.md) — setup problems and fixes (e.g. the LNbits Pay Link "Invalid URL for LNURL encoding" error on Umbrel).
- [docs/appearance.md](docs/appearance.md) — theming / appearance.
- [Wallet styles](docs/themes/README.md) shows Classic, Clock and Mobile in light and dark mode.
- [docs/assets.md](docs/assets.md) — image/asset format rules (indexed-palette PNGs).
- [docs/dino-easter-egg.md](docs/dino-easter-egg.md) — **handover** for the
  hidden "Lightning Piggy Jump" mini-game (triple-tap the wallet-type indicator
  to launch it). Read this before touching `assets/dino.py`, the wallet-type
  indicator click handling in `assets/displaywallet.py`, or the game sprites —
  `dino.py` is a synced copy of the standalone `com.micropythonos.dinojump` app.

## Payment effects

Open **Settings → Customise → Payment Animation**. Choose Lightning strikes (default), Bubbles, Graffiti or Off. Saving a choice shows a silent preview. The display celebrates a new incoming payment without opening a dialog. Sound remains a separate choice. Existing Off and legacy Confetti preferences are respected.
