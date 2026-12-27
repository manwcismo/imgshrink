"""Command-line interface: batch resize / convert / shrink images.

PPM and BMP are handled with the Python standard library alone. PNG, JPEG,
WebP and GIF need real codecs that the standard library does not ship, so
those go through Pillow when it is installed, and fail with a clear message
(never a fake success) when it is not.
"""

from __future__ import annotations

import argparse
import io
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from .image import Image, detect_format, parse_bmp, parse_ppm, resize, target_size, write_bmp, write_ppm

STDLIB_FORMATS = ("ppm", "bmp")
PILLOW_FORMATS = ("png", "jpeg", "webp", "gif")
ALL_FORMATS = STDLIB_FORMATS + PILLOW_FORMATS
EXTENSIONS = {"ppm": ".ppm", "bmp": ".bmp", "png": ".png", "jpeg": ".jpg", "webp": ".webp", "gif": ".gif"}

PILLOW_HINT = (
    "needs Pillow, which is not installed. Install it with "
    "'pip install Pillow' (or 'pip install imgshrink[pillow]'), "
    "or use the browser version in docs/index.html, which needs no install"
)


def pillow_available() -> bool:
    """True when Pillow can be imported. IMGSHRINK_NO_PILLOW=1 forces the
    standard-library-only path (used by the tests, handy for debugging)."""
    if os.environ.get("IMGSHRINK_NO_PILLOW") == "1":
        return False
    try:
        import PIL.Image  # noqa: F401
    except ImportError:
        return False
    return True


@dataclass
class Result:
    status: str  # "ok" | "planned" | "skipped" | "failed"
    source: Path
    output: Path | None = None
    reason: str = ""
    in_bytes: int = 0
    out_bytes: int | None = None
    in_size: tuple[int, int] | None = None
    out_size: tuple[int, int] | None = None


@dataclass
class Options:
    output_dir: Path
    fmt: str | None = None
    max_width: int | None = None
    max_height: int | None = None
    scale: float | None = None
    quality: int | None = None
    method: str = "bilinear"
    dry_run: bool = False


def _load(path: Path, data: bytes, fmt: str) -> Image:
    if fmt == "ppm":
        return parse_ppm(data)
    if fmt == "bmp":
        return parse_bmp(data)
    if not pillow_available():
        raise RuntimeError(f"{fmt.upper()} input {PILLOW_HINT}")
    from PIL import Image as PILImage

    with PILImage.open(io.BytesIO(data)) as im:
        im.seek(0)  # first frame only for animated GIF/WebP
        rgba = im.convert("RGBA")
        return Image(rgba.width, rgba.height, rgba.tobytes())


def _encode(image: Image, fmt: str, quality: int | None) -> bytes:
    if fmt == "ppm":
        return write_ppm(image)
    if fmt == "bmp":
        # "Compression" for an uncompressed format = bit-depth choice:
        # a low quality drops the alpha channel (32 -> 24 bit, 25% smaller).
        if quality is not None and quality < 60:
            bit_depth = 24
        elif image.has_alpha():
            bit_depth = 32
        else:
            bit_depth = 24
        return write_bmp(image, bit_depth)
    if not pillow_available():
        raise RuntimeError(f"{fmt.upper()} output {PILLOW_HINT}")
    from PIL import Image as PILImage

    im = PILImage.frombytes("RGBA", (image.width, image.height), image.pixels)
    buf = io.BytesIO()
    if fmt == "jpeg":
        background = PILImage.new("RGB", im.size, (255, 255, 255))
        background.paste(im, mask=im.split()[3])
        background.save(buf, "JPEG", quality=quality if quality is not None else 85)
    elif fmt == "webp":
        im.save(buf, "WEBP", quality=quality if quality is not None else 85)
    elif fmt == "png":
        im.save(buf, "PNG", optimize=True)
    elif fmt == "gif":
        im.convert("P", palette=PILImage.Palette.ADAPTIVE).save(buf, "GIF")
    else:  # pragma: no cover - argparse restricts choices
        raise ValueError(f"unsupported output format {fmt!r}")
    return buf.getvalue()


