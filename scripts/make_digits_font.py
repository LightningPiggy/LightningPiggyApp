#!/usr/bin/env python3
"""Build res/fonts/montserrat-digits.ttf, the font of the balance number on
large screens: Montserrat Medium cut down to digits, separators and the
bitcoin symbol, about 2.5 KB.

The source has to be Montserrat 9 or later (older versions have no bitcoin
symbol). MicroPythonOS builds its own fonts from
lvgl_micropython/lib_lvgl_src_font/Montserrat-Medium-v9.ttf, so using that
file keeps both looking the same. Needs fontTools (pip install fonttools).

Usage: python3 scripts/make_digits_font.py Montserrat-Medium-v9.ttf
"""
import os
import sys

from fontTools import subset
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

CHARACTERS = "0123456789.,'_ -\u20bf"
MARGIN = 10  # font units kept above and below the tallest characters
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                   "com.lightningpiggy.displaywallet", "res", "fonts", "montserrat-digits.ttf")


def main(source):
    font = TTFont(source, recalcTimestamp=False)
    missing = [c for c in CHARACTERS if ord(c) not in font.getBestCmap()]
    if missing:
        sys.exit("{} has no {}".format(source, " ".join(missing)))

    options = subset.Options()
    options.hinting = False
    options.layout_features = []
    options.glyph_names = False
    options.notdef_outline = False
    options.name_IDs = [0, 1, 2, 5, 13, 14]  # names, version, copyright, license
    options.drop_tables += ["GSUB", "GPOS", "GDEF", "kern", "DSIG", "STAT", "meta"]
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=[ord(c) for c in CHARACTERS])
    subsetter.subset(font)

    # The line only has to be as high as these characters, not as letters
    # with accents: that saves rows for the transactions list.
    glyphs = font.getGlyphSet()
    low = high = 0
    for name in font.getBestCmap().values():
        pen = BoundsPen(glyphs)
        glyphs[name].draw(pen)
        if pen.bounds:
            low, high = min(low, pen.bounds[1]), max(high, pen.bounds[3])
    hhea, os2 = font["hhea"], font["OS/2"]
    hhea.ascent = os2.sTypoAscender = os2.usWinAscent = high + MARGIN
    hhea.descent = os2.sTypoDescender = low - MARGIN
    os2.usWinDescent = MARGIN - low
    hhea.lineGap = os2.sTypoLineGap = 0
    font.save(OUT)
    print("{}: {} bytes".format(os.path.normpath(OUT), os.path.getsize(OUT)))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
