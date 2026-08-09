# KDocs capture adapter

Use this adapter only for `kdocs.cn` readers. These rules were validated on a paginated KDocs document; do not apply the selectors or screenshot restrictions globally.

## Verified reader signals

- Read the current and total page count from `.page-info span`, whose text contains `current/total`.
- Treat `.canvas-unit` as the selected page, not necessarily the page nearest the scroll position.
- Hide `.image-selection-border` only when it obstructs capture. Preserve attribution, watermarks, and document content.

Selectors may change. If any selector is absent or ambiguous, stop and inspect the current DOM instead of guessing.

## Mandatory preflight

1. Detect the total page count from `.page-info span`.
2. Capture raw viewport screenshots for page 1, page 2, and a different representative page containing a substantial image.
3. Visually confirm that each status page number matches its picture and that each crop is complete.
4. Run `scripts/kdocs_adapter.py preflight` with the three raw screenshots, observed page numbers, total count, and both visual confirmation flags.
5. Give the user the command's `human_report`. Do not start bulk capture unless it reports `passed: true`.

Example shape:

```text
python scripts/kdocs_adapter.py preflight --archive <archive> --total-pages <N> --representative-page <R> --sample 1:1:<raw-1> --sample 2:2:<raw-2> --sample <R>:<R>:<raw-R> --confirm-page-match --confirm-crop-complete
```

The adapter crops with the 95th-percentile white-boundary signal that succeeded on both ordinary text pages and a large dark-image page. Three cropped hashes must be different.

## Optional high-fidelity profile

Use this profile only when the user explicitly prioritizes source quality over file size. It was validated on a portrait KDocs reader containing SVG text and a large dark raster image; keep the thresholds configurable for other documents.

1. Prefer PNG and target `deviceScaleFactor: 3` through `Emulation.setDeviceMetricsOverride`.
2. Enlarge the virtual viewport only enough for exactly one target `.canvas-unit` to fit completely. Do not use `captureBeyondViewport:true`.
3. Activate the target page, poll until its page number is stable, then run:

```text
python scripts/kdocs_adapter.py geometry-js --expected-page <N> --previous-page <N-1> --min-page-width 2200 --min-page-height 3000
```

4. Execute the returned read-only JavaScript immediately before capture. Continue only when it reports `ok:true`, exactly one complete page, the expected page number, and pixel dimensions at or above the approved minimum.
5. Take a normal viewport PNG with a new unique path for every attempt. Pass the returned `pixel_bounds` to the adapter as `LEFT,TOP,WIDTH,HEIGHT`.
6. Use the same minimum dimensions and geometry crop for page 1, page 2, and the representative image page during preflight:

```text
python scripts/kdocs_adapter.py preflight --archive <archive> --total-pages <N> --representative-page <R> --sample 1:1:<raw-1> --sample 2:2:<raw-2> --sample <R>:<R>:<raw-R> --sample-bounds 1:<bounds-1> --sample-bounds 2:<bounds-2> --sample-bounds <R>:<bounds-R> --min-page-width 2200 --min-page-height 3000 --confirm-page-match --confirm-crop-complete
```

For the validated document, DPR 3 produced `2388x3375` page images instead of approximately `1194x1688`. Do not hard-code its viewport dimensions or page bounds for another browser, document, or session.

The high-fidelity preflight stores its quality profile. Every later `process` call must provide fresh verified geometry:

```text
python scripts/kdocs_adapter.py process --archive <archive> --raw <raw-file> --expected-page <N> --observed-page <N> --previous-page <N-1> --capture-bounds LEFT,TOP,WIDTH,HEIGHT --label <visible-label>
```

If high-fidelity geometry is absent, ambiguous, clipped, outside the screenshot, or below the stored minimum, stop and save the raw diagnostic without registration.

## Page state machine

For every target page, perform exactly this sequence:

1. Locate the approximate page by scrolling.
2. Activate the page by clicking visible document content. Scrolling alone is not activation.
3. Poll `.page-info span` until the target page is reported in at least two consecutive reads.
4. Verify that the reported page equals the target and, during sequential capture, differs from the previous page.
5. Hide non-document fixed UI and any `.image-selection-border` that obstructs the page. Never hide watermarks or attribution.
6. Capture the normal visible viewport.
7. Crop locally with `kdocs_adapter.py process`.
8. Let the adapter reject duplicate hashes before registration.
9. Register only after all guards pass; then read `next_page` before continuing.

Generate the bounded polling code rather than writing a fixed sleep:

```text
python scripts/kdocs_adapter.py poll-js --expected-page <N> --previous-page <N-1>
```

Run the returned JavaScript through WebBridge `evaluate`. The validated defaults are a 15-second maximum, 250 ms polling, and two stable reads. If it returns `ok:false`, stop; do not capture.

KDocs activation can require more than one click position. Use a small bounded set of relative points inside the visible page, polling after each attempt. Do not encode one absolute coordinate as universal. Stop after three activation attempts.

## Capture restrictions

- Do not use a WebBridge element screenshot of `.canvas-unit`; it intermittently hung and could keep capturing the selected enlarged page.
- Do not use CDP `captureBeyondViewport:true`; it hung in the validated environment.
- Use normal viewport `Page.captureScreenshot` with `captureBeyondViewport:false`, then crop locally.
- Retry an individual CDP screenshot request at most three times after a short pause. Stop if all attempts fail.
- Give each screenshot attempt a unique output path. A timed-out request may still write its file later; never register a file from a timed-out call, never reuse its path, and revalidate page number and geometry before retrying.
- Keep page-changing mutations separate from polling. Do not run a long JavaScript loop that repeatedly scrolls or clicks: if the client times out, page JavaScript may continue changing the reader in the background. Perform one bounded scroll or activation, then use a separate read-only polling or geometry call.
- Set the HTTP/tool timeout longer than the in-page polling bound. Client abandonment is not proof that page-side JavaScript stopped.
- Scale the page only enough to fit the current viewport, and determine and validate that scale during preflight. Do not reuse a scale from another viewport or document without rechecking it.

Process each standard-quality raw screenshot with:

```text
python scripts/kdocs_adapter.py process --archive <archive> --raw <raw-file> --expected-page <N> --observed-page <N> --previous-page <N-1> --label <visible-label>
```

For page 1, omit `--previous-page`. Never pass an observed page number that was not read from the page status at capture time.

## Failure and recovery

- Page status unchanged, wrong, missing, or timed out: stop without taking or saving a screenshot.
- Duplicate cropped hash: stop immediately. The adapter saves a diagnostic raw image and does not register the page.
- Crop detection failure or abnormal bounds: save the raw diagnostic and do not register the page.
- Use `--fallback-bounds LEFT,TOP,WIDTH,HEIGHT` only after visually validating stable viewport geometry and canonical page dimensions. The adapter still validates size, area, and portrait aspect. Never make a one-document fallback the default.
- Browser not loaded, selected page inconsistent, or document canvas has zero dimensions: stop and restore a known page state.
- WebBridge daemon unavailable: start it according to the `kimi-webbridge` skill, then retry; never stop or restart it automatically.

After interruption, run:

```text
python scripts/kdocs_adapter.py resume --archive <archive>
```

Resume only from its manifest-backed `next_page`. When all pages are present, run `kdocs_adapter.py finalize`; it requires the manifest page count to equal the preflight total and then runs archive verification before finalizing.