def process_file(source: Path, output: Path, options: Options, explicit: bool = False) -> Result:
    try:
        data = source.read_bytes()
    except OSError as exc:
        return Result("failed", source, reason=str(exc))
    in_bytes = len(data)
    fmt = detect_format(data)
    if fmt is None:
        status = "failed" if explicit else "skipped"
        return Result(status, source, reason="unrecognized file header (not a supported image)",
                      in_bytes=in_bytes)

    out_fmt = options.fmt or fmt
    try:
        image = _load(source, data, fmt)
        new_w, new_h = target_size(
            image.width, image.height, options.max_width, options.max_height, options.scale
        )
        if options.dry_run:
            # Still verify the output codec exists, so a dry run never
            # promises something the real run cannot do.
            if out_fmt in PILLOW_FORMATS and not pillow_available():
                raise RuntimeError(f"{out_fmt.upper()} output {PILLOW_HINT}")
            return Result("planned", source, output, in_bytes=in_bytes,
                          in_size=(image.width, image.height), out_size=(new_w, new_h))
        resized = resize(image, new_w, new_h, options.method)
        encoded = _encode(resized, out_fmt, options.quality)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(encoded)
        return Result("ok", source, output, in_bytes=in_bytes, out_bytes=len(encoded),
                      in_size=(image.width, image.height), out_size=(new_w, new_h))
    except (ValueError, RuntimeError, OSError, MemoryError, OverflowError) as exc:
        return Result("failed", source, reason=str(exc), in_bytes=in_bytes)


def collect_inputs(root: Path, recursive: bool, output_dir: Path) -> list[tuple[Path, Path]]:
    """Return (source, relative_path) pairs, excluding the output tree."""
    out_resolved = output_dir.resolve()
    pairs: list[tuple[Path, Path]] = []
    candidates = root.rglob("*") if recursive else root.glob("*")
    for path in sorted(candidates):
        if not path.is_file():
            continue
        if out_resolved in path.resolve().parents:
            continue
        pairs.append((path, path.relative_to(root)))
    return pairs


