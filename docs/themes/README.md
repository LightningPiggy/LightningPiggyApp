# Wallet designs

![Choose by card preview](previews.png)

Select a wallet on the dashboard. Open **Settings → Wallet → Design**. Swipe left or right across the previews, or use the Previous and Next arrows. Tap a card and press **Save** to apply it to this wallet. Here Holiday Fund changes from Clock to Tennis. Pocket Money keeps Meadow Ride.

![Wallet settings, Design, previews and Tennis selected](choose.png)

![Piglet in portrait](portrait.png)

The default design is Meadow Ride. The four ride cards keep their original gradients in both appearances. Back cancels the preview without saving. **Settings → Customise → Appearance** switches the whole app between Light and Dark.

![Meadow Ride in both appearances](classic.png)

The 800 × 480 desktop captures use sample data and a demo QR.

- In Wallet, give the wallet a name and optionally set a goal in whole sats. Clear the target to hide progress. Progress counts only the selected wallet.
- Open the [wallet menu](wallet-picker.png) beside the name or swipe across the card. Start away from the screen edge to leave the system gesture available. Screen Lock disables switching by touch.
- Tap the amount to change units. Tap the receive code to [enlarge it](expanded-qr.png), then tap anywhere to return. Scroll Recent activity to see older payments.

The cycling pig illustration is part of the Lightning Piggy project. See the [artwork licence](../../com.lightningpiggy.displaywallet/res/themes/LICENSE.txt).

## Christmas Eve

Choose **Christmas Eve** to take the classic pig for a sleigh ride. The scene keeps its twilight colours in Light and Dark. Each wallet keeps its own choice.

![Christmas Eve on the wide display](christmas.png)

![Christmas Eve on Piglet in landscape](christmas-compact.png) ![Christmas Eve on Piglet in portrait](christmas-portrait.png)

Run `sh scripts/build_christmas.sh` with `rsvg-convert` installed to render both PNGs from `scripts/christmas.svg`. The app uses the PNGs directly.

## More card designs

Choose **Design** within a wallet. Changing wallets restores its saved design. Appearance applies to the whole app. Each design keeps the same actions, QR position and scrolling list.

| Meadow Ride | Clock | Piggy |
| --- | --- | --- |
| [![Classic](classic.png)](classic.png) | [![Clock](clock.png)](clock.png) | [![Piggy](mobile.png)](mobile.png) |

![Compact wallet gallery with sample balances](catalogue.png)

The 23 cards include 16 designs from [Lightning Piggy Mobile](https://github.com/LightningPiggy/lightning-piggy-mobile/tree/d28edbf4/src/themes), Meadow Ride, Seaside Sunset, Starlight City, Christmas Eve, Clock, Piggy and Piggy Icon. Provider cards are excluded. Artwork and gradients are compiled for a small screen, so positioning and colour depth can differ from the phone.

![Wide wallet gallery with sample balances](wide.png)

### Updating the catalogue

Run `node scripts/build_card_designs.cjs /path/to/lightning-piggy-mobile` with the mobile dependencies and ImageMagick 7 installed. Use a trusted checkout because the script evaluates its TypeScript card registry. The original Piggy, Meadow Ride, Seaside Sunset, Starlight City, Christmas Eve and Clock have dedicated art. The other designs share one palette and two sizes of indexed artwork, with only the active image loaded. Keep IDs stable for saved settings. Run `python3 scripts/check_png_format.py` and the wallet graphical tests.

Artwork comes from the mobile project at d28edbf4 and the [Piggy Clock](https://github.com/LightningPiggy/lightning-piggy-clock) Lucide Piggy Bank and Zap icon. See [licences](../../com.lightningpiggy.displaywallet/res/themes/LICENSE.txt).
