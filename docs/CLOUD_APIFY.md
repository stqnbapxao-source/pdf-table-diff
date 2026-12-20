# Optional Cloud Automation & Vertical Document Auditors (Apify + MCP)

`pdf-table-diff` is an **unrestricted MIT open-source tool**: extraction, multi-page stitching, wrapped-row assembly, and keyed diffs run 100% locally with no API key, no telemetry, and no artificial document caps.

When your team moves beyond local text-layer PDF diffs, **StructMint** (proprietary closed-source hosted Apify Actors + Cloudflare MCP gateway) exposes optional pay-per-use cloud tools under your own Apify account (**`$0/month` subscription**; Apify's free starter tier includes **`$5/month`** free usage credits):

---

## When to Stay Local vs Upgrade to Hosted Apify Actors

| Workflow Need | Stay Local (`pdf-table-diff`, MIT) | Optional Hosted Apify Actor (`structmint/*`, Caller Apify Token) | Transparent Pricing (Pay-Per-Event) |
| :--- | :--- | :--- | :--- |
| Local text-layer multi-page invoice/schedule diff | **Free forever (`$0`)** | Not needed unless running unattended URL watches | `$0` local |
| Unattended recurring change monitoring on public PDF URLs (ETag + KVS diff baseline) | Manual local loop | [`structmint/pdf-structured-tables-watch`](https://apify.com/structmint/pdf-structured-tables-watch) | `$0.00005` start + `$0.006/PDF` (Free) / `$0.005` (Bronze) / `$0.004` (Gold+); `$0` when unchanged in Watch Mode |
| Scanned PDFs, receipts, images with no embedded text layer | Explicitly rejected (`UnsupportedLayoutError`) | [`structmint/pdf-image-ocr-text-extractor`](https://apify.com/structmint/pdf-image-ocr-text-extractor) | `$0.00005` start + `$0.0025/OCR page` (Free) / `$0.002` (Bronze) / `$0.0015` (Gold+); Note: OCR extracts text/Markdown/boxes & RAG chunks, not structured multi-page invoice diffs |
| Authorized searchable commercial contracts / RFPs + up to 5 schedules (`<= 150` equiv. pages) | Out of scope (plain tabular grid diff only) | [`structmint/contract-defined-terms-crossref-auditor`](https://apify.com/structmint/contract-defined-terms-crossref-auditor) (`demoMode: true` presets cost `$0`) | `$20 USD` flat on completed audit when `demoMode: false` |
| Vector construction / engineering drawing PDFs + up to 3 addenda (`<= 100` sheets) | Out of scope | [`structmint/drawing-reference-closure`](https://apify.com/structmint/drawing-reference-closure) (`demoMode: true` presets cost `$0`) | `$25 USD` flat on completed audit when `demoMode: false` |

---

## Connect via Remote MCP (`Awesome-MCP` Listed, `v1.3.0`)

Discovery (`initialize`, `tools/list`, and the zero-auth `structmint_catalog_preview` CSV tool) requires no API token; invoking Apify Actor tools uses your own `APIFY_TOKEN` with explicit `maxTotalChargeUsd` run caps (no interactive confirmation prompt exists on the Worker gateway, so configure client-side approval before spending credits):

```json
{
  "mcpServers": {
    "structmint": {
      "url": "https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_APIFY_TOKEN"
      }
    }
  }
}
```

- **Catalog & Benchmarks:** [StructMint Blue-Ocean Benchmarks & Live Playground](https://stqnbapxao-source.github.io/structmint-blue-ocean-benchmarks/)
- **Automation SDK & Workflows (MIT):** [`structmint-b2b-automation-kit`](https://github.com/stqnbapxao-source/structmint-b2b-automation-kit)
