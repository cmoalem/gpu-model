#!/usr/bin/env python3
"""localmycube-picker-refresh — reconcile the Hermes Desktop picker row
`Local (mycube:8888)` with the live gpu-model inventory.
(Needs PyYAML. If the interpreter running this file lacks it the script re-execs
itself with one that has it, so `#!/usr/bin/env python3` is safe on every box —
omcube, mycube, omlappy.)

WHY
  mycube runs 10 mutually-exclusive LLM arms (4 engines) behind one :8888 port.
  The Desktop picker is a hand-curated list (`providers.localmycube.models` in
  ~/.hermes/config.yaml) because the served model ids are NOT the ids we want
  to read in the UI. When an arm is added to or purged from mycube, that list
  has to be edited by hand. This script does that reconciliation on demand.

AUTHORITY
  inventory  (mycube, over ssh) : ~/.config/gpu-model/engines.conf
                                  systemctl --user list-unit-files   (purged = gone)
                                  systemctl --user list-units --state=active
  ledger     (this machine)     : ~/.hermes/localmycube-picker.json
                                  unit -> {id, context_length, enabled}; the ledger
                                  wins, so a hand-picked label survives every refresh.
  target                        : ~/.hermes/config.yaml -> providers.<provider>.models

SAFETY
  ssh failure / empty inventory / empty unit list -> abort, zero writes.
  >50% of rows would be removed -> needs --force (a truncated engines.conf must not
  empty the picker). Writes are atomic (temp + os.replace, mode preserved) after a
  timestamped backup, and the new file is re-parsed and diffed against the old one:
  if anything other than the models map (and possibly model.default) changed, abort.

USAGE
  picker-refresh                 # apply (idempotent; safe to re-run)
  picker-refresh -n              # dry run: show the diff, write nothing
  picker-refresh --verify        # apply + print what the picker serves
  picker-refresh --set-id qwen4-loop=Strata:qwen4-35b-a3b-loop-iq4_xs
  picker-refresh --set-context tensorfold=266240
  picker-refresh --disable iq3s  # keep the arm off the picker
  picker-refresh --adopt-config  # take ids from config.yaml as truth
  picker-refresh --offline DIR   # no ssh: DIR/{inventory,units,active}.txt
  (installed as ~/.hermes/scripts/localmycube-picker-refresh.py,
   symlinked to ~/.local/bin/picker-refresh — no venv activation needed)

Exit codes: 0 ok (changed or not) · 2 refused by a guard · 1 error.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

try:
    import yaml
except ModuleNotFoundError:  # interpreter without PyYAML: hand over to one that has it
    import glob

    if os.environ.get("_PICKER_REFRESH_REEXEC") == "1":
        sys.exit("picker-refresh: no PyYAML in any candidate interpreter (install python3-yaml)")
    _home = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
    _cands = [
        os.environ.get("PICKER_REFRESH_PYTHON", ""),
        "/usr/bin/python3",
        str(_home / "hermes-agent" / "venv" / "bin" / "python"),
        *sorted(glob.glob(str(_home / "tools" / "python-*" / "bin" / "python3")), reverse=True),
        str(Path.home() / "homelab-agents" / ".venv" / "bin" / "python"),
        sys.executable,
    ]
    for _c in _cands:
        if not _c or not os.path.isfile(_c) or os.path.realpath(_c) == os.path.realpath(sys.executable):
            continue
        try:
            if subprocess.run([_c, "-c", "import yaml"], capture_output=True, timeout=30).returncode == 0:
                os.environ["_PICKER_REFRESH_REEXEC"] = "1"
                os.execv(_c, [_c, os.path.abspath(__file__), *sys.argv[1:]])
        except Exception:
            continue
    sys.exit("picker-refresh: no interpreter with PyYAML found (set PICKER_REFRESH_PYTHON)")

HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
CONFIG = HERMES_HOME / "config.yaml"
LEDGER = HERMES_HOME / "localmycube-picker.json"
LOCK = HERMES_HOME / ".localmycube-picker.lock"
AGENT_DIR = HERMES_HOME / "hermes-agent"

PROVIDER = "localmycube"
DEFAULT_CTX = 262144
MAX_REMOVAL_FRACTION = 0.5

# Seed = the ids verified live on 2026-12-09 (scratchpads/2026-12-09-local-serving-taxonomy.md).
# Only used when the ledger does not exist yet, or for an arm the ledger has never seen.
# unit -> (gpu-model toggle, picker id, context_length)
SEED = {
    "exl3.service": ("exl3", "EXL3:qwen3.8-27b-4.0bpw", 262144),
    "exl3-abliterated.service": ("exl3-abl", "EXL3:huihui-qwen3.8-27b-abliterated-4.0bpw", 262144),
    "exl3-qwen4.service": ("qwen4-exl3", "EXL3:qwen4-35b-a3b-4.0bpw", 262144),
    "exl3-cyber.service": ("cyber", "EXL3:cyber-frost-35b-4.0bpw", 262144),
    "maya.service": ("maya", "Maya:inkling-2-mini", 262144),
    "strata-qwen4q6.service": ("qwen4-q6", "Strata:qwen4-35b-a3b-q6_k_xl", 262144),
    "strata-qwen4.service": ("qwen4", "Strata:qwen4-35b-a3b-iq4_xs", 262144),
    "strata-qwen4-loop.service": ("qwen4-loop", "Strata:qwen4-35b-a3b-loop-iq4_xs", 262144),
    "strata-iq3s.service": ("iq3s", "Strata:qwen3.8-flash-next-iq3_s", 262144),
    "tensorfold-fitq.service": ("tensorfold", "TensorFold:qwen4-35b-a3b-3.20bpw", 266240),
}

ENGINE_BY_UNIT_PREFIX = (
    ("exl3", "EXL3"),
    ("maya", "Maya"),
    ("strata", "Strata"),
    ("tensorfold", "TensorFold"),
)
DISTINCT_DROP = {"exl3", "qwen4", "qwen3.8", "qwen3", "strata", "maya", "tensorfold", "3", "b"}


# ----------------------------------------------------------------------------- inventory

REMOTE_PROBE = r"""
set -u
echo '@@@ENGINES'
cat ~/.config/gpu-model/engines.conf 2>/dev/null
echo '@@@UNITS'
systemctl --user list-unit-files --type=service --no-legend --plain 2>/dev/null | awk '{print $1}'
echo '@@@ACTIVE'
systemctl --user list-units --type=service --state=active --no-legend --plain 2>/dev/null | awk '{print $1}'
echo '@@@END'
"""


def _hostnames() -> set[str]:
    names = {"local", "localhost", "127.0.0.1", "::1"}
    try:
        names.add(socket.gethostname().lower())
        names.add(socket.getfqdn().lower())
    except Exception:
        pass
    try:
        names.add(Path("/etc/hostname").read_text().strip().lower())
    except Exception:
        pass
    return {n for n in names if n}


def is_local_host(host: str) -> bool:
    """`--host mycube` from omcube is remote; the same flag on mycube is this box."""
    return (host or "").strip().lower() in _hostnames()


def read_inventory(host: str, offline: str | None, local: bool = False) -> tuple[str, set[str], set[str]]:
    if offline:
        d = Path(offline)
        engines = (d / "inventory.txt").read_text()
        units = {l.strip() for l in (d / "units.txt").read_text().splitlines() if l.strip()}
        active = {l.strip() for l in (d / "active.txt").read_text().splitlines() if l.strip()}
        return engines, units, active

    out = run_probe(None if local else host)
    sections: dict[str, list[str]] = {}
    cur = None
    for line in out.splitlines():
        m = re.fullmatch(r"@@@(\w+)", line.strip())
        if m:
            cur = m.group(1)
            sections[cur] = []
            continue
        if cur:
            sections[cur].append(line)
    engines = "\n".join(sections.get("ENGINES", []))
    units = {l.strip() for l in sections.get("UNITS", []) if l.strip()}
    active = {l.strip() for l in sections.get("ACTIVE", []) if l.strip()}
    return engines, units, active


def run_probe(host: str | None) -> str:
    """Run REMOTE_PROBE on the box itself (host None) or over ssh."""
    cmd = ["bash", "-s"] if host is None else [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, "bash -s"]
    p = subprocess.run(cmd, input=REMOTE_PROBE, capture_output=True, text=True, timeout=45)
    if p.returncode != 0:
        where = "this box" if host is None else host
        raise RuntimeError(f"inventory probe on {where} failed ({p.returncode}): {(p.stderr or '').strip()[:400]}")
    return p.stdout


def parse_engines(text: str) -> list[dict]:
    arms = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        f = [x.strip() for x in line.split("|")]
        if len(f) < 2:
            continue
        arms.append({
            "toggle": f[0],
            "unit": f[1],
            "model": f[2] if len(f) > 2 else "",
            "health": f[3] if len(f) > 3 else "",
            "label": f[4] if len(f) > 4 else "",
            "aliases": [a.strip() for a in (f[5] if len(f) > 5 else "").split(",") if a.strip() and a.strip() != "-"],
        })
    return arms


# ----------------------------------------------------------------------------- naming

def engine_of(unit: str, label: str = "") -> str:
    u = unit.lower()
    for pref, eng in ENGINE_BY_UNIT_PREFIX:
        if u.startswith(pref):
            return eng
    if label:
        return label.split()[0]
    return "Local"


def distinct_token(toggle: str) -> str:
    parts = [p for p in re.split(r"[-_.]", toggle) if p]
    rest = [p for p in parts if p.lower() not in DISTINCT_DROP]
    return "-".join(rest) if rest else toggle


def derive_id(unit: str, toggle: str, served: str, label: str, distinct: bool = False) -> str:
    """Engine:<served id> with the tokens the Desktop renderer swallows removed."""
    eng = engine_of(unit, label)
    model = (served or toggle).strip()
    model = re.sub(r"(^|-)(ud|exl3)(?=-|$)", "", model)   # ud- and -exl3- are invisible in the UI
    model = re.sub(r"-{2,}", "-", model).strip("-")
    if distinct:  # keep two arms that share a served id readable: Strata:loop-qwen4-…
        return f"{eng}:{distinct_token(toggle)}-{model}"
    return f"{eng}:{model}"


def yaml_key(s: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:+/@ -]*", s) and " #" not in s and not s.endswith(" "):
        return s
    return "'" + s.replace("'", "''") + "'"


# ----------------------------------------------------------------------------- ledger

def load_ledger() -> dict:
    if LEDGER.exists():
        data = json.loads(LEDGER.read_text())
        if data.get("schema") != 1:
            raise RuntimeError(f"{LEDGER}: unsupported schema {data.get('schema')!r}")
        data.setdefault("arms", {})
        return data
    return {
        "schema": 1,
        "host": "mycube",
        "provider": PROVIDER,
        "arms": {
            unit: {"id": pid, "context_length": ctx, "enabled": True, "toggle": toggle}
            for unit, (toggle, pid, ctx) in SEED.items()
        },
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


def save_ledger(ledger: dict) -> None:
    ledger["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    tmp = LEDGER.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, indent=2) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, LEDGER)


# ----------------------------------------------------------------------------- config edit

def config_rows(cfg: dict) -> dict[str, dict]:
    prov = (cfg.get("providers") or {}).get(PROVIDER) or {}
    models = prov.get("models") or {}
    if isinstance(models, list):
        return {str(m): {} for m in models}
    return {str(k): (v if isinstance(v, dict) else {}) for k, v in models.items()}


def _block_bounds(lines: list[str], top_key: str, child_key: str) -> tuple[int, int, int]:
    """Return (child_header_idx, body_start, body_end) for providers.<provider>.models."""
    top = None
    for i, line in enumerate(lines):
        if re.fullmatch(rf"{re.escape(top_key)}:\s*(#.*)?", line):
            top = i
            break
    if top is None:
        raise RuntimeError(f"config.yaml has no top-level '{top_key}:'")
    top_end = len(lines)
    for j in range(top + 1, len(lines)):
        if lines[j].strip() and not lines[j].startswith((" ", "\t")):
            top_end = j
            break

    child = None
    for j in range(top + 1, top_end):
        if re.fullmatch(rf"  {re.escape(child_key)}:\s*(#.*)?", lines[j]):
            child = j
            break
    if child is None:
        raise RuntimeError(f"config.yaml has no '{top_key}.{child_key}:' block")

    header = None
    for j in range(child + 1, top_end):
        if lines[j].strip() and not lines[j].startswith("    "):
            break
        if re.fullmatch(rf"    models:\s*(#.*)?", lines[j]):
            header = j
            break
    if header is None:
        raise RuntimeError(f"config.yaml has no '{top_key}.{child_key}.models:' block")

    end = len(lines)
    for j in range(header + 1, len(lines)):
        s = lines[j]
        if not s.strip():
            continue
        indent = len(s) - len(s.lstrip(" "))
        if indent <= 4:
            end = j
            break
    return header, header + 1, end


def render_models_block(rows: dict[str, dict]) -> list[str]:
    out = ["    models:"]
    for pid, meta in rows.items():
        out.append(f"      {yaml_key(pid)}:")
        out.append(f"        context_length: {int(meta['context_length'])}")
        for k, v in meta.items():
            if k != "context_length":
                out.append(f"        {k}: {v}")
    return out


def apply_models(text: str, rows: dict[str, dict]) -> str:
    lines = text.splitlines()
    header, _start, end = _block_bounds(lines, "providers", PROVIDER)
    new = lines[:header] + render_models_block(rows) + lines[end:]
    return "\n".join(new) + ("\n" if text.endswith("\n") else "")


def set_default_model(text: str, model_id: str) -> str:
    lines = text.splitlines()
    top = None
    for i, line in enumerate(lines):
        if re.fullmatch(r"model:\s*(#.*)?", line):
            top = i
            break
    if top is None:
        return text
    for j in range(top + 1, len(lines)):
        if lines[j].strip() and not lines[j].startswith(" "):
            break
        m = re.fullmatch(r"(  default:\s*)(.*?)(\s*#.*)?", lines[j])
        if m:
            lines[j] = f"{m.group(1)}{yaml_key(model_id)}{m.group(3) or ''}"
            return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    return text


def assert_only_intended(old: dict, new: dict, provider: str, rows: dict, new_default: str | None):
    """Hard invariant: nothing but the models map (and model.default) may differ."""
    import copy

    o, n = copy.deepcopy(old), copy.deepcopy(new)
    if new_default is not None:
        assert n["model"]["default"] == new_default, "model.default was not written"
        o["model"]["default"] = new_default
    want = {pid: {"context_length": int(meta["context_length"])} for pid, meta in rows.items()}
    got = {pid: {"context_length": int(meta.get("context_length", 0))}
           for pid, meta in (n["providers"][provider].get("models") or {}).items()}
    if got != want:
        raise RuntimeError(f"models map mismatch after write: {got} != {want}")
    n["providers"][provider]["models"] = o["providers"][provider].get("models")
    if n != o:
        changed = sorted(
            f"{k}" for k in set(o) | set(n) if o.get(k) != n.get(k)
        )
        raise RuntimeError(f"refusing write: unexpected changes outside the models map: {changed}")


# ----------------------------------------------------------------------------- plan

def build_plan(ledger: dict, arms: list[dict], units: set[str], active: set[str],
               current_order: list[str] | None = None) -> dict:
    known = ledger["arms"]
    plan = {"keep": [], "add": [], "remove": [], "disabled": [], "orphan_conf": []}
    used_ids: dict[str, str] = {}

    for arm in arms:
        unit, toggle = arm["unit"], arm["toggle"]
        if unit not in units:
            plan["orphan_conf"].append((toggle, unit))
            continue
        entry = known.get(unit)
        if entry is None:
            legacy = next((u for u, e in known.items() if e.get("toggle") == toggle), None)
            if legacy:
                entry = known[legacy]
                known.pop(legacy)
                known[unit] = entry
                entry["toggle"] = toggle
        if entry is None:
            pid = derive_id(unit, toggle, arm["model"], arm["label"])
            if pid in used_ids:
                alt = derive_id(unit, toggle, arm["model"], arm["label"], distinct=True)
                if alt not in used_ids:
                    pid = alt
            base, n = pid, 2
            while pid in used_ids:
                pid = f"{base}-{n}"
                n += 1
            entry = {"id": pid, "context_length": DEFAULT_CTX, "enabled": True, "derived": True}
            known[unit] = entry
            plan["add"].append((toggle, unit, pid))
        entry["toggle"] = toggle
        entry["served"] = arm["model"]
        entry.setdefault("context_length", DEFAULT_CTX)
        entry.setdefault("enabled", True)
        if not entry["enabled"]:
            plan["disabled"].append((toggle, unit, entry["id"]))
            continue
        if entry["id"] in used_ids:
            raise RuntimeError(
                f"duplicate picker id {entry['id']!r} for {toggle} and {used_ids[entry['id']]} "
                f"— fix with --set-id {toggle}=<new id>"
            )
        used_ids[entry["id"]] = toggle
        plan["keep"].append((toggle, unit, entry["id"], entry["context_length"]))

    for unit, entry in list(known.items()):
        if unit not in units:
            plan["remove"].append((entry.get("toggle", "?"), unit, entry.get("id", "?")))
            known.pop(unit)

    order = {a["unit"]: i for i, a in enumerate(arms)}
    # Keep the order the config already has (so an unchanged run is a true no-op);
    # new arms land after the known ones, in engines.conf order.
    cur_rank = {pid: i for i, pid in enumerate(current_order or [])}
    plan["keep"].sort(key=lambda r: (cur_rank.get(r[2], 10**6), order.get(r[1], 999)))
    plan["add"].sort(key=lambda r: order.get(r[1], 999))
    active_arms = [t for t, u, *_ in plan["keep"] if u in active]
    plan["active"] = active_arms
    plan["rows"] = {r[2]: {"context_length": r[3]} for r in plan["keep"]}
    return plan


# ----------------------------------------------------------------------------- verify

def _runtime_python() -> str | None:
    """An interpreter that can import hermes_cli's deps (yaml + ruamel.yaml)."""
    import glob
    cands = [
        str(HERMES_HOME / "hermes-agent" / "venv" / "bin" / "python"),
        *sorted(glob.glob(str(HERMES_HOME / "tools" / "python-*" / "bin" / "python3")), reverse=True),
        sys.executable,
    ]
    for c in cands:
        if not (os.path.isfile(c) and os.access(c, os.X_OK)):
            continue
        try:
            ok = subprocess.run([c, "-c", "import yaml, ruamel.yaml"], capture_output=True, timeout=30)
            if ok.returncode == 0:
                return c
        except Exception:
            continue
    return None


