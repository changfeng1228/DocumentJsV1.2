#!/usr/bin/env python3
"""Build and verify an image-based PDF from a completed web archive."""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

from archive import fail, load_manifest, output, safe_name, sha256, verify_manifest


def load_pdf_dependencies():
    try:
        from pypdf import PdfReader
        from reportlab.pdfgen import canvas
    except ImportError as exc:
        fail(
            "PDF output requires the reportlab and pypdf packages in the active Python runtime: "
            f"{exc}"
        )
    return canvas, PdfReader


def validate_pdf(path: Path, expected_pages: int, pdf_reader) -> None:
    reader = pdf_reader(str(path))
    if reader.is_encrypted:
        raise RuntimeError("Generated PDF is unexpectedly encrypted")
    if len(reader.pages) != expected_pages:
        raise RuntimeError(
            f"Generated PDF has {len(reader.pages)} pages; expected {expected_pages}"
        )
    for index, page in enumerate(reader.pages, 1):
        resources = page.get("/Resources", {})
        xobjects = resources.get("/XObject", {}) if resources else {}
        image_count = sum(
            1
            for reference in xobjects.values()
            if reference.get_object().get("/Subtype") == "/Image"
        )
        if image_count < 1:
            raise RuntimeError(f"Generated PDF page {index} contains no image object")


def command_build(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    manifest = load_manifest(archive)
    pages = manifest.get("pages", [])
    if not manifest.get("completed"):
        fail("Cannot build PDF from an archive that is not finalized")
    if not pages:
        fail("Cannot build PDF from an archive with no pages")

    problems = verify_manifest(archive, manifest)
    expected_numbers = list(range(1, len(pages) + 1))
    actual_numbers = [page.get("number") for page in pages]
    if actual_numbers != expected_numbers:
        problems.append(
            f"page numbers are not sequential: expected {expected_numbers}, found {actual_numbers}"
        )
    if problems:
        fail("Archive verification failed: " + "; ".join(problems))
    if not 36 <= args.dpi <= 600:
        fail("DPI must be between 36 and 600")

    default_name = f"{safe_name(manifest.get('title', 'web-document'))}.pdf"
    destination = (
        Path(args.output).expanduser().resolve()
        if args.output
        else (archive / default_name).resolve()
    )
    if destination.suffix.lower() != ".pdf":
        fail(f"PDF output must use a .pdf extension: {destination}")
    if destination.exists() and not args.replace:
        fail(f"PDF already exists; pass --replace to rebuild it: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    temporary = destination.with_name(f".{destination.name}.tmp")
    temporary.unlink(missing_ok=True)
    canvas, pdf_reader = load_pdf_dependencies()
    try:
        pdf = canvas.Canvas(str(temporary), pageCompression=1)
        pdf.setTitle(str(manifest.get("title", "Web document")))
        pdf.setAuthor("DocumentJsV2.5")
        pdf.setSubject(f"Archived from {manifest.get('source_url', '')}")
        pdf.setCreator("DocumentJsV2.5")
        for page in pages:
            image_path = archive / page["file"]
            with Image.open(image_path) as image:
                width, height = image.size
            if width <= 0 or height <= 0:
                raise RuntimeError(f"Invalid image dimensions for page {page['number']}")
            page_width = width * 72 / args.dpi
            page_height = height * 72 / args.dpi
            pdf.setPageSize((page_width, page_height))
            pdf.drawImage(
                str(image_path),
                0,
                0,
                width=page_width,
                height=page_height,
                preserveAspectRatio=True,
                anchor="c",
                mask="auto",
            )
            pdf.showPage()
        pdf.save()
        validate_pdf(temporary, len(pages), pdf_reader)
        temporary.replace(destination)
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        fail(f"Cannot build verified PDF: {exc}")

    output({
        "ok": True,
        "archive": str(archive),
        "output": str(destination),
        "page_count": len(pages),
        "size_bytes": destination.stat().st_size,
        "sha256": sha256(destination),
        "dpi": args.dpi,
    })


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--output")
    parser.add_argument("--dpi", type=float, default=96)
    parser.add_argument("--replace", action="store_true")
    parser.set_defaults(func=command_build)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        fail("Interrupted", 130)
