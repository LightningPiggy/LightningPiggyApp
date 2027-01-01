# piggy_hero_import.py: use a picture of the user's own as a wallet's hero.
#
# The user picks a PNG or JPEG from the SD card or the device's own storage.
# import_image() copies it, has LVGL decode it once, shrinks it to fit the
# hero box of this screen (keeping its proportions and any transparency) and
# saves the result as an LVGL .bin image (ARGB8888) in the app's data folder.
# The main display then shows that small file and never reads the original
# again. A photo from the board's camera (piggy_hero_camera) goes through
# import_photo(), which crops it to fill the box, needs no decode and saves
# it as RGB565: a photo has no transparency, and half the bytes is half the
# time writing to flash. Named with a piggy_ prefix because MicroPythonOS
# apps share one module namespace.

from piggy_i18n import message, tr
import gc
import json
import os
import struct
import time

IMPORT_DIR = "data/com.lightningpiggy.displaywallet"

# Where the file picker opens when the board has no SD card: the folder
# MicroPythonOS keeps pictures in (the Image Viewer app's folder).
IMAGES_DIR = "data/images"
SD_CARD_DIR = "/sdcard"

IMAGE_PATTERNS = (".png", ".jpg", ".jpeg")

# LVGL keeps each decoded image in a cache of this many bytes
# (MICROPY_CACHE_SIZE in lvgl_micropython's lv_conf.h) and fails to decode an
# image that doesn't fit in it: PNGs decode to 4 bytes a pixel, JPEGs to 3.
# A bigger picture would come out blank, so it is refused up front instead.
LVGL_IMAGE_CACHE_BYTES = 3686400
# LVGL allocates from the MicroPython heap, and an allocation that fails
# inside a decode raises MemoryError through LVGL's C code, which resets the
# board. So an image is only decoded when the heap clearly has room. Peaks
# measured on the desktop build by shrinking the free heap until the decode
# failed: a 600x750 PNG (352 KB file) needed 6.7 MB, about three times its
# decoded size (lodepng holds the raw scanlines and the output, and grows its
# buffers), and a 1000x750 JPEG 3.1 MB. Both include about 0.85 MB that the
# scaled snapshot takes whatever the image.
DECODE_OVERHEAD_BYTES = 1024 * 1024
MEMORY_MARGIN_BYTES = 512 * 1024
COPY_CHUNK_BYTES = 4096

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Channels of each PNG colour type: grey, RGB, palette, grey + alpha, RGBA.
PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
LV_IMAGE_HEADER_MAGIC = 0x19
LV_COLOR_FORMAT_ARGB8888 = 0x10
LV_COLOR_FORMAT_RGB565 = 0x12
BIN_BYTES_PER_PIXEL = {LV_COLOR_FORMAT_ARGB8888: 4, LV_COLOR_FORMAT_RGB565: 2}
BIN_HEADER_FORMAT = "<BBHHHHH"  # magic, cf, flags, w, h, stride, reserved
BIN_HEADER_BYTES = 12
# errno.ENOSPC ("no space left"), which not every MicroPython build's errno
# module has.
ENOSPC = 28

# What the user reads when a picture can't be used.
MSG_NOT_AN_IMAGE = message("This file isn't a PNG or JPEG image. "
                    "Lightning Piggy can use .png and .jpg files.")
MSG_UNREADABLE = message("This image couldn't be read. It may be damaged, or saved "
                  "in a way this device can't read. Try saving it again as a PNG.")
MSG_PROGRESSIVE = message("This JPEG is saved as \"progressive\", which this device "
                   "can't read. Save it as a standard JPEG or as a PNG and try again.")
MSG_TOO_BIG = message("This image is {} x {} pixels, too big for this device to read. "
               "Make it smaller (400 x 500 pixels is plenty) and try again.")
MSG_NO_MEMORY = message("There isn't enough free memory to read this {} x {} image "
                 "right now. Try a smaller one, or restart the device and try again.")
MSG_NO_SPACE = message("There isn't enough free storage on this device to save the image.")
MSG_SAVE_FAILED = message("The image couldn't be saved ({}).")
MSG_PHOTO_UNUSABLE = message("The photo couldn't be used. Try taking it again.")


class HeroImportError(Exception):
    """A picked image can't be used; str() is the message for the user."""


def is_image_name(path):
    return path.lower().endswith(IMAGE_PATTERNS)


def first_image_path(paths):
    """The first picked file with an image extension (the picker can also
    return folders), or None."""
    for path in paths or ():
        if path and not path.endswith("/") and is_image_name(path):
            return path
    return None


