#!/usr/bin/env python3
"""Manage resumable screenshot archives for the document-js-v2-5 skill."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote


MANIFEST_NAME = "manifest.json"
VIEWER_NAME = "viewer.html"
SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def safe_name(value: str) -> str:
    value = re.sub(r"[<>:\"/\\|?*\x00-\x1f]", "-", value).strip(" .-")
    value = re.sub(r"\s+", " ", value)
    return (value[:80] or "web-document").strip(" .-")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_path(archive: Path) -> Path:
    return archive / MANIFEST_NAME


def load_manifest(archive: Path) -> dict:
    path = manifest_path(archive)
    if not path.is_file():
        fail(f"Manifest not found: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"Cannot read manifest: {exc}")


def save_manifest(archive: Path, manifest: dict) -> None:
    manifest["updated_at"] = now_iso()
    path = manifest_path(archive)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
    write_viewer(archive, manifest)


def output(payload: dict) -> None:
    # ASCII-only JSON survives Windows PowerShell's legacy output decoding.
    # JSON consumers reconstruct the original Unicode values from \u escapes.
    print(json.dumps(payload, ensure_ascii=True))


def fail(message: str, code: int = 2) -> None:
    output({"ok": False, "error": message})
    raise SystemExit(code)


def archive_status(archive: Path, manifest: dict) -> dict:
    pages = manifest.get("pages", [])
    return {
        "ok": True,
        "archive": str(archive.resolve()),
        "title": manifest.get("title", ""),
        "source_url": manifest.get("source_url", ""),
        "page_count": len(pages),
        "next_page": len(pages) + 1,
        "completed": bool(manifest.get("completed", False)),
        "last_page": pages[-1] if pages else None,
    }


def write_viewer(archive: Path, manifest: dict) -> None:
    title = html.escape(str(manifest.get("title", "Web document")))
    source = html.escape(str(manifest.get("source_url", "")), quote=True)
    cards = []
    for page in manifest.get("pages", []):
        rel = str(page["file"]).replace("\\", "/")
        src = "/".join(quote(part) for part in rel.split("/"))
        number = int(page["number"])
        label = html.escape(str(page.get("label") or f"Page {number}"))
        cards.append(
            f'<figure id="page-{number}" data-page="{number}">'
            f'<img src="{src}" alt="{label}" loading="lazy">'
            f'<figcaption>{number}. {label}</figcaption></figure>'
        )
    state = "Complete" if manifest.get("completed") else "In progress"
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
:root{{color-scheme:light dark}}body{{margin:0;font:16px system-ui;background:#202124;color:#eee}}
header{{position:sticky;top:0;z-index:2;padding:10px 16px;background:#151515ee;display:flex;gap:14px;align-items:center;flex-wrap:wrap}}
header a{{color:#8ab4f8}}main{{max-width:1200px;margin:auto;padding:16px}}figure{{margin:0 0 24px;background:#111;padding:10px;border-radius:8px}}
img{{display:block;max-width:100%;height:auto;margin:auto;background:white}}figcaption{{padding:8px 4px 0;color:#bbb}}
</style></head><body><header><strong>{title}</strong><span>{state} · {len(cards)} pages</span>
<a href="{source}" target="_blank" rel="noreferrer">Source</a><span>Use ↑/↓, PageUp/PageDown, or Home/End</span></header>
<main>{''.join(cards)}</main><script>
const pages=[...document.querySelectorAll('figure')];let current=0;
function go(i){{if(!pages.length)return;current=Math.max(0,Math.min(pages.length-1,i));pages[current].scrollIntoView({{behavior:'smooth',block:'start'}})}}
addEventListener('keydown',e=>{{if(['ArrowDown','PageDown'].includes(e.key)){{e.preventDefault();go(current+1)}}else if(['ArrowUp','PageUp'].includes(e.key)){{e.preventDefault();go(current-1)}}else if(e.key==='Home'){{e.preventDefault();go(0)}}else if(e.key==='End'){{e.preventDefault();go(pages.length-1)}}}});
const observer=new IntersectionObserver(entries=>entries.forEach(x=>{{if(x.isIntersecting)current=pages.indexOf(x.target)}}),{{threshold:.55}});pages.forEach(x=>observer.observe(x));
</script></body></html>"""
    (archive / VIEWER_NAME).write_text(document, encoding="utf-8")


