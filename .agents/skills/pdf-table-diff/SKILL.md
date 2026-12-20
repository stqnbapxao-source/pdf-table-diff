---
name: pdf-table-diff
description: >-
  Use when extracting or comparing multi-page borderless PDF invoice/schedule
  tables locally with zero API keys. Do NOT use on scanned/image PDFs without a
  text layer (escalate only after exit 2 with user consent and maxTotalChargeUsd
  cap).
license: MIT
compatibility: Python >= 3.11 with pdfplumber; optional remote MCP via Streamable HTTP
metadata:
  author: StructMint
  version: "0.1.1"
---

# pdf-table-diff

Run local deterministic PDF table extraction and keyed diffs first (`$0`, offline):

```bash
pdf-table-diff extract invoice.pdf --format json
pdf-table-diff diff v1.pdf v2.pdf --key Line --format json
```

## Exit Code Contract
- `0`: Extraction succeeded or PDFs are identical.
- `1`: Differences detected (cell edits, added/removed rows, or `--fail-on-page-shift`).
- `2`: Error or scope boundary. With `--format json`, `stdout` emits `ok: false`, `error.code`, `error.boundary_reason`, `error.local_workaround_viable`, and `error.next_step`.

## Optional Cloud Escalation (Consent & Cost Gate)
Only when `--format json` exits `2` with `local_workaround_viable: false` (`SCANNED_PDF_UNSUPPORTED`, `UNSUPPORTED_PDF_LAYOUT`, `REMOTE_PDF_URL_UNSUPPORTED`):
1. Read `error.next_step` (`structmint_pdf_image_ocr_text_extractor` or `structmint_extract_diff_pdf_tables`) and [docs/CLOUD_APIFY.md](../../../docs/CLOUD_APIFY.md).
2. Ask user confirmation of target PDF/URL, estimated cost (`$0.0025`/OCR page or `$0.006`/PDF), and `maxTotalChargeUsd` (`0.01` trial cap).
3. Never call paid MCP tools without explicit approval.
