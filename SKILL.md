---
name: document-js-v2-5
description: Save web documents that the user is authorized to view but cannot conveniently download by opening them in the user's logged-in browser, capturing each page or viewport as numbered screenshots, building a resumable offline archive with source metadata and an HTML viewer, and optionally assembling the verified pages into a multi-page PDF. Use when the user asks to preserve, archive, screenshot, study, or create a PDF from a login-gated web document, online reader, course handout, slide deck, image-based book, or paginated page that has no usable download option. Do not use to bypass authentication, paywalls, DRM, access controls, or site restrictions; only capture content the user can normally view and is permitted to retain.
---

# DocumentJsV2.5

Create a local, resumable archive from content already visible in the user's authorized browser session. Preserve original screenshots as the source of truth, generate an offline `viewer.html`, and optionally build a verified image-based PDF.

## Required tools

- Use the installed `kimi-webbridge` skill for all browser navigation, interaction, snapshots, scrolling, and screenshots. Follow its session, tab, login, and Windows request-body rules.
- Use `scripts/archive.py` for archive initialization, page registration, status checks, verification, and finalization.
- Use `scripts/build_pdf.py` to create PDF output only after the screenshot archive passes verification and is finalized.
- For `kdocs.cn`, read `references/kdocs.md` and use `scripts/kdocs_adapter.py`. Keep its selectors and capture restrictions site-specific.
- Resolve a working Python executable from the environment. On Codex desktop, call `codex_app__load_workspace_dependencies` when needed.

## Safety boundary

Proceed only when the content is normally visible through the user's account and the user is authorized to retain it for personal or otherwise permitted use.

- Never defeat login, payment, DRM, encryption, CAPTCHA, watermarking, access expiry, copy controls, or technical restrictions.
- Never discover hidden media URLs, replay private API requests, alter permissions, or extract inaccessible source files.
- Use ordinary page rendering and screenshots only. Keep visible attribution and watermarks.
- If the site explicitly forbids retention, or authorization is unclear, pause and ask the user to confirm permission.
- Do not enter passwords or one-time codes for the user. Let the user complete sensitive login or CAPTCHA steps manually, then continue.

## Workflow

### 1. Establish the destination and resume state

Use the user's requested destination. If none is given, use `Documents/Web Archives` under the user's profile.

Search that destination for an existing archive of the same source URL or title before creating a new one. If one exists and is incomplete, run:

```text
python scripts/archive.py status --archive <archive-directory>
```

Resume from `next_page`; do not overwrite registered pages. Otherwise initialize:

```text
python scripts/archive.py init --root <destination-root> --title <document-title> --url <source-url>
```

Use the returned `archive` directory for every screenshot. Keep one stable WebBridge session for the entire task.

### 2. Open the content through the user's browser

Open or borrow the relevant browser tab with `kimi-webbridge`. Tell the user which browser tab group contains the task.

If login is required, navigate to the login page and ask the user to finish sensitive authentication manually. Continue after the protected content is visibly loaded. Do not close the browser session unless the user explicitly asks.

### 3. Identify the reader pattern

Inspect the accessibility snapshot and rendered page. Choose one capture strategy:

- **Discrete pages or slides:** capture the document page element, then activate the visible Next control.
- **Thumbnail/page-number reader:** navigate in numeric order and capture each page element.
- **Continuous vertical document:** capture successive viewports with about 10% overlap, recording labels such as `scroll-0001`.
- **Single long page:** prefer page-element screenshots when the whole document element fits reliably; otherwise use overlapping viewports.

Prefer semantic `@e` references from WebBridge snapshots. Use JavaScript only for scrolling, reading the current page number, or detecting stable render state when semantic controls are unavailable.

### 4. Pass a preflight before bulk capture

Before formal batch execution:

1. Detect and record the total page count or terminal state.
2. Save page 1, page 2, and one different representative page containing substantial image content.
3. Confirm that all three observed page numbers or labels match their pictures.
4. Confirm that all three crops contain the complete page without fixed UI covering content.
5. Confirm that the three screenshot hashes are different.
6. Record and report each cropped image's pixel dimensions.
7. When the user prioritizes fidelity, agree on a minimum source-pixel target and reject every sample below it. Treat post-capture enlargement as a derivative, never as an original capture.
8. Report the results in user-readable language.

Do not begin bulk capture until every preflight check passes. Treat page selection and crop checks as manual visual confirmations backed by deterministic hash/crop tooling; do not infer them from filenames alone. For KDocs, run the adapter preflight in `references/kdocs.md`.

### 5. Run the capture state machine

For each paginated target, execute every transition in order:

```text
locate target → activate/select target → wait for stable page state → verify current page
→ screenshot → crop → detect duplicate → register manifest → next target
```

