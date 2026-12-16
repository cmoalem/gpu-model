# GPU models

**One GPU, many engines, one command — and an Omarchy bar widget that shows which
engine is loaded.**

![the widget and its popup](screenshot.png?v=2)

A single consumer GPU serves one large model at a time. In practice there are
several engines and several checkpoints — EXL3, llama.cpp, vLLM, Strata, an
abliterated variant, a bigger quant for the weekend — and swapping between them
by hand is where the friction lives: stop the old one, remember the unit name,
start the new one, wait, check it actually loaded, then fix whatever client was
pointed at the old model id.

This is the setup that removes it. Three pieces, each useful on its own:

| | |
|---|---|
| [`bin/gpu-model`](bin/gpu-model) | one command that hands the GPU to exactly one engine, and waits until its API answers |
| [`examples/systemd/`](examples/systemd) | the unit patterns that make "exactly one" hold, including the two boot traps that cost real time |
| [`tools/picker-refresh.py`](tools/picker-refresh.py) | optional: keeps a Hermes model picker's row in step with the box's engine list |
| this folder | an Omarchy bar widget: which engine is live, and a popup to switch it |

## The one rule everything is built on

**Every engine serves an OpenAI-compatible API on the same port.** Nothing client
side changes when you switch: same base URL, and the served model id says what is
up (`curl -s :8888/v1/models`). The widget is just another client of that rule,
which is why it can drive a box on the other side of the room.

## Quick start

On the box with the GPU:

```bash
git clone https://github.com/cmoalem/gpu-model && cd gpu-model
./install.sh            # just puts gpu-model on PATH
gpu-model --help        # works immediately: it has a built-in engine list
```

The built-in list is the reference box, filtered to the units that exist on
yours, so a fresh install shows what is actually installable rather than eight
rows pointing at units you never had. To use your own engines, write one line
each — six fields — to `~/.config/gpu-model/engines.conf`, which replaces the
built-in list entirely:

```
toggle|unit|served-model-id|readiness-path|label|aliases
exl3|exl3.service|qwen3.8-27b-exl3-4.0bpw|/v1/models|EXL3 27B 4.0bpw|-
strata|strata.service|qwen3.8-flash-next-iq3_s|/health|Flash-Next IQ3_S|iq3s
```

`gpu-model config` prints the built-in list ready to save and edit
(`gpu-model config > ~/.config/gpu-model/engines.conf`); `examples/engines.conf`
is the same file with the settings explained. The path is a default, not a law:
`GPU_MODEL_CONFIG=/some/other/engines.conf gpu-model status` reads that file
instead — handy for a second list, a test, or a box whose config lives elsewhere.
`--help` prints the resolved path, so there is no guessing which one is in force. With a list in place — yours or
the built-in one — write the units from `examples/systemd/`, and:

```bash
systemctl --user daemon-reload
gpu-model check      # does every unit Conflict= every other one?
gpu-model status
gpu-model exl3       # stop the rest, start this, wait until it answers
```

On the desktop (Omarchy):

```bash
omarchy plugin add https://github.com/cmoalem/gpu-model --enable
omarchy bar set chafik.gpu-models box gpu-box     # the ssh host; empty or "local" = this machine
```

## What the commands do

```
gpu-model <toggle>   stop every other engine, start this one, poll until it answers
gpu-model status     one line per engine (state, start time), then VRAM / power / temperature
gpu-model stop       stop every engine, print the freed VRAM
gpu-model check      verify the single-tenant rule holds in the units themselves
gpu-model config     print the engine list this box uses, ready to save and edit
gpu-model --help     the engine table, generated from that list
```

`status` prints exactly this — the widget parses it:

```
exl3         inactive   since -
strata       inactive   since -
tensorfold   active     since Sun 2026-12-06 22:41:12 +04
23690 MiB used · 20.9 W · 52 °C
```

Failures are loud and early. If the unit dies while loading, the wait stops
instead of sitting out the timeout. If the weights are not mounted, the unit says
so instead of loading half a model.

## Why it waits for HTTP, not for systemd

`systemctl start` returns when the process exists. A 35B model is not answering
then, and a client that retries against a started-but-loading server looks
broken. `gpu-model` polls the engine's readiness path until it gets **any** HTTP
status — 401 included, because an engine that wants a key has still loaded — and
only then returns. That is why a switch takes a minute, and why it is safe to run
from a widget: the click holds until the thing is real.

## The systemd rules (read this part)

Four things here are not obvious, and each one was learned the hard way.