def verify_payload(provider: str, _probe: bool = False) -> int:
    """Print the row the Desktop picker will read (same code path: /api/model/options)."""
    sys.path.insert(0, str(AGENT_DIR))
    try:
        from hermes_cli.inventory import build_model_options_payload, load_picker_context
        payload = build_model_options_payload(load_picker_context())
    except Exception as e:  # pragma: no cover - best effort
        if not _probe:
            interp = _runtime_python()
            if interp:
                p = subprocess.run([interp, os.path.abspath(__file__), "--_payload-probe",
                                    "--provider", provider], capture_output=True, text=True, timeout=180)
                sys.stdout.write(p.stdout)
                if p.returncode == 0:
                    return 0
                sys.stderr.write(p.stderr[-600:])
        print(f"  ! could not build picker payload in-process: {e}", file=sys.stderr)
        return 1
    rows = [p for p in payload.get("providers", []) if p.get("slug") == provider]
    if not rows:
        print(f"  ! picker payload has no provider {provider!r}", file=sys.stderr)
        return 1
    row = rows[0]
    print(f"  picker row : {row.get('name')}  ({row.get('base_url') or row.get('url') or 'local'})")
    models = row.get("models") or []
    print(f"  models     : {len(models)}")
    for m in models:
        print(f"    - {m}")
    return 0


