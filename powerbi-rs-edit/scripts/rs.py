"""Inspect, plan and verify edits to legacy Power BI Report Server reports."""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


SCRIPT = Path(__file__).resolve().parent
ROOT = SCRIPT.parents[1]
BOX = ("x", "y", "width", "height")
MEASURE_FIELDS = {"expression", "formatString", "description", "expected_number"}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def decoded(raw):
    encoding = "utf-16-le" if raw.startswith(b"\xff\xfe") or raw[1:2] == b"\0" else "utf-8-sig"
    return raw.decode(encoding).lstrip("\ufeff")


def nested(owner, key, default):
    value = owner.get(key, default)
    return json.loads(value) if isinstance(value, str) else value


def package(path, crc=False):
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if len(names) != len(archive.namelist()):
            raise ValueError("ZIP contains duplicate entries.")
        metadata = json.loads(decoded(archive.read("Metadata")))
        facts = {
            "release": metadata.get("CreatedFromRelease"),
            "edition": metadata.get("CreatedFrom"),
            "version": decoded(archive.read("Version")).strip(),
            "legacy": "Report/Layout" in names,
            "pbir": any(name.startswith("Report/definition/") for name in names),
        }
        if crc and (bad := archive.testzip()):
            raise ValueError(f"Invalid ZIP CRC for {bad}.")
        return facts


def require_legacy(facts):
    if not facts["legacy"] or facts["pbir"] or facts["edition"] != "OnPrem":
        raise ValueError("Expected an OnPrem PBIX with only legacy Report/Layout.")


def match_target(facts, cfg):
    require_legacy(facts)
    if (facts["release"], facts["version"]) != (cfg["server_release"], cfg["package_version"]):
        raise ValueError("Report release or package version differs from the configured target.")


def layout(path):
    with zipfile.ZipFile(path) as archive:
        return json.loads(decoded(archive.read("Report/Layout")))


def page_rows(report):
    return report["sections"]


def visual_info(container):
    config = nested(container, "config", {})
    visual = config.get("singleVisual", {})
    selected = visual.get("prototypeQuery", {}).get("Select", [])
    title = (visual.get("vcObjects", {}).get("title") or [{}])[0]
    title = title.get("properties", {}).get("text", {}).get("expr", {}).get("Literal", {}).get("Value", "")
    return {
        "id": config["name"], "type": visual.get("visualType"),
        "title": title.removeprefix("'").removesuffix("'").replace("''", "'"),
        "box": {key: round(container[key], 2) for key in BOX},
        "fields": [item["Name"] for item in selected],
        "measures": [item["Measure"]["Property"] for item in selected if "Measure" in item],
        "values": [p["queryRef"] for p in visual.get("projections", {}).get("Values", [])],
        "captions": {key: item["displayName"] for key, item in visual.get("columnProperties", {}).items()
                     if "displayName" in item},
        "filters": len(nested(container, "filters", [])),
    }


def choose(candidates, selector):
    if not isinstance(selector, dict) or not selector or selector.keys() - {"id", "type", "title", "measure"}:
        raise ValueError("Visual selector must contain id, type, title or measure.")
    matches = [v for v in candidates if all(
        (value in v["measures"] if key == "measure" else v[key] == value)
        for key, value in selector.items())]
    if len(matches) != 1:
        raise ValueError(f"Expected one visual for {selector}. Matched IDs: {[v['id'] for v in matches]}")
    return matches[0]


def choose_page(report, name):
    matches = [p for p in page_rows(report) if name in (p["name"], p["displayName"])]
    if len(matches) != 1:
        raise ValueError(f"Expected one page for {name}. Matched IDs: {[p['name'] for p in matches]}")
    return matches[0]


def overlaps(first, second):
    return (first["x"] < second["x"] + second["width"] and
            second["x"] < first["x"] + first["width"] and
            first["y"] < second["y"] + second["height"] and
            second["y"] < first["y"] + first["height"])


