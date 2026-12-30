"""Takes hidden data (GPS place, camera, phone, dates, names, embedded thumbnails) out of an image file.

The picture itself is copied byte for byte, so nothing is lost: only the parts of the file around it change. The
rotation, the colour profile and the copyright line are kept or added, so it looks the same everywhere.
"""
import io
import struct
import zlib

from PIL import Image

from .config import COPYRIGHT_NOTICE


class CannotClean(ValueError):
    pass


def _exif(rotation: int) -> bytes:
    """EXIF with only the rotation and the copyright line, without the "Exif" heading."""
    exif = Image.Exif()
    if rotation in range(2, 9):
        exif[0x0112] = rotation
    exif[0x8298] = COPYRIGHT_NOTICE.encode("ascii", "ignore").decode()
    return exif.tobytes().removeprefix(b"Exif\0\0")


def clean(data: bytes) -> bytes:
    """The same picture without its hidden data. Raises CannotClean rather than let anything through."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt, size, rotation, alpha = im.format, im.size, im.getexif().get(0x0112, 1), "A" in im.getbands()
        info = _exif(rotation)
        if fmt in ("JPEG", "MPO"):
            out = _jpeg(data, info)
        elif fmt == "PNG":
            out = _png(data, info)
        elif fmt == "WEBP":
            out = _webp(data, info, size, alpha)
        else:
            raise CannotClean(f"{fmt} files are not supported")
        with Image.open(io.BytesIO(out)) as im:
            same = im.size == size and im.getexif().get(0x0112, 1) == rotation and not im.getexif().get_ifd(0x8825)
    except CannotClean:
        raise
    except Exception as e:  # a damaged file can fail in many ways
        raise CannotClean("The file is damaged") from e
    if not same:
        raise CannotClean("The file is damaged")
    return out


def _jpeg(data: bytes, info: bytes) -> bytes:
    out = bytearray(b"\xff\xd8")
    exif = b"Exif\0\0" + info
    app1 = b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif
    placed, at = False, 2
    while True:
        if data[at] != 0xFF:
            raise CannotClean("The file is damaged")
        while data[at + 1] == 0xFF:  # padding
            at += 1
        mark = data[at + 1]
        if mark == 0xD9:  # the end of the picture; phones put a second one, with its own GPS, after this
            return bytes(out + b"\xff\xd9")
        length = struct.unpack(">H", data[at + 2:at + 4])[0]
        body = data[at + 4:at + 2 + length]
        keep = not (0xE0 <= mark <= 0xEF or mark == 0xFE)  # APPn and comments hold the hidden data, except:
        keep = keep or (mark == 0xE0 and body[:5] == b"JFIF\0") or (mark == 0xE2 and body[:12] == b"ICC_PROFILE\0") \
            or (mark == 0xEE and body[:5] == b"Adobe")
        if not placed and mark != 0xE0:
            out += app1
            placed = True
        if keep:
            out += data[at:at + 2 + length]
        at += 2 + length
        if mark == 0xDA:  # pixels follow, up to the next real marker
            start = at
            while True:
                at = data.find(b"\xff", at)
                if at < 0 or at + 1 >= len(data):  # cut short, but it opened: end it properly
                    return bytes(out + data[start:len(data) if at < 0 else at] + b"\xff\xd9")
                if data[at + 1] == 0 or 0xD0 <= data[at + 1] <= 0xD7:
                    at += 2
                elif data[at + 1] == 0xFF:
                    at += 1
                else:
                    break
            out += data[start:at]


_PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"pHYs",
             b"cICP", b"mDCV", b"cLLI", b"acTL", b"fcTL", b"fdAT"}


def _png(data: bytes, info: bytes) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    out, at = bytearray(data[:8]), 8
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        if kind in _PNG_KEEP:
            out += data[at:at + 12 + length]
        if kind == b"IHDR":
            out += chunk(b"eXIf", info) + chunk(b"tEXt", b"Copyright\0" + COPYRIGHT_NOTICE.encode("latin-1", "ignore"))
        if kind == b"IEND":
            break
        at += 12 + length
    return bytes(out)


def _webp(data: bytes, info: bytes, size: tuple[int, int], alpha: bool) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return kind + struct.pack("<I", len(body)) + body + b"\0" * (len(body) % 2)

    kept, head, at = bytearray(), None, 12
    while at + 8 <= len(data):
        kind, length = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        body = data[at + 8:at + 8 + length]
        if kind == b"VP8X":
            head = bytearray(body)
        elif kind in (b"ICCP", b"ANIM", b"ANMF", b"ALPH", b"VP8 ", b"VP8L"):
            kept += chunk(kind, body)
        at += 8 + length + length % 2
    if head is None:
        head = bytearray([0x10 if alpha else 0, 0, 0, 0]) + (size[0] - 1).to_bytes(3, "little") + (size[1] - 1).to_bytes(3, "little")
    head[0] = head[0] & ~0x04 | 0x08  # no XMP, has EXIF
    body = b"WEBP" + chunk(b"VP8X", bytes(head)) + bytes(kept) + chunk(b"EXIF", info)
    return b"RIFF" + struct.pack("<I", len(body)) + body
