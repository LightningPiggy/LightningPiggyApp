#!/bin/sh
# Render the same scene with more sky above Piggy on a narrow card.
set -eu
cd "$(dirname "$0")"
out=../com.lightningpiggy.displaywallet/res/themes
rsvg-convert -w 531 -h 192 christmas.svg > "$out/christmas.png"
sed 's/viewBox="0 0 800 289"/viewBox="0 -87 800 376"/' christmas.svg |
    rsvg-convert -w 204 -h 96 > "$out/christmas-compact.png"
