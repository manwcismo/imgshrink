"""imgshrink: batch resize, convert and shrink images.

Standard library only for PPM/BMP; Pillow is an optional extra that unlocks
PNG/JPEG/WebP/GIF.
"""

from .image import Image, detect_format, parse_bmp, parse_ppm, resize, target_size, write_bmp, write_ppm

__version__ = "0.1.0"
__all__ = [
    "Image",
    "detect_format",
    "parse_bmp",
    "parse_ppm",
    "resize",
    "target_size",
    "write_bmp",
    "write_ppm",
    "__version__",
]
