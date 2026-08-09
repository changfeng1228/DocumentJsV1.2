from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from pypdf import PdfReader


SCRIPTS = Path(__file__).resolve().parents[1]
ARCHIVE = SCRIPTS / "archive.py"
BUILD_PDF = SCRIPTS / "build_pdf.py"


def run_json(script: Path, *args: str, expect_ok: bool = True) -> dict:
    completed = subprocess.run(
        [sys.executable, str(script), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    line = completed.stdout.strip().splitlines()[-1]
    payload = json.loads(line)
    if expect_ok and (completed.returncode != 0 or not payload.get("ok")):
        raise AssertionError((completed.returncode, payload, completed.stderr))
    if not expect_ok and completed.returncode == 0:
        raise AssertionError((completed.returncode, payload, completed.stderr))
    return payload


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_image(path: Path, marker: int, size: tuple[int, int], *, dark: bool = False) -> None:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    if dark:
        draw.rectangle((30, 40, size[0] - 30, size[1] - 40), fill=(8, 12, 24))
        draw.ellipse((100, 120, 260, 280), fill=(60 + marker, 90, 160))
    else:
        draw.rectangle((50, 60, size[0] - 50, 100), fill=(20, 40 + marker, 90))
        for y in range(150, size[1] - 80, 60):
            draw.rectangle((70, y, size[0] - 100 - marker, y + 12), fill=(30, 30, 30))
    image.save(path)


class PdfFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        initialized = run_json(
            ARCHIVE,
            "init",
            "--root", self.root,
            "--title", "PDF Regression",
            "--url", "https://example.com/document",
        )
        self.archive = Path(initialized["archive"])
        self.sources = []
        specifications = [
            ((600, 840), False),
            ((720, 960), True),
            ((640, 900), False),
        ]
        for number, (size, dark) in enumerate(specifications, 1):
            source = self.root / f"source-{number}.png"
            make_image(source, number, size, dark=dark)
            run_json(ARCHIVE, "add", "--archive", self.archive, "--file", source)
            self.sources.append(source)
        run_json(ARCHIVE, "finalize", "--archive", self.archive)
        self.output = self.root / "document.pdf"

    def tearDown(self) -> None:
        self.temp.cleanup()


class PdfOutputTests(PdfFixture):
    def test_normal_pdf_contains_all_pages_and_images(self) -> None:
        result = run_json(
            BUILD_PDF,
            "--archive", self.archive,
            "--output", self.output,
        )
        self.assertEqual(3, result["page_count"])
        self.assertEqual(file_hash(self.output), result["sha256"])
        reader = PdfReader(str(self.output))
        self.assertEqual(3, len(reader.pages))
        self.assertFalse(reader.is_encrypted)
        self.assertEqual("PDF Regression", reader.metadata.title)
        self.assertEqual("DocumentJsV2.5", reader.metadata.author)
        for page in reader.pages:
            xobjects = page.get("/Resources", {}).get("/XObject", {})
            image_count = sum(
                1
                for reference in xobjects.values()
                if reference.get_object().get("/Subtype") == "/Image"
            )
            self.assertGreaterEqual(image_count, 1)

    def test_hash_mismatch_stops_before_publishing_pdf(self) -> None:
        registered = self.archive / "pages" / "page-0002.png"
        make_image(registered, 9, (720, 960), dark=False)
        failure = run_json(
            BUILD_PDF,
            "--archive", self.archive,
            "--output", self.output,
            expect_ok=False,
        )
        self.assertIn("hash mismatch", failure["error"])
        self.assertFalse(self.output.exists())

    def test_failed_replace_preserves_old_pdf_and_valid_retry_recovers(self) -> None:
        run_json(BUILD_PDF, "--archive", self.archive, "--output", self.output)
        original_pdf_hash = file_hash(self.output)
        registered = self.archive / "pages" / "page-0001.png"
        original_page = registered.read_bytes()
        make_image(registered, 8, (600, 840), dark=True)
        failure = run_json(
            BUILD_PDF,
            "--archive", self.archive,
            "--output", self.output,
            "--replace",
            expect_ok=False,
        )
        self.assertIn("hash mismatch", failure["error"])
        self.assertEqual(original_pdf_hash, file_hash(self.output))

        registered.write_bytes(original_page)
        replacement = self.root / "replacement.png"
        make_image(replacement, 12, (600, 840), dark=True)
        run_json(
            ARCHIVE,
            "replace",
            "--archive", self.archive,
            "--page", "1",
            "--file", replacement,
        )
        run_json(ARCHIVE, "finalize", "--archive", self.archive)
        stale_temporary = self.output.with_name(f".{self.output.name}.tmp")
        stale_temporary.write_bytes(b"interrupted")
        rebuilt = run_json(
            BUILD_PDF,
            "--archive", self.archive,
            "--output", self.output,
            "--replace",
        )
        self.assertNotEqual(original_pdf_hash, rebuilt["sha256"])
        self.assertFalse(stale_temporary.exists())
        self.assertEqual(3, len(PdfReader(str(self.output)).pages))


if __name__ == "__main__":
    unittest.main()
