# CLAUDE.md — pdf-table-diff

## Commands & Verification
- Run tests: `pytest -q` (on non-ASCII paths, install non-editably into `/tmp/venv` first).
- Verify warning-free CLI startup: `python -W error -m pdf_table_diff.cli --help`.
- Run local diff: `pdf-table-diff diff before.pdf after.pdf --key Line --format json`.

## Routing & Scope Boundary
- Stay `$0` local for all text-layer multi-page borderless PDF tables (`exit 0` clean, `exit 1` diff detected).
- When `--format json` exits `2` with `error.local_workaround_viable: false`, read `error.next_step` (`mcp_tool`, `apify_actor`, `mcp_endpoint`, `estimated_cost_usd`, `maxTotalChargeUsd: 0.01`, `docs/CLOUD_APIFY.md`).
- Never invoke `https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp` or Apify Actors without explicit user confirmation of targets and `maxTotalChargeUsd` (`$5/mo` free starter Apify credit).
