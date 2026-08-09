# DocumentJsV2.5

DocumentJsV2.5 is a Codex skill for preserving web documents that a user is authorized to view but cannot conveniently download. It captures verified page screenshots, builds a resumable manifest, generates an offline HTML viewer, and can assemble finalized pages into a verified PDF.

The KDocs adapter includes guarded page transitions, mandatory preflight checks, duplicate detection, crop diagnostics, and manifest-based resume support.

## Safety

Use this skill only for content the user can normally access and is permitted to retain. It must not bypass authentication, paywalls, DRM, CAPTCHA, watermarks, access expiry, or other technical restrictions.

## Installation

Place this repository at:

```text
$CODEX_HOME/skills/document-js-v2-5
```

The capture workflow uses Kimi WebBridge for the user's existing browser session. The bundled Python scripts require Pillow.

## Usage

Invoke the skill in Codex:

```text
Use $document-js-v2-5 to save this authorized web document as a resumable offline archive and PDF: <URL>
```

For KDocs readers, the skill automatically routes to `references/kdocs.md` and `scripts/kdocs_adapter.py`.

## High-fidelity KDocs capture

When source quality matters more than file size, the KDocs adapter can validate a DPR 3 viewport capture, crop from verified DOM geometry, and enforce an approved minimum page resolution. The validated portrait-document target is at least `2200×3000` pixels per page; the real regression sample produced `2388×3375` PNG pages.

High-fidelity mode rejects clipped pages, ambiguous adjacent-page geometry, missing capture bounds, and captures below the stored preflight resolution. See `references/kdocs.md` for the guarded browser sequence and commands.

## PDF output

After the archive is verified and finalized, build a PDF with:

```powershell
python scripts/build_pdf.py --archive <archive-directory>
```

Use `--output <file.pdf>` to choose a destination. Existing PDFs are preserved unless `--replace` is explicitly supplied. PDF generation requires ReportLab and pypdf in the active Python runtime.

## Validation

Run the regression suite:

```powershell
python -m unittest discover -s scripts/tests -v
```

Validate the skill metadata with Codex's `skill-creator/scripts/quick_validate.py`.

## License

MIT. See `LICENSE`.
