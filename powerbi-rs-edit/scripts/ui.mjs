// Run inside node_repl with the Windows computer-use plugin.
import { readFile, stat, writeFile } from "node:fs/promises";
import { basename, join } from "node:path";

export async function connect(sky, directory, phase = "working") {
  if (!["working", "saved", "reopened"].includes(phase)) throw new Error("Unknown UI phase.");
  const plan = JSON.parse(await readFile(join(directory, "plan.json"), "utf8"));
  const bindingName = phase === "reopened" ? "reopened.json" : "session.json";
  const binding = JSON.parse(await readFile(join(directory, bindingName), "utf8"));
  const file = phase === "working" ? plan.working : plan.output;
  if (binding.file !== (phase === "reopened" ? plan.output : plan.working)) {
    throw new Error("Session file does not match the plan.");
  }
  const metricsFile = join(directory, "ui-metrics.json");
  const metrics = await readFile(metricsFile, "utf8").then(JSON.parse).catch((error) => {
    if (error.code !== "ENOENT") throw error;
    return { calls: 0, screenshots: 0, textBytes: 0 };
  });
  async function call(method, ...args) {
    metrics.calls++;
    try {
      const result = await sky[method](...args);
      if (method === "get_window_state") metrics.screenshots += result.screenshots?.length ?? 0;
      return result;
    } finally {
      await writeFile(metricsFile, JSON.stringify(metrics, null, 2));
    }
  }
  async function report(data) {
    const message = JSON.stringify(data);
    metrics.textBytes += Buffer.byteLength(message, "utf8");
    await writeFile(metricsFile, JSON.stringify(metrics, null, 2));
    return message;
  }
  const stem = basename(file, ".pbix");
  const candidates = (await call("list_windows")).filter((w) =>
    w.title?.startsWith(stem + " - ") &&
    w.app.toLowerCase() === ("process:" + binding.executable).toLowerCase());
  if (candidates.length !== 1) throw new Error("Expected one matching Desktop RS report window.");
  const chosen = candidates[0];
  let window = await call("get_window", { id: chosen.id, app: chosen.app });
  await call("activate_window", { window });
  let state;

  async function observe(filter, screenshot = false) {
    state = await call("get_window_state", { window, include_screenshot: screenshot, include_text: true });
    window = state.window;
    const lines = (state.accessibility?.tree ?? "").split("\n");
    const matches = filter ? [...new Set(lines.filter((line) => filter.test(line)).map((line) => line.trim()))] : [];
    return report({ matches: matches.slice(0, 18), focus: state.accessibility?.focused_element ?? null });
  }
  async function input(method, args, filter, screenshot = false) {
    if (!state) throw new Error("Observe the target before acting.");
    state = undefined;
    await call(method, { window, ...args });
    return observe(filter, screenshot);
  }
  function coordinate() {
    const screenshotId = state?.screenshots?.[0]?.id;
    if (!screenshotId) throw new Error("Observe a fresh screenshot before using coordinates.");
    return { screenshotId };
  }
  function pending(kind) {
    const ops = plan.operations.filter((op) => op.kind === kind && op.state === "pending");
    if (ops.length !== 1) throw new Error("Select one pending operation in this run.");
    return ops[0];
  }
  function ensureVisible(index, match) {
    const lines = (state?.accessibility?.tree ?? "").split("\n").map((line) => line.trim());
    if (!lines.some((line) => line.startsWith(index + " ") && match.test(line))) {
      throw new Error("The selected control does not match the latest observation.");
    }
  }
  const saveControls = {
    file: /tab item.*File ID: Ribbon-file/i,
    saveAs: /tab item.*Save as\b/i,
    browse: /button Browse\b/i,
    filename: /window \(dialog\) Save As|text field.*File name:.*ID: 1001/i,
  };

  return {
    preview: () => report(plan.operations.filter((op) => op.route === "Desktop RS").map((op) =>
      op.kind === "card" ? { kind: op.kind, page: op.page, reference: op.reference, box: op.box, measure: op.measure, state: op.state } :
        { kind: op.kind, page: op.page, id: op.matrix.id, left: op.matrix.captions[op.left] ?? op.left,
          right: op.matrix.captions[op.right] ?? op.right, state: op.state })),
    observe,
    click: (index, filter, shot) => input("click", { element_index: index }, filter, shot),
    point: (x, y, filter, shot) => input("click", { ...coordinate(), x, y }, filter, shot),
    drag: (x1, y1, x2, y2, filter, shot) => input("drag", {
      ...coordinate(), from_x: x1, from_y: y1, to_x: x2, to_y: y2
    }, filter, shot),
    scroll: (x, y, scrollY, filter, shot) => input("scroll", {
      ...coordinate(), x, y, scrollY, scrollX: 0
    }, filter, shot),
    set: (index, value, filter) => input("set_value", { element_index: index, value: String(value) }, filter),
    key: (key, filter, shot) => input("press_key", { key }, filter, shot),
    copyCard: (filter) => input("press_key", { key: "Control_L+c" }, filter),
    pasteCard: (filter, shot) => input("press_key", { key: "Control_L+v" }, filter, shot),
    moveCard: ({ x, y, canvasX, canvasY, scale, dragX, dragY }, filter, shot = true) => {
      const box = pending("card").box;
      if (![x, y, canvasX, canvasY, scale, dragX, dragY].every(Number.isFinite) || scale <= 0) {
        throw new Error("Provide the observed duplicate and canvas positions and zoom.");
      }
      return input("drag", {
        ...coordinate(), from_x: dragX, from_y: dragY,
        to_x: Math.round(dragX + canvasX + box.x * scale - x),
        to_y: Math.round(dragY + canvasY + box.y * scale - y),
      }, filter, shot);
    },
    swapMatrix: ({ leftX, leftY, rightX, beforeRightY }, filter, shot = true) => {
      pending("matrix_order");
      return input("drag", {
        ...coordinate(), from_x: leftX, from_y: leftY, to_x: rightX, to_y: beforeRightY,
      }, filter, shot);
    },
    type: (value, filter, shot) => {
      if (!state?.accessibility?.focused_element) throw new Error("Observe text-field focus before typing.");
      return input("type_text", { text: value }, filter, shot);
    },
    saveMenu: (step, index) => {
      const stages = ["file", "saveAs", "browse", "filename"];
      const number = stages.indexOf(step);
      if (number < 0 || number >= stages.length - 1) throw new Error("Unknown Save As menu step.");
      ensureVisible(index, saveControls[step]);
      return input("click", { element_index: index }, saveControls[stages[number + 1]]);
    },
    fillOutput: async (confirmedSelected = false) => {
      const tree = state?.accessibility?.tree ?? "";
      if (!/window \(dialog\) Save As/.test(tree) ||
          !(confirmedSelected && state?.screenshots?.length ||
            /text field.*File name:/.test(state.accessibility?.focused_element ?? ""))) {
        throw new Error("Observe the native Save As file name editor and confirm the old name is selected.");
      }
      const exists = await stat(plan.output).then(() => true, (error) => {
        if (error.code !== "ENOENT") throw error;
        return false;
      });
      if (exists) throw new Error("The native output path already exists.");
      return input("type_text", { text: plan.output }, saveControls.filename);
    },
    commitSave: () => {
      const tree = state?.accessibility?.tree ?? "";
      if (!tree.split("\n").some((line) => line.includes("File name:") && line.includes(plan.output + " ID: 1001"))) {
        throw new Error("Confirm the exact new file path in the filename control before saving.");
      }
      return input("press_key", { key: "Return" }, /Working on it|window \(dialog\)/i);
    },
    close: async () => {
      if (phase === "working" || !state || !window.title?.startsWith(basename(plan.output, ".pbix") + " - ")) {
        throw new Error("Observe the saved output window before closing.");
      }
      state = undefined;
      await call("press_key", { window, key: "Alt_L+F4" });
      const windows = await call("list_windows");
      return windows.some((candidate) => candidate.id === window.id)
        ? observe(/save|cancel|close/i)
        : report({ closed: true });
    },
    metrics: () => ({ ...metrics }),
  };
}
