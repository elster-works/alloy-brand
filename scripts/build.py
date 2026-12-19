#!/usr/bin/env python3
"""Generate reusable Alloy icons, artwork, and manifest.json from tokens/."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
APPLE_TOUCH_SIZE = 180


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def render_svg_png(resvg_bin: str, svg_text: str, width: int, height: int | None = None) -> bytes:
    with tempfile.TemporaryDirectory(prefix="alloy-brand-render-") as tmp:
        tmp_path = Path(tmp)
        svg_file = tmp_path / "input.svg"
        png_file = tmp_path / "output.png"
        svg_file.write_text(svg_text, encoding="utf-8")
        cmd = [resvg_bin, "--width", str(width)]
        if height is not None:
            cmd.extend(["--height", str(height)])
        cmd.extend([str(svg_file), str(png_file)])
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return png_file.read_bytes()


def paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_rgba(png_data: bytes) -> tuple[int, int, bytes]:
    """Decode an 8-bit non-interlaced PNG into raw straight-alpha RGBA bytes."""
    if not png_data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG signature")

    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    idat_parts: list[bytes] = []

    while pos < len(png_data):
        length = struct.unpack(">I", png_data[pos : pos + 4])[0]
        chunk_type = png_data[pos + 4 : pos + 8]
        chunk_data = png_data[pos + 8 : pos + 8 + length]
        pos += 12 + length

        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            if comp != 0 or filt != 0 or interlace != 0:
                raise ValueError("Unsupported PNG compression/filter/interlace mode")
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk_data)
        elif chunk_type == b"IEND":
            break

    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"Expected 8-bit RGB/RGBA PNG, got depth={bit_depth}, type={color_type}")

    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    raw = zlib.decompress(b"".join(idat_parts))
    if len(raw) != height * (1 + stride):
        raise ValueError("Unexpected decompressed PNG size")

    recon = bytearray(height * stride)
    for y in range(height):
        src_row = y * (1 + stride)
        ftype = raw[src_row]
        row_in = raw[src_row + 1 : src_row + 1 + stride]
        dst_row = y * stride

        for x in range(stride):
            a = recon[dst_row + x - bpp] if x >= bpp else 0
            b = recon[dst_row - stride + x] if y > 0 else 0
            c = recon[dst_row - stride + x - bpp] if (x >= bpp and y > 0) else 0
            val = row_in[x]
            if ftype == 0:
                out = val
            elif ftype == 1:
                out = (val + a) & 0xFF
            elif ftype == 2:
                out = (val + b) & 0xFF
            elif ftype == 3:
                out = (val + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                out = (val + paeth_predictor(a, b, c)) & 0xFF
            else:
                raise ValueError(f"Unknown PNG filter type {ftype}")
            recon[dst_row + x] = out

    if color_type == 6:
        return width, height, bytes(recon)

    rgba = bytearray(width * height * 4)
    for i in range(width * height):
        rgba[i * 4 : i * 4 + 3] = recon[i * 3 : i * 3 + 3]
        rgba[i * 4 + 3] = 255
    return width, height, bytes(rgba)


def encode_ico_dib(width: int, height: int, rgba: bytes) -> bytes:
    """Encode 32-bit BGRA uncompressed BMP/DIB + 1-bpp AND mask for an ICO entry."""
    xor_mask = bytearray(width * height * 4)
    and_row_bytes = ((width + 31) // 32) * 4
    and_mask = bytearray(and_row_bytes * height)

    for y in range(height):
        src_y = height - 1 - y
        dst_row_off = y * width * 4
        src_row_off = src_y * width * 4
        and_row_off = y * and_row_bytes
        for x in range(width):
            sp = src_row_off + x * 4
            dp = dst_row_off + x * 4
            r, g, b, a = rgba[sp], rgba[sp + 1], rgba[sp + 2], rgba[sp + 3]
            xor_mask[dp] = b
            xor_mask[dp + 1] = g
            xor_mask[dp + 2] = r
            xor_mask[dp + 3] = a
            if a == 0:
                and_mask[and_row_off + (x >> 3)] |= 0x80 >> (x & 7)

    header = struct.pack(
        "<IIIHHIIIIII",
        40,  # biSize
        width,
        height * 2,  # biHeight includes XOR + AND masks
        1,  # biPlanes
        32,  # biBitCount
        0,  # biCompression = BI_RGB
        len(xor_mask),  # biSizeImage
        0,
        0,
        0,
        0,
    )
    return header + bytes(xor_mask) + bytes(and_mask)


def build_ico(frames: list[tuple[int, bytes]]) -> bytes:
    """Pack ICO with 32-bit BGRA DIB for sizes < 256 and raw RGBA PNG for 256."""
    payloads: list[tuple[int, bytes]] = []
    for size, png_data in frames:
        if size >= 256:
            payloads.append((size, png_data))
        else:
            w, h, rgba = decode_png_rgba(png_data)
            if w != size or h != size:
                raise ValueError(f"Expected {size}x{size} PNG, got {w}x{h}")
            payloads.append((size, encode_ico_dib(w, h, rgba)))

    header = struct.pack("<HHH", 0, 1, len(payloads))
    offset = 6 + 16 * len(payloads)
    entries = bytearray()
    body = bytearray()

    for size, data in payloads:
        dim = 0 if size >= 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(data),
                offset,
            )
        )
        body.extend(data)
        offset += len(data)

    return header + bytes(entries) + bytes(body)


def mark_paths_xml(mark: dict, indent: str = "  ") -> str:
    return "\n".join(f'{indent}<path d="{d}"/>' for d in mark["paths"])


def build_mark_svg(mark: dict, stroke: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{mark["viewBox"]}" '
        f'fill="none" stroke="{stroke}" stroke-width="{mark["strokeWidth"]}" '
        f'stroke-linecap="{mark["strokeLinecap"]}" stroke-linejoin="{mark["strokeLinejoin"]}">\n'
        f"{mark_paths_xml(mark)}\n"
        f"</svg>\n"
    )


def build_app_icon_svg(mark: dict, palette: dict, rounded: bool = True) -> str:
    rx_attr = ' rx="112"' if rounded else ""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">\n'
        f'  <rect width="512" height="512"{rx_attr} fill="{palette["backdrop"]}"/>\n'
        f'  <g transform="translate(256 256) scale(1.75) translate(-126 -128)" '
        f'fill="none" stroke="{palette["dark"]["accent"]}" stroke-width="{mark["strokeWidth"]}" '
        f'stroke-linecap="{mark["strokeLinecap"]}" stroke-linejoin="{mark["strokeLinejoin"]}">\n'
        f"{mark_paths_xml(mark, indent='    ')}\n"
        "  </g>\n"
        "</svg>\n"
    )


def build_wordmark_svg(mark: dict, wordmark: dict, palette: dict, mode: str) -> str:
    """Build horizontal mark + Mona Sans wordmark lockup (adaptive, dark, or light)."""
    paths = mark_paths_xml(mark, indent="    ")
    if mode == "adaptive":
        style = (
            "  <style>\n"
            f'    .word {{ fill: {palette["light"]["text"]}; }}\n'
            f'    .mark {{ stroke: {palette["light"]["accent"]}; }}\n'
            "    @media (prefers-color-scheme: dark) {\n"
            f'      .word {{ fill: {palette["dark"]["text"]}; }}\n'
            f'      .mark {{ stroke: {palette["dark"]["accent"]}; }}\n'
            "    }\n"
            "  </style>\n"
        )
        mark_attr = 'class="mark"'
        word_attr = 'class="word"'
    elif mode == "dark":
        style = ""
        mark_attr = f'stroke="{palette["dark"]["accent"]}"'
        word_attr = f'fill="{palette["dark"]["text"]}"'
    elif mode == "light":
        style = ""
        mark_attr = f'stroke="{palette["light"]["accent"]}"'
        word_attr = f'fill="{palette["light"]["text"]}"'
    else:
        raise ValueError(f"Unknown wordmark mode: {mode}")

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="212" height="72" viewBox="0 0 212 72" '
        'role="img" aria-label="Alloy">\n'
        f"{style}"
        f'  <svg {mark_attr} x="0" y="0" width="72" height="72" viewBox="{mark["viewBox"]}" '
        f'fill="none" stroke-width="{mark["strokeWidth"]}" '
        f'stroke-linecap="{mark["strokeLinecap"]}" stroke-linejoin="{mark["strokeLinejoin"]}">\n'
        f"{paths}\n"
        "  </svg>\n"
        f'  <g {word_attr} transform="translate(76 50) scale(0.05184)">\n'
        f'    <path d="{wordmark["path"]}"/>\n'
        "  </g>\n"
        "</svg>\n"
    )


def build_overview_svg(mark: dict, wordmark: dict, palette: dict) -> str:
    """Build a dark/light brand overview banner for README.md."""
    paths = mark_paths_xml(mark, indent="        ")
    swatches = [
        ("BACKDROP", palette["backdrop"], palette["dark"]["text"]),
        ("DARK ACCENT", palette["dark"]["accent"], palette["backdrop"]),
        ("LIGHT ACCENT", palette["light"]["accent"], palette["dark"]["text"]),
        ("DARK TEXT", palette["dark"]["text"], palette["backdrop"]),
        ("LIGHT TEXT", palette["light"]["text"], palette["dark"]["text"]),
    ]
    swatch_w = 240
    swatch_xml = []
    for idx, (label, hex_color, ink) in enumerate(swatches):
        x = idx * swatch_w
        swatch_xml.append(
            f'  <rect x="{x}" y="320" width="{swatch_w}" height="100" fill="{hex_color}"/>\n'
            f'  <text x="{x + 20}" y="362" fill="{ink}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" '
            f'font-size="13" font-weight="600" letter-spacing="0.06em">{label}</text>\n'
            f'  <text x="{x + 20}" y="388" fill="{ink}" opacity="0.82" '
            f'font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="14">{hex_color.upper()}</text>'
        )

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="420" viewBox="0 0 1200 420" '
        'role="img" aria-label="Alloy brand overview">\n'
        f'  <rect width="600" height="320" fill="{palette["dark"]["surface"]}"/>\n'
        f'  <rect x="600" width="600" height="320" fill="{palette["light"]["surface"]}"/>\n'
        '  <line x1="600" y1="320" x2="1200" y2="320" stroke="#0b0a0f" stroke-opacity="0.08" stroke-width="1"/>\n'
        '  <g transform="translate(88 92) scale(2)">\n'
        f'    <svg x="0" y="0" width="72" height="72" viewBox="{mark["viewBox"]}" '
        f'fill="none" stroke="{palette["dark"]["accent"]}" stroke-width="{mark["strokeWidth"]}" '
        f'stroke-linecap="{mark["strokeLinecap"]}" stroke-linejoin="{mark["strokeLinejoin"]}">\n'
        f"{paths}\n"
        "    </svg>\n"
        f'    <g fill="{palette["dark"]["text"]}" transform="translate(76 50) scale(0.05184)">\n'
        f'      <path d="{wordmark["path"]}"/>\n'
        "    </g>\n"
        "  </g>\n"
        '  <g transform="translate(688 92) scale(2)">\n'
        f'    <svg x="0" y="0" width="72" height="72" viewBox="{mark["viewBox"]}" '
        f'fill="none" stroke="{palette["light"]["accent"]}" stroke-width="{mark["strokeWidth"]}" '
        f'stroke-linecap="{mark["strokeLinecap"]}" stroke-linejoin="{mark["strokeLinejoin"]}">\n'
        f"{paths}\n"
        "    </svg>\n"
        f'    <g fill="{palette["light"]["text"]}" transform="translate(76 50) scale(0.05184)">\n'
        f'      <path d="{wordmark["path"]}"/>\n'
        "    </g>\n"
        "  </g>\n"
        + "\n".join(swatch_xml)
        + "\n</svg>\n"
    )


def generate_all(root: Path, resvg_bin: str) -> dict[str, bytes]:
    palette = load_json(root / "tokens" / "palette.json")
    mark = load_json(root / "tokens" / "mark.json")
    wordmark = load_json(root / "tokens" / "wordmark.json")

    outputs: dict[str, bytes] = {}

    # Marks
    outputs["icons/mark.svg"] = build_mark_svg(mark, "currentColor").encode("utf-8")
    outputs["icons/mark-on-dark.svg"] = build_mark_svg(mark, palette["dark"]["accent"]).encode("utf-8")
    outputs["icons/mark-on-light.svg"] = build_mark_svg(mark, palette["light"]["accent"]).encode("utf-8")

    # App icon SVG + multi-resolution PNGs
    app_icon_svg = build_app_icon_svg(mark, palette, rounded=True)
    outputs["icons/app-icon.svg"] = app_icon_svg.encode("utf-8")

    png_by_size: dict[int, bytes] = {}
    for size in APP_ICON_SIZES:
        png = render_svg_png(resvg_bin, app_icon_svg, size, size)
        png_by_size[size] = png
        outputs[f"icons/app-icon-{size}.png"] = png

    # Windows multi-resolution ICO
    outputs["icons/app-icon.ico"] = build_ico([(s, png_by_size[s]) for s in ICO_SIZES])

    # Apple touch icon (full-bleed square, no transparent corners)
    touch_svg = build_app_icon_svg(mark, palette, rounded=False)
    outputs["icons/apple-touch-icon.png"] = render_svg_png(
        resvg_bin, touch_svg, APPLE_TOUCH_SIZE, APPLE_TOUCH_SIZE
    )

    # Wordmarks & overview artwork
    wordmark_adaptive = build_wordmark_svg(mark, wordmark, palette, "adaptive")
    wordmark_dark = build_wordmark_svg(mark, wordmark, palette, "dark")
    wordmark_light = build_wordmark_svg(mark, wordmark, palette, "light")
    outputs["artwork/wordmark.svg"] = wordmark_adaptive.encode("utf-8")
    outputs["artwork/wordmark-on-dark.svg"] = wordmark_dark.encode("utf-8")
    outputs["artwork/wordmark-on-light.svg"] = wordmark_light.encode("utf-8")
    outputs["artwork/wordmark-on-dark.png"] = render_svg_png(resvg_bin, wordmark_dark, 1696, 576)
    outputs["artwork/wordmark-on-light.png"] = render_svg_png(resvg_bin, wordmark_light, 1696, 576)
    outputs["artwork/overview.svg"] = build_overview_svg(mark, wordmark, palette).encode("utf-8")

    # Manifest covers tokens/ plus all generated icons/ and artwork/
    manifest_files: dict[str, dict[str, int | str]] = {}
    for token_path in sorted((root / "tokens").glob("*.json")):
        rel = token_path.relative_to(root).as_posix()
        data = token_path.read_bytes()
        manifest_files[rel] = {"bytes": len(data), "sha256": sha256_bytes(data)}

    for rel, data in sorted(outputs.items()):
        manifest_files[rel] = {"bytes": len(data), "sha256": sha256_bytes(data)}

    manifest = {
        "schema": 1,
        "files": dict(sorted(manifest_files.items())),
    }
    outputs["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    return outputs


def verify_generated(root: Path, outputs: dict[str, bytes]) -> list[str]:
    problems: list[str] = []
    expected_dirs = ("icons", "artwork")
    expected_paths = set(outputs.keys())

    for rel, expected in sorted(outputs.items()):
        target = root / rel
        if not target.is_file():
            problems.append(f"missing: {rel}")
            continue
        actual = target.read_bytes()
        if actual != expected:
            problems.append(
                f"mismatch: {rel} (got {sha256_bytes(actual)[:12]}, expected {sha256_bytes(expected)[:12]})"
            )

    for folder in expected_dirs:
        dir_path = root / folder
        if not dir_path.is_dir():
            continue
        for existing in sorted(dir_path.rglob("*")):
            if existing.is_file():
                rel = existing.relative_to(root).as_posix()
                if rel not in expected_paths:
                    problems.append(f"unexpected file: {rel}")

    return problems


def write_generated(root: Path, outputs: dict[str, bytes]) -> None:
    for folder in ("icons", "artwork"):
        dir_path = root / folder
        if dir_path.exists():
            shutil.rmtree(dir_path)
    for rel, data in sorted(outputs.items()):
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or verify Alloy brand assets.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify checked-in generated files and manifest.json match tokens/ without modifying disk.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="Repository root directory.",
    )
    args = parser.parse_args()

    resvg_bin = shutil.which("resvg")
    if not resvg_bin:
        print("error: resvg not found on PATH (enter `nix develop` first)", file=sys.stderr)
        return 1

    root = args.root.resolve()
    outputs = generate_all(root, resvg_bin)

    if args.check:
        problems = verify_generated(root, outputs)
        if problems:
            print("Brand build check failed:", file=sys.stderr)
            for item in problems:
                print(f"  - {item}", file=sys.stderr)
            print("Run `python3 scripts/build.py` to regenerate.", file=sys.stderr)
            return 1
        print(f"OK: {len(outputs)} generated files and manifest.json are up to date.")
        return 0

    write_generated(root, outputs)
    print(f"Generated {len(outputs)} files (including manifest.json).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
