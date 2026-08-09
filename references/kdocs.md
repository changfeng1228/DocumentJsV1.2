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
- Scale the page only enough to fit the current viewport, and determine and validate that scale during preflight. Do not reuse a scale from another viewport or document without rechecking it.

Process each raw screenshot with:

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
