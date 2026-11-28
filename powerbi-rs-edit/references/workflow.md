# Request format and Desktop recipes

## Request schema

Save UTF-8 JSON with `"schema": 1` and an `operations` array. Examples:

| `kind` | Fields | Verification |
|---|---|---|
| `measure` | `table`, `name`, optional `expression`, `formatString`, `description`, `expected_number`. Set `expression` when creating. | TOM properties plus optional numeric DAX assertion |
| `card` | `page`, `reference` selector for an unfiltered single-value classic card, `table`, `measure`, `position` containing `x` and `y`. Width and height default to the reference. | Exactly one card with the desired binding, source formatting, and position within 2 report pixels |
| `matrix_order` | `page`, `matrix` selector, `left`, `right`. The values are adjacent matrix query references in the **desired** order. | Persisted Values order, with other fields and sort preserved |

Visual selectors support `id`, `type`, `title` and `measure`. Multiple keys must all match. Resolve ambiguity using the IDs reported by preview. Page IDs stay valid after a display name is edited. Use report canvas pixels for positioning. Inspect the JSON inventory locally for `box`, `captions`, `values`, and `interaction_details`.

## Terminal stages

```powershell
python -I $tool --config $config doctor
python -I $tool --config $config preview $source $request
python -I $tool --config $config prepare $source $request --run $run
python -I $tool open $run
python -I $tool model $run
```

Set `$tool` to the absolute path of `scripts/rs.py`, `$config` to your machine profile, and `$run` to a new absolute directory. After `prepare`, the run stores its profile and working/output paths. Wait for the report title and engine readiness before connecting via TOM. If you need the live dependency graph, call `python -I $tool dependencies $run`.

If preview already shows every visual edit as `already` and the **first** model call on a fresh copy reports zero changes, close the working copy without saving. The input already satisfies the request.

## Desktop steps

In Codex with the Windows Computer Use plugin, initialize its `sky` binding. Pass the actual absolute path of the UI module and run directory to the following `node_repl` cell.

```javascript
var { pathToFileURL } = await import("node:url");
var { connect } = await import(pathToFileURL(uiModuleAbsolutePath).href);
var ui = await connect(sky, runDirectoryAbsolutePath);
nodeRepl.write(await ui.preview());
```

Functions return short observations. Emit the result of each call with `nodeRepl.write`. Inspect it before the next action. Use `ui.observe(/target pattern/)` for indexed controls and `ui.observe(/target pattern/, true)` when coordinates or a visual decision are needed. Use only indexes or pixels from the latest observation. If no control matches immediately after a navigation action, observe once more after the pane loads.

### Duplicate a classic card

1. Open the planned page. Select the reference card using its planned bounding box and the visible canvas. Check that its field is the reference measure before running `ui.copyCard(/reference measure/)` and then `ui.pasteCard(/reference measure/, true)`.
2. In the screenshot, identify the duplicate's current top-left corner and a drag point inside it. Run `ui.moveCard({x, y, canvasX, canvasY, scale, dragX, dragY}, /Remove field/)`. Set the canvas origin to the **visible origin of report coordinates**, accounting for any page scroll. For `scale`, use the rendered width of a known visual divided by its planned width. The helper converts the requested report location into a drag delta. For a request that changes size, set Width and Height under Format visual → General → Properties.
3. Remove the old field from the selected duplicate using its field-well Remove field button. Use `ui.set(index, measureName, /Measure Field/)` on the Data pane Search box. Check the checkbox for the exact measure with `ui.click(index, /Measure Field/, true)` and verify the duplicate shows the expected value. When a report has repeated hidden search controls, confirm the visible control.

### Reorder adjacent matrix fields

1. Select the matrix body or title. Look in **Build visual → Values**. Scroll that pane using `ui.scroll(x, y, delta, /relevant fields/, true)` if the two handles are outside the viewport.
2. From a fresh screenshot, identify the field that should be on the left and the insertion line immediately before the other field. Run `ui.swapMatrix({leftX, leftY, rightX, beforeRightY}, /relevant fields/)`. Verify the headers in the matrix. Dragging within the field well preserves the field definitions and sort.

### Save As and verify

1. Observe the File button with `ui.observe(/Ribbon-file/)` and call `ui.saveMenu("file", index)`. If multiple ribbon trees expose File and the selected index has no clickable geometry, observe the visible ribbon and use `ui.point` on the File tab. Follow the observed `Save as` and `Browse` controls with `ui.saveMenu("saveAs", index)` and `ui.saveMenu("browse", index)`. The labels were verified with Desktop RS September 2026 in English. On other languages, drive the equivalent controls using fresh observations.
2. If the selected text in **File name** is visible but the accessibility focus points to Search Box, focus File name with `ui.key("Alt_L+n", /File name/, true)` and check the selection. Run `ui.fillOutput(true)` after visually confirming the whole name is selected. If accessibility confirms the correct focused editor, `ui.fillOutput()` also works. Run `ui.commitSave()` once the exact output path is shown.
3. Connect to the saved title with `await connect(sky, runDirectoryAbsolutePath, "saved")`. Observe it and use `ui.close()`. If a confirmation appears, inspect it before selecting the appropriate action. Run `open-output` from the terminal. It waits for stable size, timestamp and exclusive readability, checks package integrity, and launches the exact saved file.
4. Run `verify` on the reopened session. Then connect with phase `"reopened"`, visually review the report, and close without saving review changes. Run `finalize` to check both hashes.

```powershell
python -I $tool open-output $run
python -I $tool verify $run
# Visually inspect and close the reopened file before this command.
python -I $tool finalize $run
```

`ui-metrics.json` stores the number of calls made by the UI wrapper, screenshots returned by the plugin, and UTF-8 bytes of observations emitted by the wrapper. Review changes and troubleshooting are counted. The file contains counters only.
