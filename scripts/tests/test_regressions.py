from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import kdocs_adapter as kdocs  # noqa: E402


ARCHIVE = SCRIPTS / "archive.py"
ADAPTER = SCRIPTS / "kdocs_adapter.py"
HIGH_BOUNDS = (1335, 335, 2388, 3375)
LOW_BOUNDS = (668, 132, 1194, 1688)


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


def make_page(path: Path, marker: int, *, dark_image: bool = False, crop_fail: bool = False) -> None:
    image = Image.new("RGB", (1200, 1400), (70, 74, 80))
    draw = ImageDraw.Draw(image)
    if crop_fail:
        draw.rectangle((200, 200, 1000, 1200), fill=(20, 20, 25))
        image.save(path)
        return
    draw.rectangle((180, 80, 979, 1279), fill="white")
    if dark_image:
        draw.rectangle((220, 190, 939, 1120), fill=(10, 14, 25))
        draw.ellipse((430, 430, 730, 730), fill=(70 + marker, 80, 120))
    else:
        for y in range(180, 1050, 75):
            draw.rectangle((250, y, 820 - marker * 3, y + 18), fill=(20, 20, 20))
        draw.rectangle((250, 1110, 350 + marker * 20, 1160), fill=(40, 80, 150))
    image.save(path)


