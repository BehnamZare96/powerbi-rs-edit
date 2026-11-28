---
name: powerbi-rs-edit
description: Inspect and edit legacy Power BI Report Server PBIX files, including TOM measure updates, classic card duplication and adjacent matrix column ordering. Use for reusable code-first Report Server work and native Desktop RS saves.
---

# Power BI Report Server editing

Find the target Desktop RS build and locally accepted legacy package version in the project instructions or configuration. Use the installed skill's `scripts/rs.py` by absolute path and pass the machine profile with `--config` before the subcommand. Run Python 3.11+ with `-I`.

1. Use `inspect FILE --page PAGE --out INVENTORY.json` to obtain stable visual IDs and query references. For a known measure, `inspect FILE --measure NAME` shows its visual references. Run `preview FILE REQUEST.json` before any change. Use the [request reference](references/workflow.md) for JSON fields and exact commands.
2. Run `doctor`, `prepare FILE REQUEST.json --run NEW_DIRECTORY` and `open NEW_DIRECTORY`. These copy the source, verify the local Desktop build and bind the work to its process. Use one Desktop RS instance. Keep each working run private.
3. Run `model RUN` for TOM changes. Run `dependencies RUN` when a dependency graph is needed. A second `model RUN` on the same edits should report zero changes. Use the local details file for diagnostics and keep result values out of the conversation.
4. If preview shows pending UI operations, use `scripts/ui.mjs` with Computer Use in `node_repl`. Use the [Desktop recipes](references/workflow.md#desktop-steps) to select controls from fresh observations. Reuse the same wrapper for native Save As. One task can share one working session and one save.
5. Close the saved copy. Run `open-output RUN` and `verify RUN`; visually check the report after reopening, close without saving any review changes, and run `finalize RUN`. The file remains [NV] until verified on the target Report Server.

Use legacy `Report/Layout` with a Desktop RS build matching the destination. Keep the source hash and existing deliverables intact. Treat a validation failure as a failed candidate and use a fresh run when making corrections. If Computer Use is unavailable, the offline and TOM phases still work. Perform the planned visual edits and Save As in Desktop RS before verification.