def command_init(args: argparse.Namespace) -> None:
    root = Path(args.root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = root / f"{safe_name(args.title)}--{stamp}"
    archive = base
    suffix = 2
    while archive.exists():
        archive = Path(f"{base}-{suffix}")
        suffix += 1
    (archive / "pages").mkdir(parents=True)
    manifest = {
        "version": 1,
        "title": args.title,
        "source_url": args.url,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "completed": False,
        "pages": [],
    }
    save_manifest(archive, manifest)
    output(archive_status(archive, manifest))


def command_status(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    output(archive_status(archive, load_manifest(archive)))


def command_add(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    source = Path(args.file).expanduser().resolve()
    manifest = load_manifest(archive)
    if not source.is_file():
        fail(f"Screenshot not found: {source}")
    if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        fail(f"Unsupported screenshot extension: {source.suffix}")
    file_hash = sha256(source)
    duplicate = next((p for p in manifest.get("pages", []) if p.get("sha256") == file_hash), None)
    if duplicate:
        output({
            "ok": True,
            "duplicate": True,
            "matches_page": duplicate.get("number"),
            "next_page": len(manifest.get("pages", [])) + 1,
            "file": str(source),
        })
        return
    number = len(manifest.get("pages", [])) + 1
    destination = archive / "pages" / f"page-{number:04d}{source.suffix.lower()}"
    if source != destination:
        if destination.exists():
            fail(f"Destination already exists: {destination}")
        shutil.copy2(source, destination)
    relative = destination.relative_to(archive).as_posix()
    record = {
        "number": number,
        "label": args.label or f"Page {number}",
        "file": relative,
        "sha256": file_hash,
        "size_bytes": destination.stat().st_size,
        "source_url": args.source_url or manifest.get("source_url", ""),
        "captured_at": now_iso(),
    }
    manifest.setdefault("pages", []).append(record)
    manifest["completed"] = False
    save_manifest(archive, manifest)
    output({"ok": True, "duplicate": False, "page": record, "next_page": number + 1})


def command_replace(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    source = Path(args.file).expanduser().resolve()
    manifest = load_manifest(archive)
    if not source.is_file():
        fail(f"Screenshot not found: {source}")
    if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        fail(f"Unsupported screenshot extension: {source.suffix}")

    page = next((p for p in manifest.get("pages", []) if p.get("number") == args.page), None)
    if page is None:
        fail(f"Cannot replace unregistered page {args.page}")
    destination = archive / page.get("file", "")
    if not destination.is_file():
        fail(f"Registered page file is missing: {destination}")
    if source.suffix.lower() != destination.suffix.lower():
        fail(
            "Replacement extension must match the registered file path: "
            f"{source.suffix.lower()} != {destination.suffix.lower()}"
        )

    file_hash = sha256(source)
    duplicate = next(
        (
            p
            for p in manifest.get("pages", [])
            if p.get("number") != args.page and p.get("sha256") == file_hash
        ),
        None,
    )
    if duplicate:
        output({
            "ok": True,
            "duplicate": True,
            "matches_page": duplicate.get("number"),
            "page": args.page,
            "file": str(source),
        })
        return

    replacement = destination.with_name(destination.name + ".replace.tmp")
    backup = destination.with_name(destination.name + ".replace.bak")
    if replacement.exists() or backup.exists():
        fail(f"Stale replacement files require review beside: {destination}")
    shutil.copy2(destination, backup)
    shutil.copy2(source, replacement)
    replacement.replace(destination)

    old_page = dict(page)
    captured_at = now_iso()
    page.update({
        "label": args.label or page.get("label") or f"Page {args.page}",
        "sha256": file_hash,
        "size_bytes": destination.stat().st_size,
        "source_url": args.source_url or page.get("source_url") or manifest.get("source_url", ""),
        "captured_at": captured_at,
        "replaced_at": captured_at,
    })
    manifest["completed"] = False
    manifest.pop("completed_at", None)
    try:
        save_manifest(archive, manifest)
    except Exception:
        backup.replace(destination)
        page.clear()
        page.update(old_page)
        raise
    finally:
        replacement.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
    output({"ok": True, "duplicate": False, "page": page, "next_page": len(manifest.get("pages", [])) + 1})


def verify_manifest(archive: Path, manifest: dict) -> list[str]:
    problems = []
    seen_numbers = set()
    seen_hashes = {}
    for page in manifest.get("pages", []):
        number = page.get("number")
        if number in seen_numbers:
            problems.append(f"duplicate page number {number}")
        seen_numbers.add(number)
        file_hash = page.get("sha256")
        if file_hash in seen_hashes:
            problems.append(f"duplicate screenshot hash on pages {seen_hashes[file_hash]} and {number}")
        elif file_hash:
            seen_hashes[file_hash] = number
        path = archive / page.get("file", "")
        if not path.is_file():
            problems.append(f"missing file for page {number}: {path}")
        elif sha256(path) != page.get("sha256"):
            problems.append(f"hash mismatch for page {number}: {path}")
    return problems


def command_verify(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    manifest = load_manifest(archive)
    problems = verify_manifest(archive, manifest)
    output({"ok": not problems, "archive": str(archive), "page_count": len(manifest.get("pages", [])), "problems": problems})
    if problems:
        raise SystemExit(1)


def command_finalize(args: argparse.Namespace) -> None:
    archive = Path(args.archive).expanduser().resolve()
    manifest = load_manifest(archive)
    if not manifest.get("pages"):
        fail("Cannot finalize an archive with no pages")
    manifest["completed"] = True
    manifest["completed_at"] = now_iso()
    save_manifest(archive, manifest)
    output(archive_status(archive, manifest))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="Create a new archive")
    init.add_argument("--root", required=True)
    init.add_argument("--title", required=True)
    init.add_argument("--url", required=True)
    init.set_defaults(func=command_init)

    status = commands.add_parser("status", help="Show resume information")
    status.add_argument("--archive", required=True)
    status.set_defaults(func=command_status)

    add = commands.add_parser("add", help="Register a screenshot")
    add.add_argument("--archive", required=True)
    add.add_argument("--file", required=True)
    add.add_argument("--source-url")
    add.add_argument("--label")
    add.set_defaults(func=command_add)

    replace = commands.add_parser("replace", help="Atomically replace one registered screenshot")
    replace.add_argument("--archive", required=True)
    replace.add_argument("--page", required=True, type=int)
    replace.add_argument("--file", required=True)
    replace.add_argument("--source-url")
    replace.add_argument("--label")
    replace.set_defaults(func=command_replace)

    verify = commands.add_parser("verify", help="Verify recorded files and hashes")
    verify.add_argument("--archive", required=True)
    verify.set_defaults(func=command_verify)

    finalize = commands.add_parser("finalize", help="Mark an archive complete")
    finalize.add_argument("--archive", required=True)
    finalize.set_defaults(func=command_finalize)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        fail("Interrupted", 130)