def make_geometry_page(
    path: Path,
    marker: int,
    *,
    bounds: tuple[int, int, int, int] = HIGH_BOUNDS,
    raw_size: tuple[int, int] = (5100, 3900),
    dark_image: bool = False,
) -> None:
    left, top, width, height = bounds
    image = Image.new("RGB", raw_size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((left, top, left + width - 1, top + height - 1), outline=(215, 215, 215), width=max(2, width // 500))
    line_height = max(10, height // 70)
    if dark_image:
        draw.rectangle(
            (left + width // 12, top + height // 3, left + width * 11 // 12, top + height * 5 // 6),
            fill=(5, 9, 20),
        )
        draw.ellipse(
            (left + width // 3, top + height // 2, left + width * 2 // 3, top + height * 4 // 5),
            fill=(35 + marker * 4, 65, 115),
        )
    else:
        for offset in range(height // 10, height * 8 // 10, height // 14):
            draw.rectangle(
                (left + width // 10, top + offset, left + width * 8 // 10 - marker * 5, top + offset + line_height),
                fill=(15, 15, 15),
            )
    draw.rectangle(
        (left + width // 10, top + height * 9 // 10, left + width // 4 + marker * 20, top + height * 9 // 10 + line_height),
        fill=(30, 70, 145),
    )
    image.save(path)


class ArchiveFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        init = run_json(
            ARCHIVE,
            "init",
            "--root", self.root,
            "--title", "Regression",
            "--url", "https://www.kdocs.cn/l/example",
        )
        self.archive = Path(init["archive"])
        self.raw1 = self.root / "raw1.png"
        self.raw2 = self.root / "raw2.png"
        self.raw3 = self.root / "raw3.png"
        make_page(self.raw1, 1)
        make_page(self.raw2, 2)
        make_page(self.raw3, 3, dark_image=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def preflight(self, total: int = 3) -> dict:
        return run_json(
            ADAPTER,
            "preflight",
            "--archive", self.archive,
            "--total-pages", total,
            "--representative-page", 3,
            "--sample", f"1:1:{self.raw1}",
            "--sample", f"2:2:{self.raw2}",
            "--sample", f"3:3:{self.raw3}",
            "--confirm-page-match",
            "--confirm-crop-complete",
        )

    def process(
        self,
        raw: Path,
        expected: int,
        observed: int,
        previous: int | None = None,
        *,
        capture_bounds: tuple[int, int, int, int] | None = None,
        ok=True,
    ) -> dict:
        args = [
            "process",
            "--archive", self.archive,
            "--raw", raw,
            "--expected-page", str(expected),
            "--observed-page", str(observed),
        ]
        if previous is not None:
            args.extend(["--previous-page", str(previous)])
        if capture_bounds is not None:
            args.extend(["--capture-bounds", ",".join(map(str, capture_bounds))])
        return run_json(ADAPTER, *args, expect_ok=ok)

    def high_fidelity_preflight(
        self,
        raws: tuple[Path, Path, Path],
        *,
        bounds: tuple[int, int, int, int] = HIGH_BOUNDS,
        min_width: int = 2200,
        min_height: int = 3000,
    ) -> dict:
        return run_json(
            ADAPTER,
            "preflight",
            "--archive", self.archive,
            "--total-pages", "3",
            "--representative-page", "3",
            "--sample", f"1:1:{raws[0]}",
            "--sample", f"2:2:{raws[1]}",
            "--sample", f"3:3:{raws[2]}",
            "--sample-bounds", f"1:{','.join(map(str, bounds))}",
            "--sample-bounds", f"2:{','.join(map(str, bounds))}",
            "--sample-bounds", f"3:{','.join(map(str, bounds))}",
            "--min-page-width", str(min_width),
            "--min-page-height", str(min_height),
            "--confirm-page-match",
            "--confirm-crop-complete",
        )


class KDocsRegressionTests(ArchiveFixture):
    def test_preflight_normal_text_and_large_dark_image(self) -> None:
        report = self.preflight()
        self.assertTrue(report["passed"])
        self.assertEqual(3, len({sample["sha256"] for sample in report["samples"]}))
        dark = next(sample for sample in report["samples"] if sample["page"] == 3)
        self.assertEqual("detected-95th-percentile", dark["crop_method"])

    def test_preflight_duplicate_invalidates_previous_pass(self) -> None:
        self.preflight()
        failure = run_json(
            ADAPTER,
            "preflight",
            "--archive", self.archive,
            "--total-pages", "3",
            "--representative-page", "3",
            "--sample", f"1:1:{self.raw1}",
            "--sample", f"2:2:{self.raw1}",
            "--sample", f"3:3:{self.raw3}",
            "--confirm-page-match",
            "--confirm-crop-complete",
            expect_ok=False,
        )
        self.assertEqual("DuplicateCaptureError", failure["error_type"])
        self.assertFalse((self.archive / kdocs.PREFLIGHT_NAME).exists())

    def test_delayed_page_switch_uses_polling(self) -> None:
        statuses = iter(["页面 : 1/3", "页面 : 1/3", "loading", "页面 : 2/3", "页面 : 2/3"])
        now = [0.0]

        def clock() -> float:
            return now[0]

        def sleep(seconds: float) -> None:
            now[0] += seconds

        result = kdocs.wait_for_page(
            lambda: next(statuses),
            2,
            1,
            timeout_seconds=5,
            poll_seconds=0.25,
            clock=clock,
            sleep=sleep,
        )
        self.assertEqual((2, 3), result)

    def test_unchanged_or_wrong_page_is_never_saved(self) -> None:
        self.preflight()
        self.process(self.raw1, 1, 1)
        failure = self.process(self.raw2, 2, 1, 1, ok=False)
        self.assertIn("reports page 1", failure["error"])
        status = run_json(ARCHIVE, "status", "--archive", self.archive)
        self.assertEqual(1, status["page_count"])

    def test_sequential_page_requires_previous_page_guard(self) -> None:
        self.preflight()
        self.process(self.raw1, 1, 1)
        failure = self.process(self.raw2, 2, 2, ok=False)
        self.assertIn("requires --previous-page", failure["error"])
        self.assertEqual(1, run_json(ARCHIVE, "status", "--archive", self.archive)["page_count"])

    def test_duplicate_capture_stops_immediately(self) -> None:
        self.preflight()
        self.process(self.raw1, 1, 1)
        failure = self.process(self.raw1, 2, 2, 1, ok=False)
        self.assertEqual("DuplicateCaptureError", failure["error_type"])
        status = run_json(ARCHIVE, "status", "--archive", self.archive)
        self.assertEqual(1, status["page_count"])
        self.assertTrue(any((self.archive / "diagnostics").glob("*duplicate*")))

    def test_interruption_resumes_from_manifest_next_page(self) -> None:
        self.preflight()
        self.process(self.raw1, 1, 1)
        resumed = run_json(ADAPTER, "resume", "--archive", self.archive)
        self.assertEqual(2, resumed["next_page"])
        self.assertEqual(1, resumed["previous_page"])
        self.process(self.raw2, 2, 2, 1)
        self.assertEqual(3, run_json(ADAPTER, "resume", "--archive", self.archive)["next_page"])

    def test_crop_failure_saves_diagnostic_without_registration(self) -> None:
        self.preflight()
        bad = self.root / "bad.png"
        make_page(bad, 9, crop_fail=True)
        failure = self.process(bad, 1, 1, ok=False)
        self.assertEqual("CropError", failure["error_type"])
        self.assertEqual(0, run_json(ARCHIVE, "status", "--archive", self.archive)["page_count"])
        self.assertTrue(any((self.archive / "diagnostics").glob("*crop-failed*")))

    def test_full_lifecycle_and_finalize(self) -> None:
        self.preflight()
        self.process(self.raw1, 1, 1)
        self.process(self.raw2, 2, 2, 1)
        self.process(self.raw3, 3, 3, 2)
        final = run_json(ADAPTER, "finalize", "--archive", self.archive)
        self.assertEqual(3, final["page_count"])
        self.assertTrue(final["finalized"]["completed"])

    def test_high_fidelity_geometry_preflight_accepts_text_and_dark_image(self) -> None:
        raws = tuple(self.root / f"high-{number}.png" for number in range(1, 4))
        make_geometry_page(raws[0], 1)
        make_geometry_page(raws[1], 2)
        make_geometry_page(raws[2], 3, dark_image=True)
        report = self.high_fidelity_preflight(raws)
        self.assertEqual("high-fidelity", report["quality_profile"]["mode"])
        self.assertTrue(report["quality_profile"]["requires_capture_bounds"])
        self.assertEqual(
            [[HIGH_BOUNDS[2], HIGH_BOUNDS[3]]] * 3,
            [sample["pixel_dimensions"] for sample in report["samples"]],
        )
        self.assertTrue(
            all(sample["crop_method"] == "verified-dom-geometry" for sample in report["samples"])
        )

    def test_high_fidelity_rejects_low_source_pixels(self) -> None:
        raws = tuple(self.root / f"low-{number}.png" for number in range(1, 4))
        for number, raw in enumerate(raws, 1):
            make_geometry_page(
                raw,
                number,
                bounds=LOW_BOUNDS,
                raw_size=(2550, 1950),
                dark_image=number == 3,
            )
        failure = run_json(
            ADAPTER,
            "preflight",
            "--archive", self.archive,
            "--total-pages", "3",
            "--representative-page", "3",
            "--sample", f"1:1:{raws[0]}",
            "--sample", f"2:2:{raws[1]}",
            "--sample", f"3:3:{raws[2]}",
            "--sample-bounds", f"1:{','.join(map(str, LOW_BOUNDS))}",
            "--sample-bounds", f"2:{','.join(map(str, LOW_BOUNDS))}",
            "--sample-bounds", f"3:{','.join(map(str, LOW_BOUNDS))}",
            "--min-page-width", "2200",
            "--min-page-height", "3000",
            "--confirm-page-match",
            "--confirm-crop-complete",
            expect_ok=False,
        )
        self.assertEqual("CaptureQualityError", failure["error_type"])
        self.assertFalse((self.archive / kdocs.PREFLIGHT_NAME).exists())
        self.assertTrue(any((self.archive / "diagnostics").glob("*preflight-quality-failed*")))

    def test_high_fidelity_requires_fresh_bounds_and_resume_keeps_profile(self) -> None:
        raws = tuple(self.root / f"resume-high-{number}.png" for number in range(1, 4))
        for number, raw in enumerate(raws, 1):
            make_geometry_page(raw, number, dark_image=number == 3)
        self.high_fidelity_preflight(raws)
        failure = self.process(raws[0], 1, 1, ok=False)
        self.assertEqual("CaptureQualityError", failure["error_type"])
        self.assertEqual(0, run_json(ARCHIVE, "status", "--archive", self.archive)["page_count"])
        self.assertTrue(any((self.archive / "diagnostics").glob("*quality-failed*")))
        added = self.process(raws[0], 1, 1, capture_bounds=HIGH_BOUNDS)
        self.assertEqual([HIGH_BOUNDS[2], HIGH_BOUNDS[3]], added["pixel_dimensions"])
        resumed = run_json(ADAPTER, "resume", "--archive", self.archive)
        self.assertEqual("high-fidelity", resumed["quality_profile"]["mode"])
        self.assertEqual(2, resumed["next_page"])

    def test_invalid_geometry_saves_diagnostic_without_registration(self) -> None:
        raws = tuple(self.root / f"invalid-high-{number}.png" for number in range(1, 4))
        for number, raw in enumerate(raws, 1):
            make_geometry_page(raw, number, dark_image=number == 3)
        self.high_fidelity_preflight(raws)
        failure = self.process(
            raws[0],
            1,
            1,
            capture_bounds=(4900, 3700, 500, 500),
            ok=False,
        )
        self.assertEqual("CropError", failure["error_type"])
        self.assertEqual(0, run_json(ARCHIVE, "status", "--archive", self.archive)["page_count"])
        self.assertTrue(any((self.archive / "diagnostics").glob("*crop-failed*")))

    def test_geometry_js_requires_one_complete_page_and_minimum_pixels(self) -> None:
        payload = run_json(
            ADAPTER,
            "geometry-js",
            "--expected-page", "9",
            "--previous-page", "8",
            "--min-page-width", "2200",
            "--min-page-height", "3000",
        )
        self.assertEqual([2200, 3000], payload["minimum_page_pixels"])
        self.assertIn("complete.length!==1", payload["code"])
        self.assertIn("page-geometry-ambiguous", payload["code"])
        self.assertIn("page-pixels-below-minimum", payload["code"])


class ArchiveReplacementTests(ArchiveFixture):
    def test_replace_updates_registered_page_and_forces_reverify(self) -> None:
        added = run_json(ARCHIVE, "add", "--archive", self.archive, "--file", self.raw1)
        old_hash = added["page"]["sha256"]
        replacement = self.root / "replacement.png"
        make_page(replacement, 8, dark_image=True)
        replaced = run_json(
            ARCHIVE,
            "replace",
            "--archive", self.archive,
            "--page", "1",
            "--file", replacement,
            "--label", "Corrected page 1",
        )
        self.assertNotEqual(old_hash, replaced["page"]["sha256"])
        self.assertEqual("pages/page-0001.png", replaced["page"]["file"])
        self.assertIn("replaced_at", replaced["page"])
        self.assertTrue(run_json(ARCHIVE, "verify", "--archive", self.archive)["ok"])

    def test_replace_refuses_unregistered_page(self) -> None:
        failure = run_json(
            ARCHIVE,
            "replace",
            "--archive", self.archive,
            "--page", "1",
            "--file", self.raw1,
            expect_ok=False,
        )
        self.assertIn("unregistered page", failure["error"])


if __name__ == "__main__":
    unittest.main()
