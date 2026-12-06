.pragma library

// Optional friendly names, keyed by the toggle ids `gpu-model --help` prints.
// Only naming lives here: what is running comes from `gpu-model status` and
// what each engine serves comes from the CLI's own table, so an engine added
// to the box shows up (under its own id) without touching this file.
//
// A toggle with no entry still works — it just shows its raw id, which is the
// same thing you would type. Add entries to taste (see examples/Model.js):
//
//   { id: "llama-7b", label: "Llama 7B", model: "", note: "" }
//
var toggles = []

// The table `gpu-model --help` prints:
//   toggle      model                       what it is            comment
//   ----------  --------------------------  --------------------  ---------
//   exl3        qwen3.8-27b-exl3-4.0bpw     EXL3 27B 4.0bpw       -
//
// Columns are separated by two or more spaces, so this parses by width, not by
// position: a long model id pushes the later columns right without breaking it.
function parseHelp(text) {
  var out = {}
  var lines = String(text || "").split("\n")
  for (var i = 0; i < lines.length; i++) {
    var line = lines[i]
    if (line.indexOf("  ") !== 0) continue
    if (line.replace(/[-\s]/g, "") === "") continue
    var cells = line.replace(/^\s+|\s+$/g, "").split(/\s{2,}/)
    if (cells.length < 3) continue
    var id = cells[0]
    if (id === "toggle" || id === "commands:" || id === "other") continue
    if (!/^[a-z0-9][\w.\-]*$/.test(id)) continue
    out[id] = { model: cells[1] || "", info: cells[2] || "", comment: cells[3] || "" }
  }
  return out
}

function byId(id) {
  for (var i = 0; i < toggles.length; i++)
    if (toggles[i].id === id) return toggles[i]
  return null
}

// `gpu-model status` prints one line per engine and a GPU summary:
//   qwen4        active     since Sun 2026-12-06 00:38:48 +04
//   23690 MiB used · 20.9 W · 52 °C
function parseStatus(text) {
  var result = { toggles: {}, gpu: "" }
  var lines = String(text || "").split("\n")
  for (var i = 0; i < lines.length; i++) {
    var line = lines[i].replace(/^\s+|\s+$/g, "")
    if (line === "") continue
    var m = line.match(/^([A-Za-z0-9][\w.\-]*)\s+(active|inactive|failed|activating|deactivating|reloading)\b\s*(?:since\s+(.*))?$/)
    if (m) {
      result.toggles[m[1]] = { state: m[2], since: m[3] || "" }
      continue
    }
    if (line.indexOf("MiB used") !== -1) result.gpu = line
  }
  return result
}
