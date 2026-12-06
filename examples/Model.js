.pragma library

// A worked example of the friendly-name table, from the box this was written on.
// Copy it over Model.js if you want the same kind of labels; every entry is
// optional and `model` is a fallback only - the CLI's --help table wins.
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
