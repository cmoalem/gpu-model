.pragma library

// THE WHOLE FILE, with the friendly-name table filled in — from the box this
// project was written on. Copy it over Model.js to get labels like these;
// the shipped Model.js is the same file with `var toggles = []`.
//
// Every entry is optional, and `model` is only a fallback: what an engine
// actually serves comes from `gpu-model --help`, and what is running comes from
// `gpu-model status`. A toggle with no entry still works — it shows its raw id,
// which is the same thing you type.
var toggles = [
  { id: "exl3",       label: "EXL3 27B",             model: "qwen3.8-27b-exl3-4.0bpw",                    note: "4.0 bpw, self-calibrated" },
  { id: "exl3-abl",   label: "EXL3 27B abliterated", model: "huihui-qwen3.8-27b-abliterated-exl3-4.0bpw", note: "4.0 bpw" },
  { id: "strata",     label: "Flash-Next IQ3_S",     model: "qwen3.8-flash-next-iq3_s",                   note: "262k, keeps a conversation cache" },
  { id: "maya",       label: "Maya Inkling",         model: "inkling-2-mini",                             note: "NVFP4, 262k" },
  { id: "qwen4",      label: "Qwen4 35B",            model: "qwen4-35b-a3b-iq4_xs",                       note: "UD-IQ4_XS, MTP, 262k" },
  { id: "qwen4-loop", label: "Qwen4 35B Loop",       model: "qwen4-35b-a3b-ud-iq4_xs",                    note: "same weights, Loop 2 steps, no MTP" },
  { id: "balanced",   label: "Qwen4 35B Balanced",   model: "qwen4-35b-a3b-balanced",                     note: "Strata Balanced" },
  { id: "tensorfold", label: "Qwen4 35B TensorFold", model: "Qwen4-35B-A3B-3.20bpw",                      note: "boot default, FITQ 3.20bpw, 262k" }
]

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
