"""Real tests: samples are generated in-memory / in temp dirs, no fixtures.

Run from the project root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""

import contextlib
import io
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from imgshrink.cli import pillow_available, run  # noqa: E402
from imgshrink.image import (  # noqa: E402
    Image,
    detect_format,
    parse_bmp,
    parse_ppm,
    resize,
    target_size,
    write_bmp,
    write_ppm,
)


def gradient(width=8, height=6, alpha=255):
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            pixels += bytes((x * 30 % 256, y * 40 % 256, (x + y) * 17 % 256, alpha))
    return Image(width, height, bytes(pixels))


def run_cli(argv, env=None):
    buf = io.StringIO()
    with mock.patch.dict(os.environ, env or {}):
        if env is None:
            os.environ.pop("IMGSHRINK_NO_PILLOW", None)
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = run(argv)
    return code, buf.getvalue()


class TestDetect(unittest.TestCase):
    def test_magic_bytes(self):
        self.assertEqual(detect_format(b"\x89PNG\r\n\x1a\n...."), "png")
        self.assertEqual(detect_format(b"\xff\xd8\xff\xe0...."), "jpeg")
        self.assertEqual(detect_format(b"RIFF\x00\x00\x00\x00WEBP"), "webp")
        self.assertEqual(detect_format(b"GIF89a...."), "gif")
        self.assertEqual(detect_format(b"BM...."), "bmp")
        self.assertEqual(detect_format(b"P6\n1 1\n255\n"), "ppm")
        self.assertEqual(detect_format(b"P3 1 1 255"), "ppm")
        self.assertIsNone(detect_format(b"hello world"))


class TestPPM(unittest.TestCase):
    def test_p6_roundtrip(self):
        img = gradient(5, 4)
        back = parse_ppm(write_ppm(img))
        self.assertEqual((back.width, back.height), (5, 4))
        self.assertEqual(back.pixels, img.pixels)

    def test_p3_with_comments(self):
        data = b"P3\n# a comment\n2 1 # inline\n255\n255 0 0   0 128 255\n"
        img = parse_ppm(data)
        self.assertEqual(img.pixel(0, 0), (255, 0, 0, 255))
        self.assertEqual(img.pixel(1, 0), (0, 128, 255, 255))

    def test_p6_16bit_maxval_scales(self):
        # maxval 65535, one red pixel at full intensity (big-endian samples)
        data = b"P6\n1 1\n65535\n" + struct.pack(">HHH", 65535, 32768, 0)
        img = parse_ppm(data)
        self.assertEqual(img.pixel(0, 0), (255, 128, 0, 255))

    def test_truncated_raises(self):
        with self.assertRaises(ValueError):
            parse_ppm(b"P6\n4 4\n255\n\x00\x01\x02")


class TestBMP(unittest.TestCase):
    def test_handcrafted_24bit_bottom_up_with_padding(self):
        # 2x2, rows padded from 6 to 8 bytes. Bottom row first in the file.
        # Top row: red, green. Bottom row: blue, white. Stored as BGR.
        raster = bytes([
            255, 0, 0,   255, 255, 255, 0, 0,   # bottom: blue, white + pad
            0, 0, 255,   0, 255, 0,     0, 0,   # top: red, green + pad
        ])
        header = struct.pack("<2sIHHI", b"BM", 54 + len(raster), 0, 0, 54)
        header += struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 24, 0, len(raster), 2835, 2835, 0, 0)
        img = parse_bmp(header + raster)
        self.assertEqual(img.pixel(0, 0), (255, 0, 0, 255))
        self.assertEqual(img.pixel(1, 0), (0, 255, 0, 255))
        self.assertEqual(img.pixel(0, 1), (0, 0, 255, 255))
        self.assertEqual(img.pixel(1, 1), (255, 255, 255, 255))

    def test_32bit_roundtrip_preserves_alpha(self):
        img = gradient(3, 3, alpha=77)
        back = parse_bmp(write_bmp(img, 32))
        self.assertEqual(back.pixels, img.pixels)

    def test_32bit_all_zero_alpha_means_opaque(self):
        # Writers that leave the reserved alpha byte at 0 must not turn
        # the picture fully transparent.
        img = Image(2, 1, bytes((10, 20, 30, 0, 40, 50, 60, 0)))
        back = parse_bmp(write_bmp(img, 32))
        self.assertEqual(back.pixel(0, 0), (10, 20, 30, 255))
        self.assertFalse(back.has_alpha())

    def test_24bit_roundtrip(self):
        img = gradient(7, 5)  # odd width exercises row padding
        back = parse_bmp(write_bmp(img, 24))
        self.assertEqual(back.pixels, img.pixels)

    def test_unsupported_bit_depth_raises(self):
        data = bytearray(write_bmp(gradient(2, 2), 24))
        struct.pack_into("<H", data, 28, 8)  # pretend 8-bit
        with self.assertRaises(ValueError):
            parse_bmp(bytes(data))


class TestResize(unittest.TestCase):
    def test_nearest_downscale_exact_pixels(self):
        img = gradient(4, 4)
        small = resize(img, 2, 2, "nearest")
        # Centre-aligned sampling picks source pixels (1,1),(3,1),(1,3),(3,3)
        self.assertEqual(small.pixel(0, 0), img.pixel(1, 1))
        self.assertEqual(small.pixel(1, 0), img.pixel(3, 1))
        self.assertEqual(small.pixel(0, 1), img.pixel(1, 3))
        self.assertEqual(small.pixel(1, 1), img.pixel(3, 3))

    def test_bilinear_upscale_midpoint_is_average(self):
        img = Image(2, 1, bytes((0, 0, 0, 255, 200, 100, 50, 255)))
        big = resize(img, 3, 1, "bilinear")
        self.assertEqual(big.pixel(0, 0), (0, 0, 0, 255))
        self.assertEqual(big.pixel(1, 0), (100, 50, 25, 255))
        self.assertEqual(big.pixel(2, 0), (200, 100, 50, 255))

    def test_same_size_is_identity(self):
        img = gradient(4, 3)
        self.assertEqual(resize(img, 4, 3).pixels, img.pixels)

    def test_target_size_max_never_upscales(self):
        self.assertEqual(target_size(100, 50, max_width=200), (100, 50))
        self.assertEqual(target_size(100, 50, max_width=40), (40, 20))
        self.assertEqual(target_size(100, 50, max_height=10), (20, 10))
        self.assertEqual(target_size(100, 50, scale=0.5), (50, 25))
        self.assertEqual(target_size(100, 50, max_width=30, scale=0.5), (30, 15))

    def test_target_size_rejects_bad_arguments(self):
        for kwargs in ({"max_width": 0}, {"max_height": -5},
                       {"scale": 0}, {"scale": float("nan")},
                       {"scale": float("inf")}, {"scale": 1e9}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    target_size(100, 50, **kwargs)


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root / "in"
        (self.src / "sub").mkdir(parents=True)
        (self.src / "a.ppm").write_bytes(write_ppm(gradient(16, 12)))
        (self.src / "sub" / "b.bmp").write_bytes(write_bmp(gradient(10, 10), 24))
        (self.src / "notes.txt").write_text("not an image")

    def tearDown(self):
        self.tmp.cleanup()

    def test_batch_recursive_convert_and_report(self):
        out = self.root / "out"
        code, report = run_cli([str(self.src), "-o", str(out), "--recursive",
                                "--format", "bmp", "--max-width", "8"])
        self.assertEqual(code, 0, report)
        a = parse_bmp((out / "a.bmp").read_bytes())
        self.assertEqual((a.width, a.height), (8, 6))
        b = parse_bmp((out / "sub" / "b.bmp").read_bytes())
        self.assertEqual((b.width, b.height), (8, 8))
        self.assertIn("2 succeeded, 1 skipped, 0 failed", report)
        self.assertIn("saved", report)

    def test_non_recursive_skips_subdir(self):
        out = self.root / "out"
        code, report = run_cli([str(self.src), "-o", str(out), "--scale", "0.5"])
        self.assertEqual(code, 0, report)
        self.assertTrue((out / "a.ppm").exists())
        self.assertFalse((out / "sub").exists())
        img = parse_ppm((out / "a.ppm").read_bytes())
        self.assertEqual((img.width, img.height), (8, 6))

    def test_dry_run_writes_nothing(self):
        out = self.root / "out"
        code, report = run_cli([str(self.src), "-o", str(out), "--recursive", "--dry-run"])
        self.assertEqual(code, 0, report)
        self.assertIn("Dry run: 2 planned", report)
        self.assertFalse(out.exists())

    def test_bmp_quality_drops_alpha_bit_depth(self):
        src = self.root / "alpha.bmp"
        src.write_bytes(write_bmp(gradient(6, 6, alpha=90), 32))
        out = self.root / "out"
        code, _ = run_cli([str(src), "-o", str(out), "--quality", "30"])
        self.assertEqual(code, 0)
        data = (out / "alpha.bmp").read_bytes()
        (bpp,) = struct.unpack_from("<H", data, 28)
        self.assertEqual(bpp, 24)
        self.assertLess(len(data), len(src.read_bytes()))

    def test_output_collision_does_not_overwrite(self):
        # a.ppm and a.bmp both convert to a.ppm: the second must fail
        # loudly instead of silently replacing the first result.
        src = self.root / "collide"
        src.mkdir()
        (src / "a.ppm").write_bytes(write_ppm(gradient(4, 4)))
        (src / "a.bmp").write_bytes(write_bmp(gradient(4, 4), 24))
        out = self.root / "out"
        code, report = run_cli([str(src), "-o", str(out), "--format", "ppm"])
        self.assertEqual(code, 1)
        self.assertIn("would overwrite", report)
        self.assertIn("1 succeeded, 0 skipped, 1 failed", report)
        self.assertTrue((out / "a.ppm").exists())

    def test_output_dir_must_not_be_input_dir(self):
        code, report = run_cli([str(self.src), "-o", str(self.src)])
        self.assertEqual(code, 2)
        self.assertIn("output directory", report)

    def test_huge_scale_fails_cleanly(self):
        code, report = run_cli(
            [str(self.src / "a.ppm"), "-o", str(self.root / "out"),
             "--scale", "1e9"]
        )
        self.assertEqual(code, 1)
        self.assertIn("safety limit", report)

    def test_missing_input_returns_2(self):
        code, _ = run_cli([str(self.root / "nope")])
        self.assertEqual(code, 2)

    def test_png_without_pillow_fails_clearly(self):
        fake_png = self.root / "photo.png"
        fake_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        out = self.root / "out"
        code, report = run_cli([str(fake_png), "-o", str(out)],
                               env={"IMGSHRINK_NO_PILLOW": "1"})
        self.assertEqual(code, 1)
        self.assertIn("pip install Pillow", report)
        self.assertIn("docs/index.html", report)
        self.assertFalse((out / "photo.png").exists())

    def test_ppm_to_png_without_pillow_fails_clearly(self):
        out = self.root / "out"
        code, report = run_cli([str(self.src / "a.ppm"), "-o", str(out), "--format", "png"],
                               env={"IMGSHRINK_NO_PILLOW": "1"})
        self.assertEqual(code, 1)
        self.assertIn("PNG output needs Pillow", report)
        self.assertFalse((out / "a.png").exists())


@unittest.skipUnless(pillow_available(), "Pillow not installed")
class TestPillowPath(unittest.TestCase):
    def test_png_to_jpeg_resize_and_quality(self):
        from PIL import Image as PILImage

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "photo.png"
            PILImage.new("RGB", (64, 48), (200, 30, 30)).save(src)
            out = root / "out"
            code, report = run_cli([str(src), "-o", str(out), "--format", "jpeg",
                                    "--max-width", "32", "--quality", "70"])
            self.assertEqual(code, 0, report)
            data = (out / "photo.jpg").read_bytes()
            self.assertEqual(detect_format(data), "jpeg")
            with PILImage.open(io.BytesIO(data)) as im:
                self.assertEqual(im.size, (32, 24))

    def test_ppm_to_webp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "a.ppm"
            src.write_bytes(write_ppm(gradient(20, 10)))
            out = root / "out"
            code, report = run_cli([str(src), "-o", str(out), "--format", "webp",
                                    "--quality", "80"])
            self.assertEqual(code, 0, report)
            self.assertEqual(detect_format((out / "a.webp").read_bytes()), "webp")


if __name__ == "__main__":
    unittest.main()
