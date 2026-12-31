# Lightning Piggy

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/LightningPiggy/LightningPiggyApp)

MicroPythonOS display wallet: shows balance, transactions, a receive QR code,
and more. Supports LNBits, Nostr Wallet Connect, and on-chain (xpub via
Blockbook) wallet types. See https://www.LightningPiggy.com.

App package: `com.lightningpiggy.displaywallet/`.

## Multiple wallets

Connect one Lightning wallet in **Settings → Wallet**. Once set up, **Settings → Add wallet** lets you add another Nostr Wallet Connect (NWC), LNBits or watch-only on-chain wallet. Give each a name. The last wallet you select opens on restart.

Use **Settings → Switch to …** or press BOOT briefly to change wallets. The wallet menu is beside the name. Swipe across the balance card to move between wallets. Start away from the screen edges to leave OS gestures available.

Only the selected Lightning wallet is monitored. Each wallet has its own cached history, receive QR, savings target and denomination. Combined Balance is available for the original pair of one Lightning wallet and one on-chain wallet. Use read-only credentials for a display device.

## Docs

- [docs/troubleshooting.md](docs/troubleshooting.md) — setup problems and fixes (e.g. the LNbits Pay Link "Invalid URL for LNURL encoding" error on Umbrel).
- [docs/appearance.md](docs/appearance.md) — theming / appearance.
- [Wallet designs](docs/themes/README.md) shows Meadow Ride and the other 21 cards. Open **Settings → Wallet → Design** to preview and save a card for that wallet.
- [docs/assets.md](docs/assets.md) — image/asset format rules (indexed-palette PNGs).
- [docs/dino-easter-egg.md](docs/dino-easter-egg.md) — **handover** for the
  hidden "Lightning Piggy Jump" mini-game (triple-tap the wallet-type indicator
  to launch it). Read this before touching `assets/dino.py`, the wallet-type
  indicator click handling in `assets/displaywallet.py`, or the game sprites —
  `dino.py` is a synced copy of the standalone `com.micropythonos.dinojump` app.

## Payment effects

Open **Settings → Customise → Payment Animation**. Choose Lightning strikes (default), Bubbles, Graffiti, Confetti or None. Saving a choice shows a silent preview. The display celebrates a new incoming payment without opening a dialog. Sound remains a separate choice. Saved choices, including None and Confetti, are preserved on upgrade. If you have never chosen an animation, the Bitcoin sound still shows the head zoom and other sounds use lightning. Choose Lightning strikes explicitly to see it with every sound.