**1. `Conflicts=` on the units, not in the script.** `gpu-model` stops the other
engines itself, but only for switches made through it. Two engines started by
hand fight over VRAM, and the loser dies with a CUDA OOM that looks like a model
bug. So every unit lists every *other* unit in `Conflicts=`. New engine? Add the
drop-in to all the others
([`10-conflicts.conf`](examples/systemd/drop-ins/10-conflicts.conf.example)) and
run `gpu-model check`.

**2. A user unit cannot order after a system mount.** `RequiresMountsFor=` does
not put `/mnt/models` into a *user* unit's ordering graph, so at login it races a
slow disk. The obvious guard — an `ExecStartPre` that tests the path and exits
1 — is worse than waiting: it spends `StartLimitBurst`, and the unit then sits in
`failed` for the whole `StartLimitIntervalSec`, so nothing brings the model back
when the disk does arrive. Wait, and only then fail:
[`20-wait-for-mount.conf`](examples/systemd/drop-ins/20-wait-for-mount.conf.example).

**3. `LimitNOFILE=1048576`.** The default 1024 descriptors starves a large
prefill on a long prompt, and the failure is not "too many open files" — it is an
EMFILE during warmup that collapses the CUDA context.

**4. `StartLimitBurst=3` / `StartLimitIntervalSec=600`.** A failed load costs tens
of GB of VRAM per attempt. Without a start limit, one typo in a model path
becomes a GPU hot-loop.

## The widget

A chip in the bar with the live engine's name, dimmed when nothing is loaded.

- **Left click** opens the popup, **right click** refreshes, **middle click** closes.
- **`↑`/`↓`** (or `k`/`j`) walk the engines, then Refresh, Sync picker and Stop
  all; **`⏎`** runs the highlighted row; **`esc`** closes; **`r`** refreshes.
  Hovering a row moves the cursor to it.
- One row per engine: a filled dot for the live one, its label, the served model
  id, and its state — `running` once the API answers, `starting…` while it loads,
  `stopped` otherwise.
- **Rows can carry a picker's naming.** If `picker-refresh --ids` is on the box
  (below), each row is drawn with the same label the Hermes Desktop picker
  renders for that engine — `Strata:qwen4-35b-a3b-q6_k_xl` → `Strata:Qwen4 35B
  A3B Q6` on the main line, the picker id underneath. No `picker-refresh`, no
  ledger: rows keep the CLI's own names and nothing else changes.
- Switching runs `gpu-model <id>` on the box and holds until the new engine
  answers (a minute, longer cold). **Stop all** asks for a second click.

Per bar entry:

```bash
omarchy bar set chafik.gpu-models box gpu-box   # ssh host; empty or "local" = this machine
omarchy bar set chafik.gpu-models port 8888     # the port every engine serves on
```

Over ssh it runs with `BatchMode=yes`, so a missing key fails instead of hanging
on a password prompt, and a 5 s keepalive so a long model load does not drop the
connection.

IPC, for a keybinding or a script:

```bash
omarchy-shell chafik.gpu-models toggle
omarchy-shell chafik.gpu-models use exl3
omarchy-shell chafik.gpu-models refresh
omarchy-shell chafik.gpu-models ids     # what the card believes the engines are
omarchy-shell chafik.gpu-models state   # local live=tensorfold serving=... gpu=...
```

### Optional: keep a Hermes model picker in step

Hermes' Desktop picker is a hand-curated list (`providers.<slug>.models` in
`~/.hermes/config.yaml`), because the ids served on the wire are not the ids you
want to read. [`tools/picker-refresh.py`](tools/picker-refresh.py) reconciles
that list with the box's `engines.conf` and unit list; the widget only *reads*
from it and offers the write as one action. It is a standalone script (needs
PyYAML, re-execs itself to find an interpreter that has it) and knows nothing
about this widget — take the `--ids`/`--json` half away and the rest still
works.

The widget talks to it through two read-only calls and one action:

```bash
picker-refresh --ids            # {"toggles": {"<toggle>": {"id": "<Picker:model>", ...}}, "picker": true}
picker-refresh --ids --local    # same, without the ssh hop (run it on the box)
picker-refresh --host <box> --json   # the Sync picker action; one JSON result object
```

`picker` in the `--ids` reply says whether *this* machine has a provider row to
write, and the **Sync picker** button is only offered when it is `true` — a box
that merely watches the GPU has nothing to sync. The action runs on the machine
the bar is on (the picker lives there), never on the GPU box: `--host <box>` when
`box` is remote, `--local` when this machine *is* the box.

Putting the tool on a machine — the widget runs the bare name `picker-refresh`,
so it must be executable and on PATH *there* (the bar's machine, not the GPU
box):

