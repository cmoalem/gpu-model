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

// ---------------------------------------------------------------------------
// Picker naming — the SAME convention the Hermes Desktop picker uses
// (apps/desktop/src/lib/model-status-label.ts: modelDisplayParts /
// displayModelName), so one arm reads identically in both surfaces:
//   Strata:qwen4-35b-a3b-q6_k_xl  ->  "Strata:Qwen4 35B A3B Q6"
// Engine:model is the id the picker stores (`picker-refresh --ids`); the label
// is what the Desktop renders. Keep this in step with that file.

var VARIANT_TAGS = [
  [/-fast$/i, "Fast"],
  [/-flash$/i, "Flash"],
  [/-thinking$/i, "Thinking"],
  [/-preview$/i, "Preview"],
  [/-latest$/i, "Latest"]
]

var VENDOR_CASING = [
  [/\bDeepseek\b/g, "DeepSeek"],
  [/\bGlm\b/g, "GLM"],
  [/\bMinimax\b/g, "MiniMax"],
  [/\bOpenai\b/g, "OpenAI"],
  [/\bErnie\b/g, "ERNIE"],
  [/\bMimo\b/g, "MiMo"],
  [/\bBge\b/g, "BGE"],
  [/\bVl\b/g, "VL"],
  [/\bIt\b/g, "IT"],
  [/\bFp8\b/g, "FP8"],
  [/\bAi\b/g, "AI"]
]

// `-UD-` is dropped before display so `…-ud-iq4_xs` and `…-iq4_xs` read alike.
function modelBaseId(model) {
  var trimmed = String(model || "").replace(/^\s+|\s+$/g, "")
  var slash = trimmed.lastIndexOf("/")
  return slash >= 0 ? trimmed.slice(slash + 1) : trimmed
}

function titleCase(text) {
  return String(text).replace(/\b\w/g, function(c) { return c.toUpperCase() }).replace(/^\s+|\s+$/g, "")
}

function applyVendorCasing(text) {
  var cased = String(text).replace(/\b(a?)(\d+(?:\.\d+)?)b\b/gi, function(m, prefix, size) {
    return prefix.toUpperCase() + size + "B"
  })
  for (var i = 0; i < VENDOR_CASING.length; i++)
    cased = cased.replace(VENDOR_CASING[i][0], VENDOR_CASING[i][1])
  return cased
}

function prettifyBase(base) {
  if (/^claude-/i.test(base))
    return applyVendorCasing(titleCase(base.replace(/^claude-/i, "").replace(/(\d)-(?=\d)/g, "$1.").replace(/-/g, " ")))
  if (/^gpt-/i.test(base))
    return base.replace(/^gpt-/i, "GPT-")
  if (/^gemini-/i.test(base))
    return applyVendorCasing(titleCase(base.replace(/^gemini-/i, "Gemini ").replace(/-/g, " ")))
  return applyVendorCasing(titleCase(base.replace(/-/g, " ")))
}

// Trailing variant tag and GGUF quant, in either order.
function splitTrailingTags(base) {
  var variant = ""
  var quant = ""
  for (var progress = true; progress;) {
    progress = false
    if (variant === "") {
      for (var i = 0; i < VARIANT_TAGS.length; i++) {
        if (VARIANT_TAGS[i][0].test(base)) {
          variant = VARIANT_TAGS[i][1]
          base = base.replace(VARIANT_TAGS[i][0], "")
          progress = true
          break
        }
      }
    }
    if (quant === "") {
      var m = base.match(/-(?:UD-)?(Q\d(?:_[A-Z0-9]+)*|IQ\d(?:_[A-Z0-9]+)*|F16|BF16)$/i)
      if (m) {
        quant = m[1].split("_")[0].toUpperCase()
        base = base.slice(0, -m[0].length)
        base = base.replace(/-(?:Instruct|Chat)(?:-\d{4})?$/i, "")
        progress = true
      }
    }
  }
  return { base: base, variant: variant, quant: quant }
}

function modelDisplayParts(model) {
  var split = splitTrailingTags(modelBaseId(model))
  var base = split.base
  var tags = []
  if (split.variant !== "") tags.push(split.variant)
  if (split.quant !== "") tags.push(split.quant)
  var ctx = base.match(/\[(\d+[mk])\]$/i)
  if (ctx) {
    tags.push(ctx[1].toUpperCase())
    base = base.slice(0, -ctx[0].length)
  }
  base = base.replace(/-\d{8}$/, "")
  var name = prettifyBase(base)
  return { name: name !== "" ? name : (String(model).replace(/^\s+|\s+$/g, "") || "No model"), tag: tags.join(" ") }
}

function displayModelName(model) {
  var parts = modelDisplayParts(model)
  return parts.tag !== "" ? parts.name + " " + parts.tag : parts.name
}

// "Engine:model" -> "Engine:Name Quant". Anything without the prefix is treated
// as a bare model id, so a raw served id still renders sensibly.
function pickerLabel(id) {
  var text = String(id || "")
  if (text === "") return ""
  var colon = text.indexOf(":")
  if (colon < 0) return displayModelName(text)
  return text.slice(0, colon) + ":" + displayModelName(text.slice(colon + 1))
}