def plan_ops(report, request):
    ops = []
    targets = set()
    pending_boxes = {}
    if request.get("schema") != 1 or not request.get("operations"):
        raise ValueError("Expected schema 1 with at least one operation.")
    for op in request["operations"]:
        kind = op["kind"]
        if kind == "measure":
            if set(op) - (MEASURE_FIELDS | {"kind", "table", "name"}) or not MEASURE_FIELDS.intersection(op):
                raise ValueError("Unknown or missing measure properties.")
            for key in {"table", "name", "expression", "formatString", "description"}:
                if key in op and not isinstance(op[key], str):
                    raise ValueError(f"{key} must be text.")
            if "expected_number" in op and (type(op["expected_number"]) not in (int, float)
                                             or not math.isfinite(op["expected_number"])):
                raise ValueError("expected_number must be a finite number.")
            target = ("measure", op["table"].casefold(), op["name"].casefold())
            result = {**op, "route": "TOM", "state": "check-live"}
        else:
            page = choose_page(report, op["page"])
            candidates = [visual_info(v) for v in page["visualContainers"]]
            if kind == "card":
                reference = choose(candidates, op["reference"])
                if reference["type"] != "card" or len(reference["values"]) != 1:
                    raise ValueError("Expected a classic one-value card as reference.")
                if reference["filters"]:
                    raise ValueError("Reference card has visual-level filters. Use an unfiltered card.")
                box = {**reference["box"], **op["position"]}
                if set(box) != set(BOX) or any(type(v) not in (int, float) or not math.isfinite(v) for v in box.values()):
                    raise ValueError("Invalid card position.")
                if (min(box["x"], box["y"]) < 0 or min(box["width"], box["height"]) <= 0 or
                        box["x"] + box["width"] > page["width"] or box["y"] + box["height"] > page["height"]):
                    raise ValueError("Card is outside the page.")
                field = f"{op['table']}.{op['measure']}"
                existing = [v for v in candidates if v["type"] == "card" and v["values"] == [field]]
                if len(existing) > 1:
                    raise ValueError(f"Card target is ambiguous. IDs: {[v['id'] for v in existing]}")
                if existing and any(abs(existing[0]["box"][key] - box[key]) > 2 for key in BOX):
                    raise ValueError(f"Existing card {existing[0]['id']} uses the measure at a different position.")
                if not existing and any(overlaps(box, v["box"]) for v in candidates):
                    raise ValueError("Requested card position overlaps an existing visual.")
                if existing:
                    by_id = {nested(v, "config", {})["name"]: v for v in page["visualContainers"]}
                    current = existing[0]
                    if current["id"] == reference["id"] or current["filters"] or (
                        card_style(by_id[current["id"]]) != card_style(by_id[reference["id"]])
                    ):
                        raise ValueError(f"Existing card {current['id']} differs from the requested copy.")
                else:
                    other_boxes = pending_boxes.setdefault(page["name"], [])
                    if any(overlaps(box, other) for other in other_boxes):
                        raise ValueError("Requested card position overlaps another planned card.")
                    other_boxes.append(box)
                target = (page["name"], "card", field)
                result = {**op, "reference": reference, "field": field, "box": box,
                          "state": "already" if existing else "pending"}
            elif kind == "matrix_order":
                matrix = choose(candidates, op["matrix"])
                if matrix["type"] != "pivotTable":
                    raise ValueError("Expected a matrix (pivotTable).")
                left, right = op["left"], op["right"]
                order = matrix["values"]
                if left == right or order.count(left) != 1 or order.count(right) != 1:
                    raise ValueError("Both distinct query references must occur once in matrix Values.")
                indexes = order.index(left), order.index(right)
                if abs(indexes[0] - indexes[1]) != 1:
                    raise ValueError("This operation requires adjacent columns.")
                desired = order.copy()
                desired[min(indexes)], desired[max(indexes)] = left, right
                target = (page["name"], matrix["id"])
                result = {**op, "matrix": matrix, "desired": desired,
                          "state": "already" if desired == order else "pending"}
            else:
                raise ValueError(f"Unknown operation: {kind}")
            result.update(page_id=page["name"], page=page["displayName"], route="Desktop RS")
        if target in targets:
            raise ValueError(f"Duplicate operation on {target}.")
        targets.add(target)
        ops.append(result)
    return ops


def desktop(mode, cfg_file, **arguments):
    if os.name != "nt":
        raise ValueError("This command requires Windows PowerShell and Desktop RS.")
    command = ["powershell.exe", "-NoProfile", "-File", str(SCRIPT / "desktop.ps1"),
               "-Mode", mode, "-Config", str(cfg_file)]
    for key, value in arguments.items():
        command.extend([f"-{key}", str(value)])
    job = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", check=False)
    if job.returncode:
        raise ValueError(job.stderr.strip() or job.stdout.strip())
    return json.loads(job.stdout)