def picker_start_dir():
    """Open the picker on the SD card on boards that have a slot, else in the
    folder where MicroPythonOS keeps pictures. The picker mounts the card
    itself and falls back to a parent folder if a folder is missing."""
    try:
        from mpos import SDCardManager
        if SDCardManager.get_raw() is not None:
            return SD_CARD_DIR
    except Exception:
        pass
    return IMAGES_DIR


def parse_png_header(head):
    """(width, height) from the first 24 bytes of a PNG file."""
    if len(head) < 24 or head[:8] != PNG_SIGNATURE or head[12:16] != b"IHDR":
        raise HeroImportError(MSG_UNREADABLE)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def png_raw_bpp(head):
    """Bytes a pixel takes in lodepng's buffers before it converts the image
    to ARGB8888, from the PNG's bit depth and colour type (header bytes 24
    and 25): 4 at up to 8 bits a channel, up to 8 at 16 bits a channel."""
    if len(head) < 26:
        return 4
    return max(4, (PNG_CHANNELS.get(head[25], 4) * head[24] + 7) // 8)


def read_jpeg_frame(f):
    """(marker, width, height, components) of the first frame header (SOFn)
    in a JPEG file read from just after its start marker. Skips the other
    segments, EXIF data and its thumbnail included, by their lengths."""
    while True:
        b = f.read(1)
        if not b:
            break
        if b[0] != 0xFF:
            raise HeroImportError(MSG_UNREADABLE)
        marker = f.read(1)
        while marker == b"\xff":  # fill bytes
            marker = f.read(1)
        if not marker:
            break
        m = marker[0]
        if m == 0x01 or 0xD0 <= m <= 0xD9:  # markers without a length
            continue
        size = f.read(2)
        if len(size) < 2:
            break
        length = (size[0] << 8) | size[1]
        if length < 2:
            break
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            frame = f.read(6)  # precision, height, width, components
            if len(frame) < 6:
                break
            return m, (frame[3] << 8) | frame[4], (frame[1] << 8) | frame[2], frame[5]
        f.seek(f.tell() + length - 2)
    raise HeroImportError(MSG_UNREADABLE)


def read_image_info(path):
    """("png" or "jpeg", width, height, raw_bpp) of an image file, read from
    its header; raw_bpp is the decoder's bytes a pixel (see png_raw_bpp; 3
    for a JPEG). Raises HeroImportError for files this device can't decode: not
    a PNG or JPEG, or a progressive or otherwise unusual JPEG."""
    try:
        f = open(path, "rb")
    except OSError:
        raise HeroImportError(MSG_UNREADABLE)
    try:
        head = f.read(26)
        if head[:8] == PNG_SIGNATURE:
            w, h = parse_png_header(head)
            return "png", w, h, png_raw_bpp(head)
        if head[:3] == b"\xff\xd8\xff":
            f.seek(2)
            marker, w, h, components = read_jpeg_frame(f)
            if marker == 0xC2:
                raise HeroImportError(MSG_PROGRESSIVE)
            # LVGL's JPEG decoder (TJpgDec) reads baseline JPEGs in grey or
            # colour only.
            if marker != 0xC0 or components not in (1, 3):
                raise HeroImportError(MSG_UNREADABLE)
            return "jpeg", w, h, 3
    finally:
        f.close()
    raise HeroImportError(MSG_NOT_AN_IMAGE)


def decode_bytes(fmt, w, h, file_size, raw_bpp=4):
    """Peak heap the import needs (see DECODE_OVERHEAD_BYTES): for a PNG the
    whole file, lodepng's raw scanlines and image at raw_bpp bytes a pixel
    and its ARGB8888 output (three times the decoded pixels for an 8-bit
    PNG), for a JPEG the decoded pixels (TJpgDec itself needs little)."""
    if fmt == "png":
        return (2 * raw_bpp + 4) * w * h + 3 * h + file_size + DECODE_OVERHEAD_BYTES
    return w * h * 3 + DECODE_OVERHEAD_BYTES


def check_limits(fmt, w, h, file_size, mem_free, raw_bpp=4):
    """Raise HeroImportError if this device can't decode the image."""
    if w <= 0 or h <= 0:
        raise HeroImportError(MSG_UNREADABLE)
    bytes_per_pixel = 4 if fmt == "png" else 3
    if w * h * bytes_per_pixel > LVGL_IMAGE_CACHE_BYTES:
        raise HeroImportError(tr(MSG_TOO_BIG).format(w, h))
    if decode_bytes(fmt, w, h, file_size, raw_bpp) + MEMORY_MARGIN_BYTES > mem_free:
        raise HeroImportError(tr(MSG_NO_MEMORY).format(w, h))


def decode_blocks(fmt, w, h, file_size, raw_bpp=4):
    """The big single allocations of the decode, held at the same time:
    each needs one contiguous free block. For a PNG the file, lodepng's raw
    scanlines and its image at raw_bpp bytes a pixel; for a JPEG the decoded
    frame."""
    if fmt == "png":
        return (file_size, w * h * raw_bpp + h, w * h * raw_bpp)
    return (w * h * 3,)


def heap_has_blocks(sizes):
    """True if the heap can hold blocks of these sizes at once. Allocates
    them and frees them again: a fragmented heap can have enough free bytes
    in total and still no block big enough, and running out here is an
    ordinary MemoryError in Python instead of one inside LVGL."""
    held = []
    try:
        for size in sizes:
            held.append(bytearray(size))
        return True
    except MemoryError:
        return False
    finally:
        held = None
        gc.collect()


def bin_header(w, h, stride, cf=LV_COLOR_FORMAT_ARGB8888):
    """LVGL 9 image header (lv_image_header_t) of an image in colour format
    `cf`: ARGB8888 (pictures) or RGB565 (photos)."""
    return struct.pack(BIN_HEADER_FORMAT, LV_IMAGE_HEADER_MAGIC, cf, 0, w, h, stride, 0)


def parse_bin_header(head):
    """(width, height, stride, colour format) of an ARGB8888 or RGB565 .bin
    image this module wrote, or None."""
    if len(head) < BIN_HEADER_BYTES:
        return None
    magic, cf, _, w, h, stride, _ = struct.unpack(BIN_HEADER_FORMAT, head[:BIN_HEADER_BYTES])
    if magic != LV_IMAGE_HEADER_MAGIC or cf not in BIN_BYTES_PER_PIXEL:
        return None
    if w <= 0 or h <= 0 or stride < w * BIN_BYTES_PER_PIXEL[cf]:
        return None
    return w, h, stride, cf


def has_visible_pixels(buf):
    """True if any pixel of an ARGB8888 buffer isn't fully transparent. A
    decode that fails in LVGL leaves the snapshot blank."""
    for i in range(3, len(buf), 4):
        if buf[i]:
            return True
    return False


def remove_quietly(path):
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def _ensure_dir(path):
    """Create a folder and any missing parents (relative or absolute path)."""
    built = "/" if path.startswith("/") else ""
    for part in path.split("/"):
        if not part:
            continue
        built = built + part if built in ("", "/") else built + "/" + part
        try:
            os.stat(built)
        except OSError:
            os.mkdir(built)


def _save_error(e):
    """The HeroImportError for an OSError while saving. There is no check of
    the free space beforehand: statvfs() takes about 1.5 s on a board's
    littlefs, longer than the write."""
    if e.args and e.args[0] == ENOSPC:
        return HeroImportError(MSG_NO_SPACE)
    return HeroImportError(tr(MSG_SAVE_FAILED).format(e))


def _file_size(path):
    try:
        return os.stat(path)[6]
    except OSError:
        raise HeroImportError(MSG_UNREADABLE)


def _copy(src, dst):
    with open(src, "rb") as fin:
        with open(dst, "wb") as fout:
            while True:
                chunk = fin.read(COPY_CHUNK_BYTES)
                if not chunk:
                    break
                fout.write(chunk)


def _remove_leftover_copies(folder):
    """Delete copies left behind by an import that was cut short (a reset
    during the decode, say)."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.startswith("import_"):
            remove_quietly(folder + "/" + name)


def _is_hero_file(name):
    """A hero saved by this module: hero_<n>.bin, or hero_2_<n>.bin for the
    second wallet (see _new_name)."""
    if not (name.startswith("hero_") and name.endswith(".bin")):
        return False
    stamp = name[len("hero_"):-len(".bin")]
    if stamp.startswith("2_"):
        stamp = stamp[2:]
    return stamp.isdigit()


def remove_unused_heroes(folder, keep):
    """Delete saved heroes that no wallet uses any more. `keep` holds the
    paths the wallets' settings point to; they are matched by file name, so
    the same file written another way ("/data/..." for "data/...") is kept.
    A hero is left behind when the board resets between saving it and
    saving the settings that point to it."""
    keep_names = [p.rsplit("/", 1)[-1] for p in keep if p]
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if _is_hero_file(name) and name not in keep_names:
            remove_quietly(folder + "/" + name)


def saved_to_storage(prefs, values):
    """True if the settings file on storage holds these key: value pairs.
    SharedPreferences.commit() only logs a write that fails (full storage),
    and that write may have emptied the file."""
    path = getattr(prefs, "filepath", None)
    if not path:
        return True
    try:
        with open(path) as f:
            saved = json.load(f)
        return all(saved.get(key) == value for key, value in values.items())
    except Exception:
        return False


def _new_name(folder, prefix, ext):
    # LVGL caches image headers and decoded images by file name for the
    # whole boot, so a file name is never reused within a boot.
    stamp = time.ticks_ms()
    while True:
        path = "%s/%s%d.%s" % (folder, prefix, stamp, ext)
        try:
            os.stat(path)
        except OSError:
            return path
        stamp += 1


def cover_scale(w, h, rotation, box_w, box_h):
    """LVGL zoom (256 = 1.0x) at which a w x h photo, turned by `rotation`
    (tenths of a degree, a multiple of 900), covers a box_w x box_h box with
    two of the photo's pixels to spare on each side. LVGL turns and scales
    about a whole-pixel pivot and softens the outermost pixel: covering
    just enough left an empty row or column at the edge, several pixels
    wide on a small photo grown to fill the box."""
    if (rotation // 900) % 2:
        w, h = h, w
    w = max(w - 4, 1)
    h = max(h - 4, 1)
    return max((256 * box_w + w - 1) // w, (256 * box_h + h - 1) // h)


def _image_cache_drop():
    """LVGL's lv_image_cache_drop(src), lv.image.cache_drop in the binding,
    or None on a MicroPythonOS release without it."""
    import lvgl as lv

    return getattr(lv.image, "cache_drop", None)


def _forget_decoded(src):
    """Free the decoded picture LVGL keeps in its image cache (with its
    cached header) where the firmware can. Otherwise the cache holds that
    memory until another image needs the room, and the next big picture
    may not fit."""
    drop = _image_cache_drop()
    if drop is None:
        return
    try:
        drop(src)
    except Exception:
        pass


def _render(src, box_w, box_h, photo=None):
    """Draw `src` centred in a box_w x box_h box into an ARGB8888 buffer. A
    picture is shrunk (or grown) to fit the box. A camera photo, `photo` =
    (width, height, rotation), is turned the right way up and scaled to fill
    the box, cropping what sticks out, into an RGB565 buffer. Same
    hidden-container snapshot as FontManager's _render_scaled_image_src."""
    import lvgl as lv

    container = lv.obj(lv.layer_top())
    image = lv.image(container)
    try:
        container.add_flag(lv.obj.FLAG.HIDDEN)
        container.set_size(box_w, box_h)
        container.set_style_pad_all(0, lv.PART.MAIN)
        container.set_style_border_width(0, lv.PART.MAIN)
        container.set_style_bg_opa(lv.OPA.TRANSP, lv.PART.MAIN)
        container.set_scrollbar_mode(lv.SCROLLBAR_MODE.OFF)
        container.remove_flag(lv.obj.FLAG.SCROLLABLE)
        image.set_src(src)
        if photo is None:
            image.set_size(box_w, box_h)
            image.set_inner_align(lv.image.ALIGN.CONTAIN)
        else:
            w, h, rotation = photo
            image.set_pivot(w // 2, h // 2)
            image.set_rotation(rotation)
            image.set_scale(cover_scale(w, h, rotation, box_w, box_h))
            image.set_antialias(True)
            image.center()
        cf = lv.COLOR_FORMAT.ARGB8888 if photo is None else lv.COLOR_FORMAT.RGB565
        buf = bytearray(box_w * box_h * (4 if photo is None else 2))
        dsc = lv.image_dsc_t()
        lv.snapshot_take_to_buf(container, cf, dsc, buf, len(buf))
        w, h, stride = int(dsc.header.w), int(dsc.header.h), int(dsc.header.stride)
        if w != box_w or h != box_h or stride * h > len(buf):
            raise HeroImportError(MSG_UNREADABLE)
        return buf, stride
    finally:
        image.delete()
        container.delete()


def import_image(src_path, slot_suffix, box_w, box_h):
    """Turn the picture at `src_path` into a box_w x box_h hero for the
    wallet slot with this pref suffix ("" or "_2"). Returns the path of the
    new .bin file. Raises HeroImportError with a message for the user."""
    fmt, w, h, raw_bpp = read_image_info(src_path)
    file_size = _file_size(src_path)
    gc.collect()
    check_limits(fmt, w, h, file_size, gc.mem_free(), raw_bpp)
    if not heap_has_blocks(decode_blocks(fmt, w, h, file_size, raw_bpp)):
        raise HeroImportError(tr(MSG_NO_MEMORY).format(w, h))

    folder = IMPORT_DIR
    try:
        _ensure_dir(folder)
    except OSError as e:
        raise HeroImportError(tr(MSG_SAVE_FAILED).format(e))
    _remove_leftover_copies(folder)

    # Decode a fresh copy: LVGL's decoders want a lower-case extension
    # ("photo.JPG" doesn't open), and LVGL caches images by file name, so a
    # picture edited and picked again under the same name would come back
    # stale.
    copy = _new_name(folder, "import_", "png" if fmt == "png" else "jpg")
    out = _new_name(folder, "hero" + slot_suffix + "_", "bin")
    try:
        try:
            _copy(src_path, copy)
        except OSError as e:
            raise _save_error(e)
        buf, stride = _render("M:" + copy, box_w, box_h)
        if not has_visible_pixels(buf):
            raise HeroImportError(MSG_UNREADABLE)
        _write_hero(out, box_w, box_h, stride, buf)
    finally:
        _forget_decoded("M:" + copy)
        remove_quietly(copy)
    return out


def _write_hero(path, w, h, stride, buf, cf=LV_COLOR_FORMAT_ARGB8888):
    try:
        with open(path, "wb") as f:
            f.write(bin_header(w, h, stride, cf))
            f.write(buf)
    except OSError as e:
        remove_quietly(path)
        raise _save_error(e)


def photo_bytes_per_pixel(cf):
    """Bytes a pixel of a camera frame in LVGL colour format `cf`: RGB565
    (byte-swapped or not) in colour, L8 in grey. None for other formats."""
    import lvgl as lv

    if cf in (lv.COLOR_FORMAT.RGB565, lv.COLOR_FORMAT.RGB565_SWAPPED):
        return 2
    if cf == lv.COLOR_FORMAT.L8:
        return 1
    return None


def import_photo(frame, w, h, cf, rotation, slot_suffix, box_w, box_h):
    """Turn a camera photo (HeroCameraActivity's result: `frame` pixels of
    w x h in LVGL colour format `cf`, shown turned by `rotation`) into a
    box_w x box_h hero for the wallet slot with this pref suffix. Returns the
    path of the new .bin file. Raises HeroImportError with a message for the
    user. Nothing is decoded: LVGL draws the pixels straight from memory."""
    bpp = photo_bytes_per_pixel(cf)
    if bpp is None or w <= 0 or h <= 0 or not frame or len(frame) < w * h * bpp:
        raise HeroImportError(MSG_PHOTO_UNUSABLE)

    folder = IMPORT_DIR
    try:
        _ensure_dir(folder)
    except OSError as e:
        raise HeroImportError(tr(MSG_SAVE_FAILED).format(e))

    import lvgl as lv

    dsc = lv.image_dsc_t({
        "header": {
            "magic": lv.IMAGE_HEADER_MAGIC,
            "cf": cf,
            "w": w,
            "h": h,
            "stride": w * bpp,
        },
        "data_size": w * h * bpp,
        "data": frame,
    })
    buf, stride = _render(dsc, box_w, box_h, (w, h, rotation))
    out = _new_name(folder, "hero" + slot_suffix + "_", "bin")
    _write_hero(out, box_w, box_h, stride, buf, LV_COLOR_FORMAT_RGB565)
    return out


def load_hero_image(path):
    """(image_dsc, data, width, height) for an imported hero, with the pixels
    held in RAM (keep `data` referenced while LVGL draws it), or None if the
    file is missing, not one of ours, or doesn't fit in the free memory."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            size = parse_bin_header(f.read(BIN_HEADER_BYTES))
            if size is None:
                return None
            w, h, stride, cf = size
            data = f.read()
    except (OSError, MemoryError):
        return None
    if len(data) < stride * h:
        return None
    import lvgl as lv
    dsc = lv.image_dsc_t({
        "header": {
            "magic": lv.IMAGE_HEADER_MAGIC,
            "cf": cf,
            "w": w,
            "h": h,
            "stride": stride,
        },
        "data_size": len(data),
        "data": data,
    })
    return dsc, data, w, h
