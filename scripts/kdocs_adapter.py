#!/usr/bin/env python3
"""Deterministic safety gates for capturing paginated KDocs documents."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from PIL import Image


PAGE_INFO_SELECTOR = ".page-info span"
PREFLIGHT_NAME = "kdocs-preflight.json"
SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


class CaptureGuardError(RuntimeError):
    """Raised when a screenshot must not be registered."""


class CropError(CaptureGuardError):
    """Raised when the page boundary cannot be validated."""


class DuplicateCaptureError(CaptureGuardError):
    """Raised when a screenshot repeats a registered page."""


class CaptureQualityError(CaptureGuardError):
    """Raised when a screenshot does not meet the approved source-pixel target."""


@dataclass(frozen=True)
class CropResult:
    image: Image.Image
    bounds: tuple[int, int, int, int]
    method: str


def output(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=True))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_page_status(text: str) -> tuple[int, int]:
    match = re.search(r"(\d+)\s*/\s*(\d+)", text or "")
    if not match:
        raise CaptureGuardError(f"Cannot parse KDocs page status: {text!r}")
    current, total = (int(match.group(1)), int(match.group(2)))
    if current < 1 or total < 1 or current > total:
        raise CaptureGuardError(f"Invalid KDocs page status: {current}/{total}")
    return current, total


def validate_page_transition(expected: int, observed: int, previous: int | None) -> None:
    if observed != expected:
        raise CaptureGuardError(f"Expected page {expected}, but KDocs reports page {observed}")
    if previous is not None and observed == previous:
        raise CaptureGuardError(
            f"KDocs page number did not change from {previous}; screenshot must not be saved"
        )


def wait_for_page(
    read_status: Callable[[], str],
    expected: int,
    previous: int | None,
    *,
    timeout_seconds: float = 15.0,
    poll_seconds: float = 0.25,
    stable_reads: int = 2,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, int]:
    """Poll until the expected page is reported repeatedly and differs from the prior page."""
    deadline = clock() + timeout_seconds
    last_current = None
    consecutive = 0
    last_text = ""
    while clock() <= deadline:
        last_text = read_status()
        try:
            current, total = parse_page_status(last_text)
        except CaptureGuardError:
            consecutive = 0
            sleep(poll_seconds)
            continue
        consecutive = consecutive + 1 if current == last_current else 1
        last_current = current
        if current == expected and (previous is None or current != previous) and consecutive >= stable_reads:
            return current, total
        sleep(poll_seconds)
    raise CaptureGuardError(
        f"Timed out waiting for stable page {expected}; last status was {last_text!r}"
    )


def percentile(values: list[int], percent: int) -> int:
    ordered = sorted(values)
    index = round((len(ordered) - 1) * percent / 100)
    return ordered[index]


def longest_run(flags: Iterable[bool]) -> tuple[int, int] | None:
    best = None
    start = None
    for index, enabled in enumerate(list(flags) + [False]):
        if enabled and start is None:
            start = index
        elif not enabled and start is not None:
            if best is None or index - start > best[1] - best[0]:
                best = (start, index)
            start = None
    return best


def validate_bounds(
    bounds: tuple[int, int, int, int],
    image_size: tuple[int, int],
    *,
    min_width: int = 240,
    min_height: int = 320,
    min_area_ratio: float = 0.15,
    max_area_ratio: float = 0.90,
    min_aspect: float = 0.55,
    max_aspect: float = 0.90,
) -> None:
    left, top, right, bottom = bounds
    image_width, image_height = image_size
    width, height = right - left, bottom - top
    if left < 0 or top < 0 or right > image_width or bottom > image_height:
        raise CropError(f"Crop bounds exceed screenshot: {bounds} vs {image_size}")
    if width < min_width or height < min_height:
        raise CropError(f"Crop is too small: {width}x{height}")
    area_ratio = (width * height) / (image_width * image_height)
    if not min_area_ratio <= area_ratio <= max_area_ratio:
        raise CropError(f"Crop area ratio is abnormal: {area_ratio:.3f}")
    aspect = width / height
    if not min_aspect <= aspect <= max_aspect:
        raise CropError(f"Crop aspect ratio is abnormal: {aspect:.3f}")


def validate_quality_dimensions(
    image_size: tuple[int, int],
    min_width: int = 0,
    min_height: int = 0,
) -> None:
    if min_width < 0 or min_height < 0:
        raise CaptureQualityError("Minimum page dimensions must not be negative")
    if bool(min_width) != bool(min_height):
        raise CaptureQualityError(
            "High-fidelity capture requires both minimum page width and height"
        )
    width, height = image_size
    if min_width and (width < min_width or height < min_height):
        raise CaptureQualityError(
            f"Cropped page is {width}x{height}; high-fidelity minimum is "
            f"{min_width}x{min_height}"
        )


def detect_crop_bounds(image: Image.Image) -> tuple[int, int, int, int]:
    """Find a portrait white page using the validated 95th-percentile boundary signal."""
    gray = image.convert("L")
    width, height = gray.size
    x_step = max(1, width // 500)
    y_step = max(1, height // 500)
    row_scores = [
        percentile([gray.getpixel((x, y)) for x in range(0, width, x_step)], 95)
        for y in range(height)
    ]
    column_scores = [
        percentile([gray.getpixel((x, y)) for y in range(0, height, y_step)], 95)
        for x in range(width)
    ]
    y_run = longest_run(score >= 235 for score in row_scores)
    x_run = longest_run(score >= 235 for score in column_scores)
    if not x_run or not y_run:
        raise CropError("No stable white KDocs page boundary was detected")
    bounds = (x_run[0], y_run[0], x_run[1], y_run[1])
    validate_bounds(bounds, image.size)
    return bounds


def crop_page(
    raw_path: Path,
    capture_bounds: tuple[int, int, int, int] | None = None,
    fallback_bounds: tuple[int, int, int, int] | None = None,
) -> CropResult:
    with Image.open(raw_path) as opened:
        image = opened.convert("RGB")
    if capture_bounds is not None:
        if fallback_bounds is not None:
            raise CropError("Use either capture bounds or fallback bounds, not both")
        validate_bounds(capture_bounds, image.size)
        return CropResult(
            image.crop(capture_bounds), capture_bounds, "verified-dom-geometry"
        )
    try:
        bounds = detect_crop_bounds(image)
        method = "detected-95th-percentile"
    except CropError:
        if fallback_bounds is None:
            raise
        validate_bounds(fallback_bounds, image.size)
        bounds = fallback_bounds
        method = "validated-explicit-fallback"
    return CropResult(image.crop(bounds), bounds, method)


def load_manifest(archive: Path) -> dict:
    path = archive / "manifest.json"
    if not path.is_file():
        raise CaptureGuardError(f"Manifest not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_preflight(archive: Path) -> dict:
    path = archive / PREFLIGHT_NAME
    if not path.is_file():
        raise CaptureGuardError("KDocs preflight has not been completed")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not report.get("passed"):
        raise CaptureGuardError("KDocs preflight did not pass")
    return report


def diagnostic_path(archive: Path, page: int, reason: str, suffix: str = ".png") -> Path:
    folder = archive / "diagnostics"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return folder / f"raw-page-{page:04d}-{reason}-{stamp}{suffix.lower()}"


def save_diagnostic(archive: Path, raw: Path, page: int, reason: str) -> Path:
    destination = diagnostic_path(archive, page, reason, raw.suffix)
    shutil.copy2(raw, destination)
    return destination


def parse_sample(value: str) -> tuple[int, int, Path]:
    parts = value.split(":", 2)
    if len(parts) != 3:
        raise argparse.ArgumentTypeError("sample must be PAGE:OBSERVED:PATH")
    try:
        page, observed = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise argparse.ArgumentTypeError("sample page values must be integers") from exc
    return page, observed, Path(parts[2]).expanduser().resolve()


def parse_bounds(value: str) -> tuple[int, int, int, int]:
    try:
        left, top, width, height = (int(part) for part in value.split(","))
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError("bounds must be LEFT,TOP,WIDTH,HEIGHT") from exc
    return left, top, left + width, top + height


def parse_page_bounds(value: str) -> tuple[int, tuple[int, int, int, int]]:
    parts = value.split(":", 1)
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(
            "sample bounds must be PAGE:LEFT,TOP,WIDTH,HEIGHT"
        )
    try:
        page = int(parts[0])
    except ValueError as exc:
        raise argparse.ArgumentTypeError("sample bounds page must be an integer") from exc
    if page < 1:
        raise argparse.ArgumentTypeError("sample bounds page must be positive")
    return page, parse_bounds(parts[1])


def command_poll_js(args: argparse.Namespace) -> None:
    if args.expected_page > 1 and args.previous_page != args.expected_page - 1:
        raise CaptureGuardError("Sequential polling requires --previous-page equal to expected page minus one")
    previous = "null" if args.previous_page is None else str(args.previous_page)
    code = f"""(async()=>{{
const target={args.expected_page},previous={previous},deadline=performance.now()+{args.timeout_ms};
let last=null,stable=0,lastText='';
while(performance.now()<=deadline){{
  const node=document.querySelector({json.dumps(PAGE_INFO_SELECTOR)});
  lastText=node?node.textContent:'';
  const match=lastText.match(/(\\d+)\\s*\\/\\s*(\\d+)/);
  if(match){{
    const current=Number(match[1]),total=Number(match[2]);
    stable=current===last?stable+1:1;last=current;
    if(current===target&&(previous===null||current!==previous)&&stable>={args.stable_reads})
      return {{ok:true,current,total,stable}};
  }}else{{stable=0;last=null}}
  await new Promise(resolve=>setTimeout(resolve,{args.poll_ms}));
}}
return {{ok:false,error:'page-state-timeout',expected:target,previous,last,lastText}};
}})()"""
    output({"ok": True, "selector": PAGE_INFO_SELECTOR, "code": code})


def command_geometry_js(args: argparse.Namespace) -> None:
    if args.expected_page > 1 and args.previous_page != args.expected_page - 1:
        raise CaptureGuardError(
            "Sequential geometry validation requires --previous-page equal to expected page minus one"
        )
    validate_quality_dimensions(
        (args.min_page_width, args.min_page_height),
        args.min_page_width,
        args.min_page_height,
    )
    previous = "null" if args.previous_page is None else str(args.previous_page)
    code = f"""(async()=>{{
const target={args.expected_page},previous={previous},deadline=performance.now()+{args.timeout_ms};
let last=null,stable=0,lastText='';
while(performance.now()<=deadline){{
  const statusNode=document.querySelector({json.dumps(PAGE_INFO_SELECTOR)});
  lastText=statusNode?statusNode.textContent:'';
  const numbers=lastText.match(/[0-9]+/g)||[];
  const current=numbers.length?Number(numbers[0]):null,total=numbers.length>1?Number(numbers[1]):null;
  stable=current===last?stable+1:1;last=current;
  if(current===target&&(previous===null||current!==previous)&&stable>={args.stable_reads}){{
    const workspace=document.querySelector('#workspace');
    const workspaceRect=workspace?workspace.getBoundingClientRect():{{top:0,bottom:innerHeight}};
    const viewportTop=Math.max(0,workspaceRect.top),viewportBottom=Math.min(innerHeight,workspaceRect.bottom);
    const visible=[...document.querySelectorAll('.canvas-unit')].map((node,index)=>{{
      const rect=node.getBoundingClientRect();
      const visibleWidth=Math.max(0,Math.min(rect.right,innerWidth)-Math.max(rect.left,0));
      const visibleHeight=Math.max(0,Math.min(rect.bottom,viewportBottom)-Math.max(rect.top,viewportTop));
      return {{node,index,rect,visibleArea:visibleWidth*visibleHeight}};
    }}).filter(item=>item.rect.width>0&&item.rect.height>0&&item.visibleArea>0);
    const complete=visible.filter(item=>item.rect.left>=0&&item.rect.top>=viewportTop&&item.rect.right<=innerWidth&&item.rect.bottom<=viewportBottom);
    if(complete.length!==1){{
      return {{ok:false,error:complete.length?'page-geometry-ambiguous':'page-not-fully-visible',expected:target,current,total,dpr:devicePixelRatio,viewport:[innerWidth,innerHeight],candidates:visible.map(item=>[item.index,item.rect.x,item.rect.y,item.rect.width,item.rect.height,item.visibleArea])}};
    }}
    const rect=complete[0].rect,dpr=devicePixelRatio;
    const left=Math.round(rect.left*dpr),top=Math.round(rect.top*dpr),right=Math.round(rect.right*dpr),bottom=Math.round(rect.bottom*dpr);
    const pageWidth=right-left,pageHeight=bottom-top;
    if(pageWidth<{args.min_page_width}||pageHeight<{args.min_page_height}){{
      return {{ok:false,error:'page-pixels-below-minimum',expected:target,current,total,dpr,viewport:[innerWidth,innerHeight],page_pixels:[pageWidth,pageHeight],minimum:[{args.min_page_width},{args.min_page_height}]}};
    }}
    return {{ok:true,current,total,stable,dpr,viewport:[innerWidth,innerHeight],css_bounds:[rect.left,rect.top,rect.width,rect.height],pixel_bounds:[left,top,pageWidth,pageHeight],page_pixels:[pageWidth,pageHeight]}};
  }}
  await new Promise(resolve=>setTimeout(resolve,{args.poll_ms}));
}}
return {{ok:false,error:'page-state-timeout',expected:target,previous,last,lastText}};
}})()"""
    output({
        "ok": True,
        "selector": PAGE_INFO_SELECTOR,
        "code": code,
        "minimum_page_pixels": [args.min_page_width, args.min_page_height],
    })


def command_preflight(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    manifest = load_manifest(archive)
    preflight_path = archive / PREFLIGHT_NAME
    preflight_path.unlink(missing_ok=True)
    samples = [parse_sample(value) for value in args.sample]
    sample_bounds_items = [parse_page_bounds(value) for value in args.sample_bounds]
    sample_bounds = dict(sample_bounds_items)
    if len(sample_bounds) != len(sample_bounds_items):
        raise CaptureGuardError("Preflight sample bounds contain duplicate page numbers")
    validate_quality_dimensions(
        (args.min_page_width, args.min_page_height),
        args.min_page_width,
        args.min_page_height,
    )
    high_fidelity = bool(args.min_page_width)
    pages = [sample[0] for sample in samples]
    required = {1, 2, args.representative_page}
    if args.representative_page in {1, 2} or len(samples) != 3 or set(pages) != required:
        raise CaptureGuardError(
            "Preflight requires exactly page 1, page 2, and one different representative image page"
        )
    if args.total_pages < max(required):
        raise CaptureGuardError("Detected total page count is smaller than a preflight sample page")
    if not args.confirm_page_match or not args.confirm_crop_complete:
        raise CaptureGuardError("Preflight requires visual page-match and crop-completeness confirmation")
    if sample_bounds and set(sample_bounds) != required:
        raise CaptureGuardError("Preflight sample bounds must cover exactly the three sample pages")
    if high_fidelity and set(sample_bounds) != required:
        raise CaptureGuardError(
            "High-fidelity preflight requires verified DOM bounds for all three sample pages"
        )

    folder = archive / "preflight"
    folder.mkdir(parents=True, exist_ok=True)
    records = []
    hashes = set()
    for page, observed, raw in samples:
        validate_page_transition(page, observed, 1 if page == 2 else None)
        if not raw.is_file() or raw.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise CaptureGuardError(f"Invalid preflight screenshot: {raw}")
        try:
            result = crop_page(raw, capture_bounds=sample_bounds.get(page))
            validate_quality_dimensions(
                result.image.size, args.min_page_width, args.min_page_height
            )
        except (CropError, CaptureQualityError) as exc:
            reason = "preflight-quality-failed" if isinstance(exc, CaptureQualityError) else "preflight-crop-failed"
            diagnostic = save_diagnostic(archive, raw, page, reason)
            raise type(exc)(f"{exc}; raw screenshot saved at {diagnostic}") from exc
        destination = folder / f"page-{page:04d}.png"
        result.image.save(destination, format="PNG")
        file_hash = sha256(destination)
        hashes.add(file_hash)
        records.append({
            "page": page,
            "observed_page": observed,
            "file": destination.relative_to(archive).as_posix(),
            "sha256": file_hash,
            "bounds": result.bounds,
            "crop_method": result.method,
            "pixel_dimensions": list(result.image.size),
        })
    if len(hashes) != 3:
        raise DuplicateCaptureError("Preflight screenshots are not three distinct images")

    report = {
        "passed": True,
        "source_url": manifest.get("source_url", ""),
        "total_pages": args.total_pages,
        "representative_page": args.representative_page,
        "checks": {
            "three_distinct_hashes": True,
            "page_status_matches": True,
            "crop_complete_confirmed": True,
            "minimum_page_pixels_met": True,
        },
        "quality_profile": {
            "mode": "high-fidelity" if high_fidelity else "standard",
            "min_page_width": args.min_page_width,
            "min_page_height": args.min_page_height,
            "requires_capture_bounds": high_fidelity,
        },
        "samples": records,
        "human_report": (
            f"预检通过 / Preflight passed：共 {args.total_pages} 页；第 1、2、"
            f"{args.representative_page} 页画面哈希不同，页码匹配，裁剪完整；"
            f"质量模式 {'high-fidelity' if high_fidelity else 'standard'}，"
            f"样本像素 {[record['pixel_dimensions'] for record in records]}。"
        ),
    }
    preflight_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    output({"ok": True, **report})


def run_archive_command(arguments: list[str]) -> dict:
    command = [sys.executable, str(Path(__file__).with_name("archive.py")), *arguments]
    completed = subprocess.run(command, check=False, capture_output=True, text=True, encoding="utf-8")
    line = completed.stdout.strip().splitlines()[-1] if completed.stdout.strip() else ""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise CaptureGuardError(f"archive.py returned invalid output: {completed.stderr or line}") from exc
    if completed.returncode != 0 or not payload.get("ok"):
        raise CaptureGuardError(payload.get("error") or completed.stderr or "archive.py failed")
    return payload


def command_process(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    raw = Path(args.raw).expanduser().resolve()
    preflight = load_preflight(archive)
    manifest = load_manifest(archive)
    next_page = len(manifest.get("pages", [])) + 1
    if args.expected_page != next_page:
        raise CaptureGuardError(f"Manifest next_page is {next_page}, not {args.expected_page}")
    if args.expected_page > int(preflight["total_pages"]):
        raise CaptureGuardError("Expected page exceeds the detected total page count")
    if args.expected_page > 1 and args.previous_page != args.expected_page - 1:
        raise CaptureGuardError(
            "Sequential capture requires --previous-page equal to expected page minus one"
        )
    if args.expected_page == 1 and args.previous_page is not None:
        raise CaptureGuardError("Page 1 must not have a previous page")
    if not raw.is_file() or raw.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise CaptureGuardError(f"Invalid raw screenshot: {raw}")
    validate_page_transition(args.expected_page, args.observed_page, args.previous_page)

    quality_profile = preflight.get("quality_profile", {})
    min_page_width = int(quality_profile.get("min_page_width", 0) or 0)
    min_page_height = int(quality_profile.get("min_page_height", 0) or 0)

    try:
        if quality_profile.get("requires_capture_bounds") and args.capture_bounds is None:
            raise CaptureQualityError(
                "High-fidelity capture requires --capture-bounds from the verified browser geometry"
            )
        result = crop_page(raw, args.capture_bounds, args.fallback_bounds)
        validate_quality_dimensions(result.image.size, min_page_width, min_page_height)
    except (CropError, CaptureQualityError) as exc:
        reason = "quality-failed" if isinstance(exc, CaptureQualityError) else "crop-failed"
        diagnostic = save_diagnostic(archive, raw, args.expected_page, reason)
        raise type(exc)(f"{exc}; raw screenshot saved at {diagnostic}") from exc

    staging = archive / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    cropped = staging / f"page-{args.expected_page:04d}.png"
    result.image.save(cropped, format="PNG")
    file_hash = sha256(cropped)
    duplicate = next(
        (page for page in manifest.get("pages", []) if page.get("sha256") == file_hash), None
    )
    if duplicate:
        diagnostic = save_diagnostic(archive, raw, args.expected_page, "duplicate")
        cropped.unlink(missing_ok=True)
        raise DuplicateCaptureError(
            f"Screenshot duplicates page {duplicate.get('number')}; stopped; raw saved at {diagnostic}"
        )

    payload = run_archive_command([
        "add",
        "--archive", str(archive),
        "--file", str(cropped),
        "--source-url", args.source_url or manifest.get("source_url", ""),
        "--label", args.label or f"Page {args.expected_page}",
    ])
    cropped.unlink(missing_ok=True)
    if payload.get("duplicate"):
        raise DuplicateCaptureError("archive.py rejected a duplicate screenshot")
    output({
        "ok": True,
        "page": payload["page"],
        "next_page": payload["next_page"],
        "crop_bounds": result.bounds,
        "crop_method": result.method,
        "pixel_dimensions": list(result.image.size),
    })


def command_resume(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    manifest = load_manifest(archive)
    preflight = load_preflight(archive)
    next_page = len(manifest.get("pages", [])) + 1
    output({
        "ok": True,
        "next_page": next_page,
        "previous_page": next_page - 1 if next_page > 1 else None,
        "total_pages": preflight["total_pages"],
        "completed": bool(manifest.get("completed")),
        "quality_profile": preflight.get("quality_profile", {"mode": "standard"}),
    })


def command_finalize(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    preflight = load_preflight(archive)
    manifest = load_manifest(archive)
    expected = int(preflight["total_pages"])
    actual = len(manifest.get("pages", []))
    if actual != expected:
        raise CaptureGuardError(f"Cannot finalize: expected {expected} pages, found {actual}")
    verify = run_archive_command(["verify", "--archive", str(archive)])
    if not verify.get("ok"):
        raise CaptureGuardError("Archive verification failed")
    finalized = run_archive_command(["finalize", "--archive", str(archive)])
    output({"ok": True, "page_count": actual, "verification": verify, "finalized": finalized})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    poll = commands.add_parser("poll-js", help="Generate bounded KDocs page-status polling JavaScript")
    poll.add_argument("--expected-page", type=int, required=True)
    poll.add_argument("--previous-page", type=int)
    poll.add_argument("--timeout-ms", type=int, default=15000)
    poll.add_argument("--poll-ms", type=int, default=250)
    poll.add_argument("--stable-reads", type=int, default=2)
    poll.set_defaults(func=command_poll_js)

    geometry = commands.add_parser(
        "geometry-js",
        help="Generate bounded page-state and high-fidelity capture-geometry JavaScript",
    )
    geometry.add_argument("--expected-page", type=int, required=True)
    geometry.add_argument("--previous-page", type=int)
    geometry.add_argument("--timeout-ms", type=int, default=15000)
    geometry.add_argument("--poll-ms", type=int, default=250)
    geometry.add_argument("--stable-reads", type=int, default=2)
    geometry.add_argument("--min-page-width", type=int, default=0)
    geometry.add_argument("--min-page-height", type=int, default=0)
    geometry.set_defaults(func=command_geometry_js)

    preflight = commands.add_parser("preflight", help="Validate three captures before bulk processing")
    preflight.add_argument("--archive", required=True)
    preflight.add_argument("--total-pages", type=int, required=True)
    preflight.add_argument("--representative-page", type=int, required=True)
    preflight.add_argument("--sample", action="append", required=True)
    preflight.add_argument("--sample-bounds", action="append", default=[])
    preflight.add_argument("--min-page-width", type=int, default=0)
    preflight.add_argument("--min-page-height", type=int, default=0)
    preflight.add_argument("--confirm-page-match", action="store_true")
    preflight.add_argument("--confirm-crop-complete", action="store_true")
    preflight.set_defaults(func=command_preflight)

    process = commands.add_parser("process", help="Crop, guard, and register one KDocs page")
    process.add_argument("--archive", required=True)
    process.add_argument("--raw", required=True)
    process.add_argument("--expected-page", type=int, required=True)
    process.add_argument("--observed-page", type=int, required=True)
    process.add_argument("--previous-page", type=int)
    process.add_argument("--capture-bounds", type=parse_bounds)
    process.add_argument("--fallback-bounds", type=parse_bounds)
    process.add_argument("--source-url")
    process.add_argument("--label")
    process.set_defaults(func=command_process)

    resume = commands.add_parser("resume", help="Read the manifest-backed resume state")
    resume.add_argument("--archive", required=True)
    resume.set_defaults(func=command_resume)

    finalize = commands.add_parser("finalize", help="Verify total page count and finalize the archive")
    finalize.add_argument("--archive", required=True)
    finalize.set_defaults(func=command_finalize)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        args.func(args)
    except (CaptureGuardError, OSError, json.JSONDecodeError) as exc:
        output({"ok": False, "error": str(exc), "error_type": type(exc).__name__})
        raise SystemExit(2)


if __name__ == "__main__":
    main()