def _output_path(options: Options, source: Path, relative: Path, fmt: str | None) -> Path:
    # Extension is decided after sniffing when fmt is None; use a placeholder
    # suffix here and fix it up in run() once the real format is known.
    ext = EXTENSIONS[fmt] if fmt else source.suffix or ".img"
    out = options.output_dir / relative.with_suffix(ext)
    if out.resolve() == source.resolve():
        out = out.with_name(out.stem + "_shrunk" + out.suffix)
    return out


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="imgshrink",
        description="Batch resize, convert and shrink images. "
                    "PPM/BMP work with the standard library alone; "
                    "PNG/JPEG/WebP/GIF need the optional Pillow package.",
    )
    parser.add_argument("input", help="input image file or directory")
    parser.add_argument("-o", "--output", help="output directory (default: <input>_shrunk, "
                                               "or ./imgshrink-output for a single file)")
    parser.add_argument("--format", choices=[*ALL_FORMATS, "jpg"],
                        help="output format (default: keep each file's format)")
    parser.add_argument("--max-width", type=int, help="shrink to at most this width (never upscales)")
    parser.add_argument("--max-height", type=int, help="shrink to at most this height (never upscales)")
    parser.add_argument("--scale", type=float, help="scale factor, e.g. 0.5 for half size")
    parser.add_argument("--quality", type=int,
                        help="1-100; JPEG/WebP quality via Pillow. For BMP, below 60 drops "
                             "the alpha channel (32->24 bit)")
    parser.add_argument("--method", choices=["nearest", "bilinear"], default="bilinear",
                        help="resize method (default: bilinear)")
    parser.add_argument("--recursive", action="store_true", help="recurse into subdirectories")
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would happen without writing files")
    args = parser.parse_args(argv)

    if args.quality is not None and not 1 <= args.quality <= 100:
        parser.error("--quality must be between 1 and 100")
    if args.scale is not None and (not math.isfinite(args.scale) or args.scale <= 0):
        parser.error("--scale must be a positive finite number")
    for name in ("max_width", "max_height"):
        value = getattr(args, name)
        if value is not None and value <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")

    source_root = Path(args.input)
    if not source_root.exists():
        print(f"error: input does not exist: {source_root}", file=sys.stderr)
        return 2
    fmt = "jpeg" if args.format == "jpg" else args.format

    if args.output:
        output_dir = Path(args.output)
    elif source_root.is_dir():
        output_dir = source_root.parent / (source_root.name + "_shrunk")
    else:
        output_dir = Path("imgshrink-output")
    if source_root.is_dir():
        out_resolved = output_dir.resolve()
        root_resolved = source_root.resolve()
        if out_resolved == root_resolved or out_resolved in root_resolved.parents:
            print(
                "error: output directory must not be the input directory "
                "or one of its parents (every input would be excluded "
                "to avoid re-scanning outputs); pick a separate folder",
                file=sys.stderr,
            )
            return 2
    options = Options(output_dir=output_dir, fmt=fmt, max_width=args.max_width,
                      max_height=args.max_height, scale=args.scale, quality=args.quality,
                      method=args.method, dry_run=args.dry_run)

    if source_root.is_dir():
        jobs = collect_inputs(source_root, args.recursive, output_dir)
        explicit = False
    else:
        jobs = [(source_root, Path(source_root.name))]
        explicit = True
    if not jobs:
        print(f"No files found in {source_root}" + ("" if args.recursive else " (try --recursive)"))
        return 0

    results: list[Result] = []
    claimed: dict[str, Path] = {}  # output path (case-folded) -> first source
    for source, relative in jobs:
        # Sniff first so the output extension matches the real format when
        # --format is not given.
        effective_fmt = fmt
        if effective_fmt is None:
            try:
                effective_fmt = detect_format(source.read_bytes()[:16])
            except OSError:
                effective_fmt = None
        output = _output_path(options, source, relative, effective_fmt)
        # Two inputs can map to one output (a.ppm + a.bmp -> a.png).
        # Never let the second silently overwrite the first: report it
        # as failed and leave the earlier output intact.
        key = str(output.resolve()).lower()
        if effective_fmt is not None and key in claimed:
            try:
                in_bytes = source.stat().st_size
            except OSError:
                in_bytes = 0
            results.append(Result(
                "failed", source, output,
                reason=(f"output {output} would overwrite the result for "
                        f"{claimed[key]}; rename one input or convert "
                        "them separately"),
                in_bytes=in_bytes,
            ))
            continue
        result = process_file(source, output, options, explicit=explicit)
        if result.status in ("ok", "planned"):
            claimed[key] = source
        results.append(result)

    total_in = total_out = 0
    counts = {"ok": 0, "planned": 0, "skipped": 0, "failed": 0}
    for r in results:
        counts[r.status] += 1
        if r.status in ("ok", "planned"):
            total_in += r.in_bytes
            dims = f"{r.in_size[0]}x{r.in_size[1]} -> {r.out_size[0]}x{r.out_size[1]}"
            if r.status == "ok":
                total_out += r.out_bytes or 0
                pct = (1 - (r.out_bytes or 0) / r.in_bytes) * 100 if r.in_bytes else 0.0
                print(f"OK      {r.source} -> {r.output}  {dims}  "
                      f"{r.in_bytes} -> {r.out_bytes} bytes ({pct:+.1f}% saved)")
            else:
                print(f"PLAN    {r.source} -> {r.output}  {dims}  {r.in_bytes} bytes")
        elif r.status == "skipped":
            print(f"SKIP    {r.source}  ({r.reason})")
        else:
            print(f"FAIL    {r.source}  ({r.reason})")

    if args.dry_run:
        print(f"Dry run: {counts['planned']} planned, {counts['skipped']} skipped, "
              f"{counts['failed']} failed. No files written.")
    else:
        saved = (1 - total_out / total_in) * 100 if total_in else 0.0
        print(f"Done: {counts['ok']} succeeded, {counts['skipped']} skipped, "
              f"{counts['failed']} failed. Total {total_in} -> {total_out} bytes "
              f"({saved:+.1f}% saved).")
    return 1 if counts["failed"] else 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
