"""Build the original seven-segment digit font. Run from the repo root with fontTools installed."""

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

fb = FontBuilder(1000, isTTF=True)
glyphs = {}
metrics = {}
codes = {}
for i, on in enumerate(
    [
        "abcdef",
        "bc",
        "abdeg",
        "abcdg",
        "bcfg",
        "acdfg",
        "acdefg",
        "abc",
        "abcdefg",
        "abcdfg",
        "g",
        "",
        "",
        "",
        "",
        "",
    ]
):
    c = "0123456789-., \u00a0\u202f"[i]
    pen = TTGlyphPen(None)

    def draw(points):
        pen.moveTo(points[0])
        for p in points[1:]:
            pen.lineTo(p)
        pen.closePath()

    for k in on:
        if k in "adg":
            y = {"a": 810, "d": 50, "g": 430}[k]
            draw([(60, y), (110, y + 50), (430, y + 50), (480, y), (430, y - 50), (110, y - 50)])
        else:
            x = 480 if k in "bc" else 60
            y = 440 if k in "bf" else 60
            draw([(x, y), (x - 50, y + 50), (x - 50, y + 310), (x, y + 360), (x + 50, y + 310), (x + 50, y + 50)])
    if c in ".,":
        draw([(25, 0), (25, 110), (145, 110), (145, 0), (60, -100 if c == "," else 0)])
    name = "uni%04X" % ord(c)
    codes[ord(c)] = name
    glyphs[name] = pen.glyph()
    metrics[name] = (
        610 if i < 11 else 215,
        min((p[0] for p in getattr(glyphs[name], "coordinates", ())), default=0) + 25,
    )
glyphs[".notdef"] = TTGlyphPen(None).glyph()
metrics[".notdef"] = (500, 0)
fb.setupGlyphOrder([".notdef"] + list(codes.values()))
fb.setupCharacterMap(codes)
fb.setupGlyf(glyphs)
fb.setupHorizontalMetrics(metrics)
fb.setupHorizontalHeader(ascent=900, descent=-100)
fb.setupNameTable(
    {
        "familyName": "Piggy Seven",
        "styleName": "Regular",
        "psName": "PiggySeven-Regular",
        "fullName": "Piggy Seven Regular",
    }
)
fb.setupOS2(sTypoAscender=900, sTypoDescender=-100, usWinAscent=900, usWinDescent=100)
fb.setupPost()
fb.save("com.lightningpiggy.displaywallet/res/fonts/piggy-seven.ttf")
