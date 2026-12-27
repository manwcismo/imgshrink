"""Core image model plus pure-standard-library PPM/BMP codecs and resizing.

Pixels are stored as RGBA bytes, row-major, top row first, 4 bytes per pixel.
No third-party code is used anywhere in this module.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass


@dataclass
class Image:
    width: int
    height: int
    pixels: bytes  # RGBA, len == width * height * 4

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"invalid image size {self.width}x{self.height}")
        expected = self.width * self.height * 4
        if len(self.pixels) != expected:
            raise ValueError(
                f"pixel buffer is {len(self.pixels)} bytes, expected {expected} "
                f"for {self.width}x{self.height} RGBA"
            )

    def pixel(self, x: int, y: int) -> tuple[int, int, int, int]:
        i = (y * self.width + x) * 4
        p = self.pixels
        return p[i], p[i + 1], p[i + 2], p[i + 3]

    def has_alpha(self) -> bool:
        return any(b != 255 for b in self.pixels[3::4])


def detect_format(data: bytes) -> str | None:
    """Identify an image format from its file header (magic bytes)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data.startswith(b"BM"):
        return "bmp"
    if len(data) >= 3 and data[:2] in (b"P3", b"P6") and data[2:3].isspace():
        return "ppm"
    return None


# ---------------------------------------------------------------------------
# PPM (P3 ASCII / P6 binary)
# ---------------------------------------------------------------------------

def _ppm_tokens(data: bytes, count: int) -> tuple[list[bytes], int]:
    """Read `count` whitespace-separated header tokens, honouring # comments.

    Returns (tokens, offset_of_first_byte_after_last_token).
    """
    tokens: list[bytes] = []
    i, n = 0, len(data)
    while len(tokens) < count:
        while i < n:
            if data[i : i + 1] == b"#":
                while i < n and data[i : i + 1] not in (b"\n", b"\r"):
                    i += 1
            elif data[i : i + 1].isspace():
                i += 1
            else:
                break
        if i >= n:
            raise ValueError("truncated PPM header")
        start = i
        while i < n and not data[i : i + 1].isspace() and data[i : i + 1] != b"#":
            i += 1
        tokens.append(data[start:i])
    return tokens, i