Apply these guards:

1. Poll the page number or stable label; do not use a fixed short wait. Default to a 15-second maximum, 250 ms polling, two stable reads, and at most three activation or screenshot retries unless site evidence justifies a different bound.
2. Require the observed page number to equal the target. During sequential capture, require it to differ from the previously registered page. If the current page number did not change, never save the screenshot.
3. Require the main image or canvas to have non-zero dimensions and the browser to be in the expected reader state.
4. Dismiss only nonessential overlays that obstruct the document. Do not remove attribution or watermarks.
5. Prefer an element screenshot when it is reliable for that reader. Fall back to a normal viewport screenshot plus local crop when the page is canvas-based or element capture is unstable.
6. Use PNG unless file size becomes impractical; when the user explicitly prioritizes fidelity over size, keep PNG and do not downsample.
7. If crop bounds are missing or abnormal, preserve the raw screenshot under a diagnostic directory, do not register it, and stop for review.
8. Check the cropped screenshot hash before registration. On any duplicate, stop immediately; never continue producing repeated files.

Get `next_page` from `archive.py status` and save or stage the validated screenshot as:

```text
<archive-directory>/pages/page-0001.png
```

After each successful screenshot, register it immediately:

```text
python scripts/archive.py add --archive <archive-directory> --file <screenshot-path> --source-url <current-page-url> --label <visible-page-number-or-scroll-label>
```

If `add` reports `duplicate: true`, stop. Do not advance the counter or bypass duplicate detection during an automated batch.

### 6. Turn pages without losing progress

After registering a page, activate Next or scroll to the next position. Confirm at least one of these changed before capturing again:

- visible page number or label;
- page/slide content in the accessibility snapshot;
- stable scroll position for a continuous document with no page number.

For paginated readers, scroll position alone is never proof of a page change. Stop when the Next control is disabled/absent, the last page indicator is reached, scrolling no longer advances, or the user-specified range is complete. Also stop on a page-state timeout, wrong selection, unloaded browser state, crop anomaly, or duplicate screenshot.

For long jobs, provide concise progress updates at sensible intervals. Because every page is registered immediately, an interruption should remain resumable.

After any interruption, run `archive.py status` and resume from manifest `next_page`; never infer progress from filenames or browser position.

### 7. Correct a registered page safely

If visual review finds one bad registered screenshot, capture and validate the corrected page, then replace it without renumbering:

```text
python scripts/archive.py replace --archive <archive-directory> --page <N> --file <corrected-screenshot> --source-url <current-page-url> --label <visible-page-label>
```

The replacement must not duplicate another registered page. Re-run verification and finalization afterward.

### 8. Verify and finalize

Run:

```text
python scripts/archive.py verify --archive <archive-directory>
python scripts/archive.py finalize --archive <archive-directory>
```

Do not finalize if verification reports missing or changed files. Report the archive path, number of saved pages, whether it is complete, and any pages that need manual review. The primary study entry point is `viewer.html`; `manifest.json` preserves provenance and progress.

### 9. Build optional PDF output

When the user requests PDF output, build it from the finalized screenshot archive instead of reopening or recapturing the website:

```text
python scripts/build_pdf.py --archive <archive-directory>
```

Use `--output <file.pdf>` for a specific destination. If a PDF already exists and the user wants to rebuild it after correcting a page, use `--replace`.

Apply these invariants:

1. Treat the registered page images and manifest as the source of truth; the PDF is a reproducible derivative.
2. Require the archive to be finalized and pass file, hash, duplicate, and sequential page-number verification before writing PDF data.
3. Write to a temporary PDF first. Publish the destination only after the temporary file has the expected page count and every PDF page contains an image object.
4. On failure, remove only the temporary output and preserve any existing valid PDF.
5. Do not install missing PDF dependencies automatically. Report that the active Python runtime requires ReportLab and pypdf.
6. Report the final path, page count, file size, SHA-256, and DPI.

After replacing any registered screenshot, re-run archive verification and rebuild the PDF. Never treat a previously generated PDF as proof that the current manifest is valid.

## Partial requests

- For a page range, capture only that range and include the range in labels.
- If the user asks only for screenshots, still initialize and register an archive so numbering and resume behavior remain reliable.
- If the user asks only for PDF, still create and verify the screenshot archive first; do not use PDF output to bypass the capture state machine.
- If browser automation cannot operate a control because trusted input is required, ask the user to click it manually and continue from the resulting page.
- If capture quality is unreadable, retry at a larger browser zoom or capture smaller regions rather than silently accepting poor images.
- Never register an AI-upscaled or conventionally enlarged image as the source screenshot. Preserve it only as an optional derivative beside the verified original.
