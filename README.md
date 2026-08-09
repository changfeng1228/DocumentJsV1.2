# DocumentJsV1.2

DocumentJsV1.2 is a Codex skill for preserving web documents that a user is authorized to view but cannot conveniently download. It captures verified page screenshots, builds a resumable manifest, and generates an offline HTML viewer.

The KDocs adapter includes guarded page transitions, mandatory preflight checks, duplicate detection, crop diagnostics, and manifest-based resume support.

## Safety

Use this skill only for content the user can normally access and is permitted to retain. It must not bypass authentication, paywalls, DRM, CAPTCHA, watermarks, access expiry, or other technical restrictions.

## Installation

Place this repository at:

```text
$CODEX_HOME/skills/document-js-v1-2
```

The capture workflow uses Kimi WebBridge for the user's existing browser session. The bundled Python scripts require Pillow.

## Usage

Invoke the skill in Codex:

```text
Use $document-js-v1-2 to save this authorized web document as a resumable offline archive: <URL>
```

For KDocs readers, the skill automatically routes to `references/kdocs.md` and `scripts/kdocs_adapter.py`.

## Validation

Run the regression suite:

```powershell
python -m unittest discover -s scripts/tests -v
```

Validate the skill metadata with Codex's `skill-creator/scripts/quick_validate.py`.

## License

MIT. See `LICENSE`.
