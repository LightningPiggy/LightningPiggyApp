# Wallet styles

Open **Settings → Customise → Wallet style**. Original keeps the existing display and the Hero Image picker. Classic, Clock and Mobile share a layout. Tap **Theme** to change between light and dark. This choice stays in the app. In dark mode the balance card stays in colour against a black screen.

| Classic | Clock | Mobile |
| --- | --- | --- |
| [![Cycling pig](classic.png)](classic.png) | [![Seven-segment balance](clock.png)](clock.png) | [![Painted pig](mobile.png)](mobile.png) |

These are 800 × 480 desktop captures with sample activity and a demonstration QR. The top row shows the balance and the bottom row shows Customise. Light is on the left and dark is on the right.

- Set **Hero Name** for the heading. With a second configured wallet, open the [dropdown](wallet-picker.png) beside the name or swipe horizontally inside the balance card. Left advances and right goes back. Start away from the screen edge to leave the OS Back gesture free. Screen Lock disables both shortcuts.
- Enter a **Savings target** in whole sats and an optional **Savings goal name** for the current wallet. Clear the target to hide progress. Progress counts only this wallet, even with Combined Balance enabled. A compact display shows the goal name and percentage.
- Tap the amount to change units. Tap a receive code to enlarge it. The code stays black on white in both modes.
- Scroll **Recent activity** to see older payments. Three rows fit at once. **Transactions Shown** still controls the amount of history requested.

## Adding a style

Add a light and dark pair to `THEMES` in `assets/wallet_themes.py` and full-width indexed PNGs in `res/themes/`. Use the style name for the wide artwork, add `-compact` for small displays and append `-dark` when the artwork changes in dark mode. The picker and the dashboard use that registry. Keep the existing keys stable for saved preferences. The app renders the original layout for unknown keys.

Run `bash tests/unittest.sh tests/test_wallet_themes_graphical.py` with `MPOS_HOME` set to a desktop MicroPythonOS build. Check the real settings picker, transitions, scrolling and QR scanning on a board before release.

## Artwork

Classic uses the project's cycling pig illustration. Clock uses the Lucide Piggy Bank and Zap artwork from [Piggy Clock](https://github.com/LightningPiggy/lightning-piggy-clock). Mobile uses the painted pig from [Lightning Piggy Mobile](https://github.com/LightningPiggy/lightning-piggy-mobile). See the [artwork licences](../../com.lightningpiggy.displaywallet/res/themes/LICENSE.txt).
