#!/usr/bin/env python3
"""Unit tests for scripts/sync.py and ICO/manifest generation."""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sync

ROOT = Path(__file__).resolve().parent.parent
DUMMY_SHA = "a" * 40
OTHER_SHA = "b" * 40


def make_tarball(files: dict[str, bytes], prefix: str = "alloy-brand-test") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel, data in files.items():
            info = tarfile.TarInfo(name=f"{prefix}/{rel}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class SyncTests(unittest.TestCase):
    def test_sync_and_check_from_source_dir(self) -> None:
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        mark_sha = manifest["files"]["icons/mark.svg"]["sha256"]
        icon_sha = manifest["files"]["icons/app-icon-512.png"]["sha256"]

        with tempfile.TemporaryDirectory() as tmp:
            consumer = Path(tmp)
            config_path = consumer / "brand.json"
            config_path.write_text(
                json.dumps(
                    {
                        "repo": "elster-works/alloy-brand",
                        "ref": DUMMY_SHA,
                        "files": {
                            "assets/logo.svg": {"source": "icons/mark.svg", "sha256": mark_sha},
                            "assets/icon.png": {"source": "icons/app-icon-512.png", "sha256": icon_sha},
                        },
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

            # Before sync, check fails because files are missing
            self.assertEqual(
                sync.main(["--config", str(config_path), "--check", "--source-dir", str(ROOT)]),
                1,
            )

            # Sync writes files
            self.assertEqual(
                sync.main(["--config", str(config_path), "--sync", "--source-dir", str(ROOT)]),
                0,
            )
            self.assertEqual(
                (consumer / "assets" / "logo.svg").read_bytes(),
                (ROOT / "icons" / "mark.svg").read_bytes(),
            )

            # Online (source-dir) and offline checks pass
            self.assertEqual(
                sync.main(["--config", str(config_path), "--check", "--source-dir", str(ROOT)]),
                0,
            )
            self.assertEqual(
                sync.main(["--config", str(config_path), "--check", "--offline"]),
                0,
            )

            # Action fast-path matches when action_ref == ref
            self.assertEqual(
                sync.main(
                    [
                        "--config",
                        str(config_path),
                        "--check",
                        "--action-dir",
                        str(ROOT),
                        "--action-ref",
                        DUMMY_SHA,
                    ]
                ),
                0,
            )

            # Drift fails check
            (consumer / "assets" / "logo.svg").write_text("<svg/>", encoding="utf-8")
            self.assertEqual(
                sync.main(["--config", str(config_path), "--check", "--offline"]),
                1,
            )

    def test_tarball_fetch_and_action_ref_fallback(self) -> None:
        asset_bytes = b"<svg>v2</svg>\n"
        asset_sha = hashlib.sha256(asset_bytes).hexdigest()
        manifest_bytes = json.dumps(
            {"schema": 1, "files": {"icons/mark.svg": {"bytes": len(asset_bytes), "sha256": asset_sha}}}
        ).encode("utf-8")
        tarball = make_tarball({"manifest.json": manifest_bytes, "icons/mark.svg": asset_bytes})

        with tempfile.TemporaryDirectory() as tmp:
            consumer = Path(tmp)
            (consumer / "assets").mkdir()
            (consumer / "assets" / "logo.svg").write_bytes(asset_bytes)
            config_path = consumer / "brand.json"
            config_path.write_text(
                json.dumps(
                    {
                        "repo": "elster-works/alloy-brand",
                        "ref": OTHER_SHA,
                        "files": {
                            "assets/logo.svg": {"source": "icons/mark.svg", "sha256": asset_sha}
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            # When action_ref != brand.json.ref, must fall back to tarball fetch (not action_dir)
            with mock.patch.object(sync, "http_get", return_value=tarball) as mock_get:
                rc = sync.main(
                    [
                        "--config",
                        str(config_path),
                        "--check",
                        "--action-dir",
                        str(ROOT),
                        "--action-ref",
                        DUMMY_SHA,
                    ]
                )
                self.assertEqual(rc, 0)
                mock_get.assert_called_once_with(
                    f"https://codeload.github.com/elster-works/alloy-brand/tar.gz/{OTHER_SHA}"
                )

    def test_path_traversal_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "brand.json"
            config_path.write_text(
                json.dumps(
                    {
                        "repo": "elster-works/alloy-brand",
                        "ref": DUMMY_SHA,
                        "files": {
                            "../escape.svg": {"source": "icons/mark.svg", "sha256": "0" * 64}
                        },
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(sync.main(["--config", str(config_path), "--check", "--offline"]), 1)

    def test_generated_ico_structure(self) -> None:
        ico = (ROOT / "icons" / "app-icon.ico").read_bytes()
        reserved, kind, count = struct.unpack("<HHH", ico[:6])
        self.assertEqual((reserved, kind, count), (0, 1, 7))
        expected_sizes = [16, 24, 32, 48, 64, 128, 0]
        for idx, want_dim in enumerate(expected_sizes):
            base = 6 + idx * 16
            w, h, _cc, _res, planes, bpp, size, offset = struct.unpack("<BBBBHHII", ico[base : base + 16])
            self.assertEqual((w, h, planes, bpp), (want_dim, want_dim, 1, 32))
            chunk = ico[offset : offset + size]
            if want_dim == 0:
                self.assertTrue(chunk.startswith(b"\x89PNG\r\n\x1a\n"))
            else:
                bi_size, bi_w, bi_h, bi_planes, bi_bpp, bi_comp = struct.unpack("<IIIHHI", chunk[:20])
                self.assertEqual((bi_size, bi_w, bi_h, bi_planes, bi_bpp, bi_comp), (40, want_dim, want_dim * 2, 1, 32, 0))

    def test_mark_svg_rune_compatible(self) -> None:
        mark_svg = (ROOT / "icons" / "mark.svg").read_text(encoding="utf-8")
        red = json.loads((ROOT / "tokens" / "palette.json").read_text(encoding="utf-8"))["dark"]["red"]
        back = json.loads((ROOT / "tokens" / "mark.json").read_text(encoding="utf-8"))["backColor"]
        self.assertEqual(re.findall(r'(?:fill|stroke)="([^"]*)"', mark_svg), [back, "currentColor", red])
        for forbidden in ("stop-color", "<style", "var("):
            self.assertNotIn(forbidden, mark_svg)


if __name__ == "__main__":
    unittest.main()
