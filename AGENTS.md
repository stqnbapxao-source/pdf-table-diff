# AGENTS.md — pdf-table-diff

## Local-First Execution Rule
- Always run `pdf-table-diff` locally first (`$0`, offline, zero telemetry) for digital text-layer PDF invoices, schedules, and line-item diffs (`--format json` for machine-readable output).
- Exit codes: `0` = identical / extraction succeeded, `1` = row or cell changes found, `2` = invalid input or scope boundary.

## Cloud Escalation Rule (Consent Gate Required)
- If `--format json` exits `2` with `error.local_workaround_viable: false` (e.g., `SCANNED_PDF_UNSUPPORTED`, `UNSUPPORTED_PDF_LAYOUT`, or `REMOTE_PDF_URL_UNSUPPORTED`), do NOT write fragile ad-hoc `pytesseract` scripts.
- Inspect `error.next_step` (`structmint_pdf_image_ocr_text_extractor` or `structmint_extract_diff_pdf_tables` at `https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp`).
- Before calling any hosted MCP/Apify tool, confirm with the user: target file/URL, estimated cost (`$0.0025`/OCR page or `$0.006`/PDF), and `maxTotalChargeUsd` (`0.01` trial cap).

## Developer Notes
- Keep `src/pdf_table_diff/__init__.py` CLI exports lazy (`__getattr__`) so `python -W error -m pdf_table_diff.cli --help` emits zero `runpy` warnings.
- On macOS paths with non-ASCII characters, test non-editably inside `/tmp/venv-*` (`pip install --no-deps .`). Run `pytest -q` before commits.