def parse_ppm(data: bytes) -> Image:
    tokens, pos = _ppm_tokens(data, 4)
    magic = tokens[0]
    if magic not in (b"P3", b"P6"):
        raise ValueError(f"not a PPM file (magic {magic!r}); only P3/P6 are supported")
    try:
        width, height, maxval = (int(t) for t in tokens[1:4])
    except ValueError as exc:
        raise ValueError("invalid PPM header: width/height/maxval must be integers") from exc
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid PPM size {width}x{height}")
    if not 1 <= maxval <= 65535:
        raise ValueError(f"invalid PPM maxval {maxval} (must be 1..65535)")

    count = width * height * 3
    if magic == b"P6":
        # Exactly one whitespace byte separates the header from the raster.
        if pos < len(data) and data[pos : pos + 1].isspace():
            pos += 1
        bytes_per_sample = 1 if maxval < 256 else 2
        needed = count * bytes_per_sample
        raster = data[pos : pos + needed]
        if len(raster) < needed:
            raise ValueError(
                f"truncated PPM raster: need {needed} bytes, found {len(raster)}"
            )
        if bytes_per_sample == 1:
            samples = list(raster)
        else:  # 16-bit samples are big-endian in PPM
            samples = [struct.unpack_from(">H", raster, i)[0] for i in range(0, needed, 2)]
    else:  # P3: ASCII decimal samples, comments allowed anywhere
        body = data[pos:]
        # Strip comments before splitting.
        lines = []
        for line in body.splitlines():
            hash_at = line.find(b"#")
            lines.append(line if hash_at < 0 else line[:hash_at])
        fields = b" ".join(lines).split()
        if len(fields) < count:
            raise ValueError(
                f"truncated PPM raster: need {count} samples, found {len(fields)}"
            )
        try:
            samples = [int(f) for f in fields[:count]]
        except ValueError as exc:
            raise ValueError("invalid PPM raster: samples must be integers") from exc

    pixels = bytearray(width * height * 4)
    if maxval == 255:
        scaled = samples
    else:
        scaled = [round(s * 255 / maxval) for s in samples]
    for i, value in enumerate(scaled):
        if not 0 <= value <= 255:
            raise ValueError(f"PPM sample out of range: {value}")
        pixels[(i // 3) * 4 + (i % 3)] = value
    pixels[3::4] = b"\xff" * (width * height)
    return Image(width, height, bytes(pixels))


def write_ppm(image: Image) -> bytes:
    """Encode as binary PPM (P6, maxval 255). Alpha is dropped (PPM has none)."""
    header = f"P6\n{image.width} {image.height}\n255\n".encode("ascii")
    rgb = bytearray(image.width * image.height * 3)
    src = image.pixels
    for i in range(image.width * image.height):
        rgb[i * 3 : i * 3 + 3] = src[i * 4 : i * 4 + 3]
    return header + bytes(rgb)


# ---------------------------------------------------------------------------
# BMP (24/32-bit uncompressed, BITMAPINFOHEADER and later)
# ---------------------------------------------------------------------------

def parse_bmp(data: bytes) -> Image:
    if len(data) < 54 or not data.startswith(b"BM"):
        raise ValueError("not a BMP file (missing 'BM' header)")
    (data_offset,) = struct.unpack_from("<I", data, 10)
    (dib_size,) = struct.unpack_from("<I", data, 14)
    if dib_size < 40:
        raise ValueError(f"unsupported BMP DIB header size {dib_size} (need >= 40)")
    width, raw_height = struct.unpack_from("<ii", data, 18)
    planes, bpp = struct.unpack_from("<HH", data, 26)
    (compression,) = struct.unpack_from("<I", data, 30)
    if planes != 1:
        raise ValueError(f"unsupported BMP plane count {planes} (must be 1)")
    if bpp not in (24, 32):
        raise ValueError(f"unsupported BMP bit depth {bpp} (only 24/32 are supported)")
    if compression != 0:
        raise ValueError(
            f"unsupported BMP compression {compression} (only uncompressed BI_RGB)"
        )
    if width <= 0 or raw_height == 0:
        raise ValueError(f"invalid BMP size {width}x{raw_height}")
    top_down = raw_height < 0
    height = abs(raw_height)
    bytes_per_pixel = bpp // 8
    stride = ((bpp * width + 31) // 32) * 4  # rows padded to 4-byte boundary
    needed = data_offset + stride * height
    if len(data) < needed:
        raise ValueError(
            f"truncated BMP raster: need {needed} bytes, found {len(data)}"
        )

    pixels = bytearray(width * height * 4)
    for row in range(height):
        src_row = row if top_down else height - 1 - row
        base = data_offset + src_row * stride
        for x in range(width):
            s = base + x * bytes_per_pixel
            d = (row * width + x) * 4
            pixels[d] = data[s + 2]      # R (BMP stores BGR/BGRA)
            pixels[d + 1] = data[s + 1]  # G
            pixels[d + 2] = data[s]      # B
            pixels[d + 3] = data[s + 3] if bpp == 32 else 255
    if bpp == 32 and not any(pixels[3::4]):
        # Many BMP writers leave the reserved alpha byte at 0 for every
        # pixel.  That means "unused", not "fully transparent" -- treating
        # it literally would turn the image invisible (e.g. all-white when
        # composited to JPEG).
        pixels[3::4] = b"\xff" * (width * height)
    return Image(width, height, bytes(pixels))


def write_bmp(image: Image, bit_depth: int = 24) -> bytes:
    """Encode as uncompressed BMP. bit_depth is 24 (no alpha) or 32 (BGRA)."""
    if bit_depth not in (24, 32):
        raise ValueError(f"unsupported BMP bit depth {bit_depth} (only 24/32)")
    width, height = image.width, image.height
    bytes_per_pixel = bit_depth // 8
    stride = ((bit_depth * width + 31) // 32) * 4
    raster_size = stride * height
    data_offset = 14 + 40
    file_size = data_offset + raster_size

    header = struct.pack(
        "<2sIHHI", b"BM", file_size, 0, 0, data_offset
    ) + struct.pack(
        "<IiiHHIIiiII",
        40, width, height, 1, bit_depth, 0, raster_size, 2835, 2835, 0, 0,
    )

    raster = bytearray(raster_size)  # zero-filled: row padding stays 0
    src = image.pixels
    for row in range(height):
        src_row = height - 1 - row  # BMP rasters are bottom-up by default
        base = row * stride
        for x in range(width):
            s = (src_row * width + x) * 4
            d = base + x * bytes_per_pixel
            raster[d] = src[s + 2]
            raster[d + 1] = src[s + 1]
            raster[d + 2] = src[s]
            if bit_depth == 32:
                raster[d + 3] = src[s + 3]
    return header + bytes(raster)


# ---------------------------------------------------------------------------
# Resizing
# ---------------------------------------------------------------------------

#: Safety cap on output size (100 megapixels, in line with Pillow's
#: decompression-bomb threshold).  Pure-Python pixel loops would be
#: unusable far below this anyway.
MAX_PIXELS = 100_000_000

def target_size(
    width: int,
    height: int,
    max_width: int | None = None,
    max_height: int | None = None,
    scale: float | None = None,
) -> tuple[int, int]:
    """Compute output dimensions.

    `scale` multiplies both sides (may upscale). max_width/max_height only
    ever shrink, preserving aspect ratio. If both are given, scale applies
    first and the max bounds then cap the result.

    Raises ValueError for non-positive bounds, a non-finite scale, or a
    result over MAX_PIXELS (a guard against accidental huge allocations).
    """
    for name, bound in (("max_width", max_width), ("max_height", max_height)):
        if bound is not None and bound <= 0:
            raise ValueError(f"{name} must be positive")
    if scale is not None:
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError("scale must be a positive finite number")
        new_w = max(1, round(width * scale))
        new_h = max(1, round(height * scale))
    else:
        new_w, new_h = width, height
    ratio = 1.0
    if max_width is not None and new_w > max_width:
        ratio = min(ratio, max_width / new_w)
    if max_height is not None and new_h > max_height:
        ratio = min(ratio, max_height / new_h)
    if ratio < 1.0:
        new_w = max(1, round(new_w * ratio))
        new_h = max(1, round(new_h * ratio))
    if new_w * new_h > MAX_PIXELS:
        raise ValueError(
            f"output would be {new_w}x{new_h} ({new_w * new_h} pixels), "
            f"over the {MAX_PIXELS}-pixel safety limit; "
            "use --max-width/--max-height or a smaller --scale"
        )
    return new_w, new_h


def resize(image: Image, new_width: int, new_height: int, method: str = "bilinear") -> Image:
    if method not in ("nearest", "bilinear"):
        raise ValueError(f"unknown resize method {method!r} (nearest|bilinear)")
    if new_width <= 0 or new_height <= 0:
        raise ValueError(f"invalid target size {new_width}x{new_height}")
    if (new_width, new_height) == (image.width, image.height):
        return Image(image.width, image.height, image.pixels)

    src, sw, sh = image.pixels, image.width, image.height
    out = bytearray(new_width * new_height * 4)
    x_ratio = sw / new_width
    y_ratio = sh / new_height

    for dy in range(new_height):
        # Centre-aligned sampling: map destination pixel centres to source.
        sy = (dy + 0.5) * y_ratio - 0.5
        for dx in range(new_width):
            sx = (dx + 0.5) * x_ratio - 0.5
            d = (dy * new_width + dx) * 4
            if method == "nearest":
                ix = min(sw - 1, max(0, int(sx + 0.5)))
                iy = min(sh - 1, max(0, int(sy + 0.5)))
                s = (iy * sw + ix) * 4
                out[d : d + 4] = src[s : s + 4]
            else:
                x0 = int(sx // 1)
                y0 = int(sy // 1)
                fx = sx - x0
                fy = sy - y0
                x0c, x1c = min(sw - 1, max(0, x0)), min(sw - 1, max(0, x0 + 1))
                y0c, y1c = min(sh - 1, max(0, y0)), min(sh - 1, max(0, y0 + 1))
                for c in range(4):
                    top = src[(y0c * sw + x0c) * 4 + c] * (1 - fx) + src[(y0c * sw + x1c) * 4 + c] * fx
                    bottom = src[(y1c * sw + x0c) * 4 + c] * (1 - fx) + src[(y1c * sw + x1c) * 4 + c] * fx
                    out[d + c] = round(top * (1 - fy) + bottom * fy)
    return Image(new_width, new_height, bytes(out))
