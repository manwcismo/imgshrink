# imgshrink

Batch resize, convert and shrink images — from the command line, or right in
your browser with nothing to install.

[中文说明](README.zh-CN.md)

## Two ways to use it

### 1. Browser version (no install, recommended for photos)

Open [`docs/index.html`](docs/index.html) in any modern browser (or enable
GitHub Pages on the `docs/` folder). Drag in one or many images, set a max
width/height, pick WebP / JPEG / PNG and a quality, compare before/after
sizes side by side, then download one or all. Everything runs locally with
the browser's built-in image codecs — files are never uploaded.

### 2. Command line (batch folders, scripts)

```bash
git clone https://github.com/manwcismo/imgshrink.git
cd imgshrink
pip install .              # PPM/BMP only, zero dependencies
pip install ".[pillow]"    # + PNG/JPEG/WebP/GIF via Pillow

imgshrink photos/ -o photos_small/ --format webp --max-width 1600 --quality 82 --recursive
imgshrink scan.bmp -o out/ --scale 0.5
imgshrink input.ppm -o out/ --format bmp --method nearest
imgshrink photos/ --dry-run --recursive   # preview the plan, write nothing
```

Without installing, from a checkout: `PYTHONPATH=src python3 -m imgshrink ...`

## Features

- **Batch processing** of a single file or a whole directory, optionally
  `--recursive` (folder structure is preserved; the output folder is never
  re-scanned, and inputs are never overwritten). If two inputs would map
  to the same output file (`a.ppm` + `a.bmp` → `a.png`), the second one
  fails loudly instead of overwriting the first result; outputs left by
  earlier runs in the output folder *are* overwritten. The output folder
  must not be the input folder or one of its parents.
- **Resize** by `--max-width` / `--max-height` (aspect-preserving, never
  upscales) or `--scale`, with `--method nearest` or `bilinear`
  (centre-aligned sampling, implemented from scratch).
- **Format conversion**: PPM ⇄ BMP with the standard library alone;
  PNG / JPEG / WebP / GIF when the optional Pillow package is present.
  Formats are sniffed from file headers, not extensions.
- **Shrinking**: resizing, format choice (e.g. BMP → WebP), JPEG/WebP
  `--quality`, and for BMP a bit-depth choice — `--quality` below 60 drops
  the alpha channel (32-bit → 24-bit, 25% smaller).
- **Honest reporting**: every file is reported as `OK` / `SKIP` / `FAIL`
  with dimensions, byte sizes and percentage saved, plus a summary line.
  Unsupported work fails loudly with the reason — it never pretends to
  succeed. Exit code is non-zero if anything failed.
- **Zero runtime dependencies**: Python 3.10+ standard library only.
  Pillow is an optional extra, never required.

## Options

| Option | Meaning |
|---|---|
| `input` | Input image file or directory |
| `-o, --output DIR` | Output directory (default: `<input>_shrunk`, or `./imgshrink-output` for a single file) |
| `--format {ppm,bmp,png,jpeg,jpg,webp,gif}` | Output format (`jpg` = `jpeg`; default: keep each file's format) |
| `--max-width N` / `--max-height N` | Shrink to fit, preserving aspect ratio; never upscales |
| `--scale F` | Scale factor, e.g. `0.5` (may upscale above 1; applied first, then `--max-*` caps the result) |
| `--quality 1-100` | JPEG/WebP quality (Pillow); for BMP, < 60 drops alpha (32→24 bit); ignored for PPM/PNG/GIF |
| `--method {nearest,bilinear}` | Resize algorithm (default `bilinear`) |
| `--recursive` | Recurse into subdirectories |
| `--dry-run` | Report the plan without writing files |

Example report:

```
OK      photos/a.png -> photos_small/a.webp  4032x3024 -> 1600x1200  5242880 -> 412300 bytes (+92.1% saved)
SKIP    photos/notes.txt  (unrecognized file header (not a supported image))
Done: 1 succeeded, 1 skipped, 0 failed. Total 5242880 -> 412300 bytes (+92.1% saved).
```

## Format support

| Format | Read | Write | Needs |
|---|---|---|---|
| PPM (P3/P6, incl. 16-bit maxval) | ✅ | ✅ (P6) | stdlib |
| BMP (24/32-bit uncompressed) | ✅ | ✅ | stdlib |
| PNG, JPEG, WebP, GIF (first frame) | ✅ | ✅ | Pillow, or the browser version |

## Limitations — and why

- **PNG/JPEG/WebP need Pillow on the CLI.** Python's standard library ships
  no image codecs at all: there is no PNG filter/DEFLATE pipeline, no JPEG
  DCT/Huffman codec, no WebP encoder. Writing correct, compatible codecs
  for those formats from scratch is a large, error-prone undertaking that
  would dwarf this tool, so imgshrink uses Pillow when available and tells
  you clearly when it is not (`pip install Pillow`, or use the browser
  version, where the browser itself provides the codecs). Set
  `IMGSHRINK_NO_PILLOW=1` to force the stdlib-only path.
- **PPM and BMP are uncompressed**, so "shrinking" them means resizing
  and/or dropping bit depth — there is no entropy coding to squeeze.
  Convert to WebP/JPEG for dramatic size reductions on photos.
- PPM has no alpha channel; converting to PPM drops transparency. JPEG
  output composites transparency onto white.
- Animated GIF/WebP: only the first frame is processed.
- A 32-bit BMP whose alpha byte is 0 for every pixel is treated as fully
  opaque (many writers leave that byte unused); genuinely transparent
  BMPs with any non-zero alpha keep their transparency.
- Output is capped at 100 megapixels as a safety limit against
  accidental huge allocations from `--scale`.
- Exit codes: `0` when nothing failed (skips are fine), `1` when any
  file failed, `2` for usage errors such as a missing input.
- Bilinear resizing is point-sampled; for very large downscales of photos,
  the browser version (high-quality canvas smoothing) or Pillow-based
  tools may look slightly better.
- Pure-Python pixel loops are fine for typical batches but slower than
  native tools on huge images.

## Library use

```python
from imgshrink import parse_ppm, resize, write_bmp

image = parse_ppm(open("in.ppm", "rb").read())
small = resize(image, 320, 240, method="bilinear")
open("out.bmp", "wb").write(write_bmp(small, bit_depth=24))
```

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Tests generate real PPM/BMP samples (including a hand-built BMP with row
padding), verify parsing, both resize methods, format conversion, recursive
batch CLI runs, `--dry-run`, the clear error when PNG is requested without
Pillow, and — when Pillow is installed — real PNG→JPEG and PPM→WebP
conversion.

## License

MIT © manwcismo. See [LICENSE](LICENSE).