```bash
mkdir -p ~/.hermes/scripts ~/.local/bin
curl -fsSL https://raw.githubusercontent.com/cmoalem/gpu-model/main/tools/picker-refresh.py \
  -o ~/.hermes/scripts/picker-refresh.py
chmod +x ~/.hermes/scripts/picker-refresh.py
ln -sf ~/.hermes/scripts/picker-refresh.py ~/.local/bin/picker-refresh
```

It needs `python3` plus PyYAML or ruamel (the re-exec probe finds either), ssh
access to the box named by `box`, and — the sharp edge — the provider row must
already exist in `~/.hermes/config.yaml`: the script reconciles
`providers.localmycube`, it never creates it, and exits "config is untouched"
on a fresh config. Copy the block shape (name/base_url/discover_models/key_env
plus a `models:` map) from a machine that has one. Keep exactly one provider
per endpoint URL: the Desktop picker materializes one row per base_url, so two
providers pointing at the same URL shadow each other and only the first
appears in the picker. The script writes its own ledger,
`~/.hermes/localmycube-picker.json`, and backs the config up before writing.

The naming rules are not duplicated here: `Model.js` ports
`modelDisplayParts`/`displayModelName` from Hermes' own
`apps/desktop/src/lib/model-status-label.ts`, so a row cannot read differently in
the two surfaces. Two arms that serve the same id through different engines (a
`-loop` build) need distinct ids in the picker, or their labels collapse.

### The widget's contract with the CLI

The widget keeps no engine list of its own. On every open and refresh it runs
`gpu-model --help` and `gpu-model status`, so the box stays the single source of
truth:

- **new engine** — appears at the next open/refresh, no widget edit
- **removed engine** — disappears at the next status
- **same engine, new model id** — the row follows `--help`

Which makes the `--help` table an API, not prose. Its shape: rows indented by two
spaces, columns separated by **two or more spaces** — `toggle`, `model`,
`what it is`, `comment`. `Model.js` holds only optional friendly labels; a toggle
with no entry still works and shows its raw id, which is the same thing you type.

## Living with it

```bash
gpu-model status              # on the box
ssh box gpu-model status      # from anywhere
omarchy-shell chafik.gpu-models state
journalctl --user -u exl3 -f  # when one will not load
```

Adding an engine is three steps: a line in `engines.conf`, a unit, and a
`Conflicts=` drop-in on every other unit. `gpu-model check` verifies the last one.

## Neighbours

Worth knowing, since the space is not empty:

- **[Omallama](https://github.com/Salt-555/Omallama)** — Omarchy bar widget and
  control plane for a single llama.cpp server, with model discovery from disk.
  Deeper on llama.cpp; one engine.
- **[ai-lab-quadlets](https://github.com/dark5un/ai-lab-quadlets)** — the same
  one-GPU-one-service idea for a multi-GPU box, as Podman quadlets plus an
  arbiter script.
- **[omarchy-nvidia](https://github.com/dimapanov/omarchy-nvidia)**,
  **[omarchy-hwmon](https://github.com/GrootAiInfinity/omarchy-hwmon)**,
  **[topstats](https://github.com/KaplanHalil/omarchy-topstats)** — GPU
  telemetry, not switching.
- **[omarchy-gpu-switch](https://github.com/f-iacono/omarchy-gpu-switch)** —
  routes *applications* to a discrete GPU. A different problem.

What is different here: several *different engines* behind one port and one
served-model contract, a CLI that is the single source of truth, and a bar widget
that can drive a box over ssh.

## Testing

```bash
bash tests/contract.sh
```

It runs the CLI against a fixture engine list and feeds that output to both
`Model.js` files. A naming-table-only `Model.js` (no `parseHelp`) or a column
that collapsed into a single space fails here, instead of showing an empty popup
on the bar.

## One version number, two places

`bin/gpu-model --version` and `manifest.json` carry the **same** version (1.3.1)
and are bumped together: the plugin ships with the CLI, so a mismatch only ever
means one of them was updated by hand. Two places exist because Omarchy reads the
manifest and the box reads the script — keep them equal and `gpu-model --version`
is the whole answer.

That said, they need not be a hard pair: the widget reads the CLI's `--help` table
at run time, so a box running a newer CLI than its desktop's widget still works.

## Requirements

**Box:** Linux, systemd user units, one NVIDIA GPU. `nvidia-smi` is only used for
the VRAM / power / temperature line — everything else works without it.
**Desktop:** Omarchy with plugin support.

## License

MIT — see [LICENSE](LICENSE).