def stable_visual(container, reorder=False):
    # Desktop regenerates query/dataTransforms and writes model-dependent cache objects.
    config = copy.deepcopy(nested(container, "config", {}))
    for visual_layout in config.get("layouts", []):
        visual_layout.get("position", {}).pop("z", None)
    visual = config.get("singleVisual", {})
    if reorder:
        visual["projections"]["Values"].sort(key=lambda p: p["queryRef"])
        visual["prototypeQuery"]["Select"].sort(key=lambda s: s["Name"])
    return {
        "config": config, "filters": nested(container, "filters", []),
        "geometry": {key: container.get(key) for key in (*BOX, "tabOrder")},
    }


def card_style(container):
    visual = nested(container, "config", {})["singleVisual"]
    return [visual.get(key, {}) for key in ("objects", "vcObjects")]


def clean_config(owner, root=False):
    config = nested(owner, "config", {})
    if root:
        config.pop("activeSectionIndex", None)
    return config


def verify_layout(before, after, plan):
    edited_matrix = {o["matrix"]["id"] for o in plan if o["kind"] == "matrix_order"}
    if nested(before, "filters", []) != nested(after, "filters", []) or clean_config(before, True) != clean_config(after, True):
        raise ValueError("Report settings or filters changed.")
    if [p["name"] for p in page_rows(before)] != [p["name"] for p in page_rows(after)]:
        raise ValueError("Page inventory or order changed.")
    new_cards = {}
    for op in plan:
        if op["kind"] == "card" and op["state"] == "pending":
            page = choose_page(after, op["page_id"])
            by_id = {visual_info(v)["id"]: v for v in page["visualContainers"]}
            matches = [v for v in map(visual_info, by_id.values())
                       if v["type"] == "card" and v["values"] == [op["field"]]]
            if len(matches) != 1:
                raise ValueError(f"Expected one new card bound to {op['field']}.")
            card = matches[0]
            if card["filters"] or card_style(by_id[card["id"]]) != card_style(by_id[op["reference"]["id"]]):
                raise ValueError("The new card's formatting or filters differ from the intended copy.")
            new_cards.setdefault(op["page_id"], set()).add(card["id"])
    for old, new in zip(page_rows(before), page_rows(after)):
        for key in ("name", "displayName", "width", "height", "displayOption", "ordinal"):
            if old.get(key) != new.get(key):
                raise ValueError(f"Page {old['name']} changed {key}.")
        if clean_config(old) != clean_config(new) or nested(old, "filters", []) != nested(new, "filters", []):
            raise ValueError(f"Page {old['name']} settings, interactions or filters changed.")
        prior = {visual_info(v)["id"]: v for v in old["visualContainers"]}
        current = {visual_info(v)["id"]: v for v in new["visualContainers"]}
        if set(current) - new_cards.get(old["name"], set()) != set(prior):
            raise ValueError(f"Unexpected visual inventory on {old['name']}.")
        old_stack = sorted(prior, key=lambda key: prior[key].get("z", 0))
        new_stack = sorted((key for key in current if key in prior), key=lambda key: current[key].get("z", 0))
        if old_stack != new_stack:
            raise ValueError(f"Relative visual stacking changed on {old['name']}.")
        for key, visual in prior.items():
            a, b = stable_visual(visual, key in edited_matrix), stable_visual(current[key], key in edited_matrix)
            differences = [k for k in a if a[k] != b[k]]
            if differences:
                raise ValueError(f"Unexpected change on visual {key}: {', '.join(differences)}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("doctor")
    inspect = commands.add_parser("inspect")
    inspect.add_argument("report", type=Path)
    inspect.add_argument("--page")
    inspect.add_argument("--measure")
    inspect.add_argument("--out", type=Path)
    for action in ("preview", "prepare"):
        cmd = commands.add_parser(action)
        cmd.add_argument("report", type=Path)
        cmd.add_argument("changes", type=Path)
        cmd.add_argument("--run", type=Path, required=action == "prepare")
    for action in ("open", "model", "open-output", "verify", "finalize", "dependencies"):
        commands.add_parser(action).add_argument("run", type=Path)
    args = parser.parse_args()
    cfg_file = args.config.resolve()
    action = args.action
    if action == "doctor":
        cfg = read(cfg_file)
        result = desktop(action, cfg_file)
        if cfg.get("reference"):
            reference = (cfg_file.parent / cfg["reference"]).resolve()
            match_target(package(reference, crc=True), cfg)
            result["reference_sha256"] = digest(reference)
        return result | {"server_release": cfg["server_release"], "package_version": cfg["package_version"],
                         "python": sys.version.split()[0]}
    if action == "inspect":
        path = args.report.resolve()
        facts = package(path, crc=True)
        require_legacy(facts)
        report = layout(path)
        pages = [choose_page(report, args.page)] if args.page else page_rows(report)
        summary = []
        for page in pages:
            visuals = [visual_info(v) for v in page["visualContainers"]]
            if args.measure:
                visuals = [v for v in visuals if args.measure in v["measures"]]
            interactions = clean_config(page).get("relationships", [])
            result_page = {
                "page": page["displayName"], "id": page["name"], "visuals": len(visuals),
                "filters": len(nested(page, "filters", [])),
                "interactions": len(interactions),
                **({"matches": visuals} if args.measure or args.out else {}),
            }
            if args.out:
                result_page["interaction_details"] = interactions
            summary.append(result_page)
        result = facts | {"sha256": digest(path), "filters": len(nested(report, "filters", [])), "pages": summary}
        if args.out:
            write(args.out, result)
            return {"details": str(args.out.resolve()), "pages": len(summary)}
        return result
    if action in ("preview", "prepare"):
        source = args.report.resolve()
        facts = package(source)
        require_legacy(facts)
        operations = plan_ops(layout(source), read(args.changes))
        report = [{"kind": o["kind"], "route": o["route"], "state": o["state"],
                   "target": o.get("name") or o.get("field") or o["matrix"]["id"]} for o in operations]
        if action == "preview":
            return {"operations": report}
        if not source.is_file() or source.suffix.lower() != ".pbix":
            raise ValueError("Expected a source PBIX file.")
        match_target(package(source, crc=True), read(cfg_file))
        run = args.run.resolve()
        run.mkdir(parents=True, exist_ok=False)
        working = run / f"{run.name}-working.pbix"
        source_hash = digest(source)
        shutil.copyfile(source, working)
        if digest(working) != source_hash:
            raise ValueError("Working copy differs from source.")
        write(run / "plan.json", {"source": str(source), "source_sha256": source_hash,
                                 "working": str(working), "output": str(run / f"{run.name}-saved.pbix"),
                                 "config": str(cfg_file), "operations": operations})
        return {"plan": str(run / "plan.json"), "operations": report}

    run = args.run.resolve()
    plan_file = run / "plan.json"
    plan = read(plan_file)
    cfg_file = Path(plan["config"])
    output = Path(plan["output"])
    if action in ("open", "open-output"):
        file, session = (plan["working"], run / "session.json") if action == "open" else (output, run / "reopened.json")
        if action == "open-output":
            desktop("wait", cfg_file, report=output)
            match_target(package(output, crc=True), read(cfg_file))
        elif digest(file) != plan["source_sha256"]:
            raise ValueError("Working file no longer matches the initial copy. Make a new run.")
        return desktop("open", cfg_file, report=file, session=session)
    if action in ("model", "dependencies"):
        return desktop(action, cfg_file, session=run / "session.json", plan=plan_file,
                       details=run / f"{action}-details.json")
    if action == "finalize":
        verified = read(run / "verification.json")
        if digest(output) != verified["sha256"] or digest(plan["source"]) != plan["source_sha256"]:
            raise ValueError("The output or source hash changed after validation.")
        return verified | {"hashes_stable": True}
    match_target(package(output, crc=True), read(cfg_file))
    after = layout(output)
    if digest(plan["source"]) != plan["source_sha256"] or digest(plan["working"]) != plan["source_sha256"]:
        raise ValueError("The source or working copy was modified on disk.")
    verify_layout(layout(plan["source"]), after, plan["operations"])
    recheck = plan_ops(after, {"schema": 1, "operations": [
        {**o, "reference": {"id": o["reference"]["id"]}} if o["kind"] == "card" else
        {**o, "matrix": {"id": o["matrix"]["id"]}} if o["kind"] == "matrix_order" else
        {k: v for k, v in o.items() if k not in ("state", "route")}
        for o in plan["operations"]
    ]})
    if any(o["state"] == "pending" for o in recheck):
        raise ValueError("One or more visual edits are missing in the saved file.")
    health = desktop("check", cfg_file, session=run / "reopened.json", plan=plan_file,
                     details=run / "reopened-model.json")
    result = {"file": str(output), "sha256": digest(output), "package": package(output),
              "layout_verified": True, "pending_visual_edits": 0, "health": health, "server": "[NV]"}
    write(run / "verification.json", result)
    return result


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