# ----------------------------------------------------------------------------- main

def main() -> int:
    global LEDGER, CONFIG, PROVIDER
    ap = argparse.ArgumentParser(
        description="Reconcile the Hermes picker row 'Local (mycube:8888)' with mycube's gpu-model inventory.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("-n", "--dry-run", action="store_true", help="show the diff, write nothing")
    ap.add_argument("--host", default="mycube",
                    help="inventory target: an ssh host, or 'local'/this box's own hostname (default mycube)")
    ap.add_argument("--local", action="store_true", help="read the inventory on THIS box, no ssh")
    ap.add_argument("--offline", metavar="DIR", help="read inventory from DIR/{inventory,units,active}.txt instead of ssh")
    ap.add_argument("--ids", action="store_true",
                    help="print the ledger's toggle -> picker id map as JSON and exit (no ssh, no writes)")
    ap.add_argument("--json", action="store_true", help="print one JSON result object instead of the human report")
    ap.add_argument("--config", default=str(CONFIG), help="config.yaml to edit")
    ap.add_argument("--ledger", default=str(LEDGER), help="ledger file")
    ap.add_argument("--provider", default=PROVIDER, help="provider key in config.yaml")
    ap.add_argument("--set-id", action="append", default=[], metavar="TOGGLE=ID", help="pin the picker id for a toggle")
    ap.add_argument("--set-context", action="append", default=[], metavar="TOGGLE=N", help="set context_length for a toggle")
    ap.add_argument("--disable", action="append", default=[], metavar="TOGGLE", help="keep an arm OFF the picker")
    ap.add_argument("--enable", action="append", default=[], metavar="TOGGLE", help="re-enable a disabled arm")
    ap.add_argument("--drop-id", action="append", default=[], metavar="ID", help="delete a stale ledger id outright")
    ap.add_argument("--adopt-config", action="store_true", help="take the ids currently in config.yaml as truth")
    ap.add_argument("--no-prune", action="store_true", help="never remove rows for missing arms")
    ap.add_argument("--force", action="store_true", help="allow removing more than half the rows")
    ap.add_argument("--verify", action="store_true", help="after writing, print the picker payload")
    ap.add_argument("--_payload-probe", dest="payload_probe", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("-q", "--quiet", action="store_true")
    args = ap.parse_args()

    LEDGER, CONFIG, PROVIDER = Path(args.ledger), Path(args.config), args.provider
    say = (lambda *a: None) if (args.quiet or args.json) else print

    result = {
        "schema": 1, "provider": PROVIDER, "host": args.host, "local": None,
        "ok": True, "changed": False, "written": False, "dry_run": bool(args.dry_run),
        "added": [], "removed": [], "disabled": [], "default": None,
        "default_changed": False, "models": [], "count": 0, "error": "",
        "inventory": {"arms": 0, "units": 0, "active": []}, "backup": "",
    }

    def finish(code: int, error: str = "") -> int:
        if error:
            result["error"] = error
            result["ok"] = code == 0
        if args.json:
            print(json.dumps(result))
        return code

    if args.payload_probe:
        return verify_payload(PROVIDER, _probe=True)

    # -- naming source for other surfaces (the bar widget) -------------------
    if args.ids:
        ledger = load_ledger() if LEDGER.exists() else {"arms": {}}
        toggles = {}
        for unit, entry in ledger["arms"].items():
            toggle = entry.get("toggle") or unit.removesuffix(".service")
            toggles[toggle] = {
                "id": entry.get("id", ""),
                "unit": unit,
                "context_length": entry.get("context_length"),
                "enabled": bool(entry.get("enabled", True)),
            }
        has_picker = False
        try:
            if CONFIG.exists():
                has_picker = bool(config_rows(yaml.safe_load(CONFIG.read_text()) or {}))
        except Exception:
            has_picker = False
        print(json.dumps({"schema": 1, "ledger": LEDGER.exists(), "provider": PROVIDER,
                          "picker": has_picker, "toggles": toggles}, indent=None))
        return 0

    lock_fh = open(LOCK, "w")
    # Wait rather than fail: a bar widget with two instances broadcasts one
    # action, and the two runs must serialise into two identical no-ops
    # instead of one of them reporting a spurious lock error.
    deadline = time.time() + 25
    while True:
        try:
            fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.time() >= deadline:
                print("another localmycube-picker-refresh is running", file=sys.stderr)
                return finish(1, "another localmycube-picker-refresh is running")
            time.sleep(0.2)

    # -- sources -------------------------------------------------------------
    local = args.local or is_local_host(args.host)
    result.update({"host": args.host, "local": bool(local)})
    try:
        engines_text, units, active = read_inventory(args.host, args.offline, local=local)
    except Exception as e:
        print(f"ABORT: inventory unavailable — config untouched. {e}", file=sys.stderr)
        return finish(2, f"inventory unavailable: {e}")
    arms = parse_engines(engines_text)
    if not arms:
        print("ABORT: engines.conf yielded no arms — config untouched.", file=sys.stderr)
        return finish(2, "engines.conf yielded no arms")
    if not units:
        print("ABORT: unit list empty (systemd read failed?) — config untouched.", file=sys.stderr)
        return finish(2, "unit list empty (systemd read failed?)")
    if not CONFIG.exists():
        print(f"ABORT: {CONFIG} not found", file=sys.stderr)
        return finish(1, f"{CONFIG} not found")

    old_text = CONFIG.read_text()
    old_cfg = yaml.safe_load(old_text) or {}
    ledger = load_ledger()

    # -- operator overrides --------------------------------------------------
    by_toggle = {e.get("toggle"): e for e in ledger["arms"].values() if e.get("toggle")}
    alias_to_unit = {a.lower(): arm["unit"] for arm in arms for a in arm.get("aliases", [])}
    def _find(tok: str):
        """Accept: a gpu-model toggle, an engines.conf alias, or a unit name."""
        tok = tok.strip()
        unit = alias_to_unit.get(tok.lower())
        if unit and unit in ledger["arms"]:
            return ledger["arms"][unit]
        entry = by_toggle.get(tok)
        if entry is None:
            entry = next((e for t, e in by_toggle.items() if t and t.lower() == tok.lower()), None)
        if entry is None:
            entry = ledger["arms"].get(tok if tok.endswith(".service") else f"{tok}.service")
        if entry is None:
            hits = [e for t, e in by_toggle.items() if t and t.lower().startswith(tok.lower())]
            entry = hits[0] if len(hits) == 1 else None
        return entry

    for spec in args.set_id:
        tok, _, pid = spec.partition("=")
        e = _find(tok.strip())
        if not e or not pid:
            print(f"--set-id: no such toggle {tok!r} (or empty id)", file=sys.stderr)
            return 1
        e["id"] = pid.strip()
        e.pop("derived", None)
    for spec in args.set_context:
        tok, _, n = spec.partition("=")
        e = _find(tok.strip())
        if not e or not n.isdigit():
            print(f"--set-context: bad spec {spec!r}", file=sys.stderr)
            return 1
        e["context_length"] = int(n)
    for tok in args.disable:
        e = _find(tok.strip())
        if not e:
            print(f"--disable: no such toggle {tok!r}", file=sys.stderr)
            return 1
        e["enabled"] = False
    for tok in args.enable:
        e = _find(tok.strip())
        if not e:
            print(f"--enable: no such toggle {tok!r}", file=sys.stderr)
            return 1
        e["enabled"] = True
    for pid in args.drop_id:
        for unit, e in list(ledger["arms"].items()):
            if e.get("id") == pid:
                ledger["arms"].pop(unit)
    if args.adopt_config:
        cfg_rows = config_rows(old_cfg)
        for unit, e in ledger["arms"].items():
            served = e.get("served") or ""
            if e.get("id") not in cfg_rows and served:
                for pid in cfg_rows:
                    if pid.split(":")[-1].endswith(served.split("-")[-1]) and pid not in {
                        x.get("id") for x in ledger["arms"].values()
                    }:
                        e["id"] = pid
                        break

    # -- plan ----------------------------------------------------------------
    current = config_rows(old_cfg)
    plan = build_plan(ledger, arms, units, active, current_order=list(current))
    rows = plan["rows"]

    cur_ids = list(current)
    wanted = rows

    # model.default handling
    old_model = old_cfg.get("model") if isinstance(old_cfg.get("model"), dict) else {}
    old_default = (old_model or {}).get("default")
    old_provider = (old_model or {}).get("provider")
    # Only move the default when it belongs to THIS provider: on a box that also
    # runs another provider (a cloud default next to the local row) the default
    # is that provider's business, not ours.
    ours = (old_provider == PROVIDER) or (old_default in current)
    new_default = None
    default_note = ""
    if wanted:
        if old_default in wanted:
            new_default = old_default
        elif ours:
            active_ids = [r[2] for r in plan["keep"] if r[1] in active]
            new_default = (active_ids or list(wanted))[0]
            default_note = f"{old_default!r} is no longer offered -> {new_default!r}"
        else:
            new_default = old_default

    # -- refuse mass removal --------------------------------------------------
    removals = [pid for pid in cur_ids if pid not in wanted]
    if args.no_prune:
        removals = []
    if removals and not args.force and len(removals) > max(1, int(len(cur_ids) * MAX_REMOVAL_FRACTION)):
        print(
            f"ABORT: would remove {len(removals)}/{len(cur_ids)} rows ({', '.join(removals[:6])}"
            f"{'…' if len(removals) > 6 else ''}) — that smells like a truncated inventory.\n"
            f"       Re-run with --force if the arms really are gone.",
            file=sys.stderr,
        )
        return finish(2, f"would remove {len(removals)}/{len(cur_ids)} rows")

    # -- report -------------------------------------------------------------
    # `added`/`removed` are PICKER-ROW diffs (what a human sees change in the
    # list); the arm-level detail rides alongside so both questions are answered.
    result.update({
        "host": args.host, "local": bool(local),
        "added": [m for m in wanted if m not in current],
        "removed": [m for m in cur_ids if m not in wanted],
        "arms_added": [{"toggle": t, "unit": u, "id": p} for t, u, p in plan["add"]],
        "arms_removed": [{"toggle": t, "unit": u, "id": p} for t, u, p in plan["remove"]],
        "disabled": [{"toggle": t, "unit": u, "id": p} for t, u, p in plan["disabled"]],
        "default": new_default, "default_changed": bool(default_note),
        "models": list(wanted), "count": len(wanted),
        "inventory": {
            "arms": len(arms), "units": len(units),
            "active": sorted(active & {a["unit"] for a in arms}),
            "missing_units": [a["unit"] for a in arms if a["unit"] not in units],
        },
    })
    say(f"inventory  : {len(arms)} arms in engines.conf, {len(units)} user units, "
        f"active = {', '.join(result['inventory']['active']) or 'none'}")
    for arm in arms:
        if arm["unit"] not in units:
            say(f"  note      : engines.conf lists {arm['toggle']} -> {arm['unit']} but that unit does not exist")
    for toggle, unit, pid in plan["add"]:
        say(f"  ADD       : {toggle:<14} {unit:<26} -> {pid}")
    for toggle, unit, pid in plan["remove"]:
        say(f"  REMOVE    : {toggle:<14} {unit:<26} <- {pid}")
    for toggle, unit, pid in plan["disabled"]:
        say(f"  DISABLED  : {toggle:<14} {unit:<26}   ({pid} stays off the picker)")
    if default_note:
        say(f"  DEFAULT   : {default_note}")
    say(f"picker row : {PROVIDER} -> {len(wanted)} models" + (" (unchanged)" if wanted == {k: {"context_length": v.get("context_length", 0)} for k, v in current.items()} else ""))

    try:
        new_text = apply_models(old_text, wanted)
        if new_default is not None and new_default != old_default:
            new_text = set_default_model(new_text, new_default)
    except RuntimeError as e:  # no providers.<provider>.models block on this box
        print(f"ABORT: {e} — config untouched.", file=sys.stderr)
        return finish(1, str(e))
    changed = new_text != old_text

    if not changed:
        if not args.dry_run:
            save_ledger(ledger)
        say("result     : config already in sync — nothing written")
        if args.json:
            return finish(0)
        if args.verify:
            return verify_payload(PROVIDER)
        return 0

    if args.dry_run:
        import difflib
        diff = difflib.unified_diff(
            old_text.splitlines(True), new_text.splitlines(True),
            fromfile=str(CONFIG), tofile=str(CONFIG) + " (proposed)", n=3,
        )
        if not args.json:
            sys.stdout.writelines(diff)
        say("result     : DRY RUN — nothing written")
        result["changed"] = True
        return finish(0)

    # -- write ---------------------------------------------------------------
    new_cfg = yaml.safe_load(new_text)
    try:
        assert_only_intended(old_cfg, new_cfg, PROVIDER, wanted, new_default if new_default != old_default else None)
    except (RuntimeError, AssertionError) as e:
        print(f"ABORT: refusing to write — {e}", file=sys.stderr)
        return finish(1, f"refusing to write: {e}")
    backup = CONFIG.with_name(f"{CONFIG.name}.bak-picker-{time.strftime('%Y%m%d-%H%M%S')}")
    backup.write_bytes(CONFIG.read_bytes())
    os.chmod(backup, 0o600)
    fd, tmp = tempfile.mkstemp(dir=str(CONFIG.parent), prefix=".config.yaml.", suffix=".tmp")
    with os.fdopen(fd, "w") as fh:
        fh.write(new_text)
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(tmp, CONFIG.stat().st_mode & 0o777)
    os.replace(tmp, CONFIG)
    save_ledger(ledger)
    result.update({"changed": True, "written": True, "backup": backup.name})
    say(f"result     : wrote {CONFIG}  (backup {backup.name})")

    if args.json:
        return finish(0)
    if args.verify:
        return verify_payload(PROVIDER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
