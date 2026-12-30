"""Image pipeline: validate an upload and make the web renditions.

Each image gets:
  thumb    480 px  WebP   grid cards
  small    960 px  WebP   large cards, 2x screens
  preview 1600 px  WebP   quick preview, with a watermark baked in
The original is stored untouched in private storage and never served directly.
"""
import hashlib
import io
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

from . import colour, config

Image.MAX_IMAGE_PIXELS = config.MAX_PIXELS

FORMATS = {"JPEG": (".jpg", "image/jpeg"), "PNG": (".png", "image/png"), "WEBP": (".webp", "image/webp"),
           "MPO": (".jpg", "image/jpeg")}  # how many phones save a JPEG: with a second picture inside

MIMES = {ext: mime for ext, mime in FORMATS.values()}

# name, longest side in px, watermark?
RENDITIONS = (("preview", 1600, True), ("small", 960, False), ("thumb", 480, False))


class InvalidImage(ValueError):
    pass


@dataclass
class Processed:
    width: int
    height: int
    orientation: str
    color: str
    sha256: str
    ext: str
    mime: str
    renditions: dict[str, bytes]  # name -> webp bytes
    palette: bytes  # colour histogram for search by colour (see colour.py)


def rendition_key(asset_key: str, version: int, name: str) -> str:
    # The two-character shard keeps any one folder small on local disks.
    return f"i/{asset_key[:2]}/{asset_key}/{name}-v{version}.webp"


def original_key(asset_key: str, ext: str) -> str:
    return f"originals/{asset_key[:2]}/{asset_key}{ext}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def orientation_of(w: int, h: int) -> str:
    ratio = w / h
    return "square" if 0.95 <= ratio <= 1.05 else ("landscape" if ratio > 1 else "portrait")


def process(data: bytes) -> Processed:
    """Validate the bytes as a real image and build every rendition. CPU-bound; run off the event loop."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()  # catches truncated / corrupt files cheaply
    except (UnidentifiedImageError, OSError, SyntaxError) as e:
        raise InvalidImage("The file is not a readable image") from e
    except Image.DecompressionBombError as e:
        raise InvalidImage("The image has too many pixels") from e
    if fmt not in FORMATS:
        raise InvalidImage("Upload a JPEG, PNG or WebP image")

    try:
        im = Image.open(io.BytesIO(data))
        orig_w, orig_h = im.size
        if im.getexif().get(0x0112) in (5, 6, 7, 8):  # EXIF says the camera was turned 90°
            orig_w, orig_h = orig_h, orig_w
        if fmt in ("JPEG", "MPO"):
            # Let libjpeg decode at reduced scale: much faster and lighter for huge photos.
            im.draft("RGB", (RENDITIONS[0][1] * 2, RENDITIONS[0][1] * 2))
        im = ImageOps.exif_transpose(im)
        has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        im = im.convert("RGBA" if has_alpha else "RGB")
    except (OSError, ValueError) as e:
        raise InvalidImage("The image could not be decoded") from e

    renditions: dict[str, bytes] = {}
    current = im
    for name, size, watermark in RENDITIONS:  # largest first; each smaller one is cut from the last
        current = current.copy()
        current.thumbnail((size, size), Image.Resampling.LANCZOS)
        out = add_watermark(current) if watermark else current
        buf = io.BytesIO()
        out.save(buf, "WEBP", quality=82 if name != "thumb" else 78, method=4)  # no EXIF/GPS carried over
        renditions[name] = buf.getvalue()

    palette = palette_of(current)  # from the smallest rendition: cheap and plenty for 56x56
    avg = im.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    ext, mime = FORMATS[fmt]
    return Processed(
        width=orig_w,
        height=orig_h,
        orientation=orientation_of(orig_w, orig_h),
        color="#{:02x}{:02x}{:02x}".format(*avg[:3]),
        sha256=sha256(data),
        ext=ext,
        mime=mime,
        renditions=renditions,
        palette=palette,
    )


def palette_of(im: Image.Image) -> bytes:
    """The image's colour histogram, measured as the website measures a reference file:
    drawn on white at 56x56, then counted into 6x6x6 RGB bins."""
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        white = Image.new("RGBA", im.size, (255, 255, 255, 255))
        white.alpha_composite(im)
        im = white
    small = im.convert("RGB").resize((colour.SIDE, colour.SIDE), Image.Resampling.BILINEAR)
    raw = small.tobytes()
    return colour.pack(colour.histogram(zip(raw[0::3], raw[1::3], raw[2::3])))


def palette_from_file(data: bytes) -> bytes:
    """Histogram straight from stored bytes (to fill in images added before colour search)."""
    im = Image.open(io.BytesIO(data))
    im.draft("RGB", (400, 400))
    im = ImageOps.exif_transpose(im)
    im.thumbnail((480, 480))
    return palette_of(im)


def small_jpeg(data: bytes, size: int = 1024) -> bytes:
    """A small plain JPEG for the AI to read (describe.py): upright, on white, no EXIF or location."""
    try:
        im = Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"])
        im.draft("RGB", (size * 2, size * 2))
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            white = Image.new("RGBA", im.size, (255, 255, 255, 255))
            white.alpha_composite(im)
            im = white
        im = im.convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError) as e:
        raise InvalidImage("The image could not be read") from e
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


@lru_cache(maxsize=8)
def _font(size: int) -> ImageFont.ImageFont:
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def add_watermark(im: Image.Image) -> Image.Image:
    """Tile the brand diagonally across the picture, light enough to still judge the photo."""
    w, h = im.size
    font = _font(max(14, int(min(w, h) / 16)))
    text = config.WATERMARK_TEXT
    left, top, right, bottom = font.getbbox(text)
    tw, th = right - left, bottom - top

    # Draw on a larger square, rotate it, then crop the middle back to the picture's size.
    side = int((w**2 + h**2) ** 0.5) + tw
    layer = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step_x, step_y = int(tw * 1.6), int(th * 5)
    for row, y in enumerate(range(0, side, step_y)):
        offset = (step_x // 2) * (row % 2)
        for x in range(-step_x + offset, side, step_x):
            draw.text((x, y), text, font=font, fill=(255, 255, 255, 92), stroke_width=1, stroke_fill=(0, 0, 0, 40))
    layer = layer.rotate(30, resample=Image.Resampling.BICUBIC)
    cx, cy = (side - w) // 2, (side - h) // 2
    layer = layer.crop((cx, cy, cx + w, cy + h))

    base = im.convert("RGBA")
    base.alpha_composite(layer)
    return base if im.mode == "RGBA" else base.convert("RGB")


def preview_jpeg(original: bytes, size: int = 1600) -> bytes:
    """A watermarked JPEG of the original for the free preview download."""
    try:
        im = Image.open(io.BytesIO(original))
        im.draft("RGB", (size * 2, size * 2))
        im = ImageOps.exif_transpose(im).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise InvalidImage("The image could not be decoded") from e
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    add_watermark(im).save(buf, "JPEG", quality=88, optimize=True)
    return buf.getvalue()
