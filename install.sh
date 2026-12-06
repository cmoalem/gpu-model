#!/usr/bin/env bash
# install.sh - put the CLI on PATH and seed an engine list.
#
# It does not touch systemd and does not start anything: the units are yours to
# write from examples/systemd/, because they name your binaries and your models.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bin_dir=${BIN_DIR:-$HOME/.local/bin}
conf=${GPU_MODEL_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/gpu-model/engines.conf}
dry_run=0
if [[ ${1:-} == "--dry-run" ]]; then dry_run=1; fi

say() { printf '%s\n' "$*"; }
run() {
  if (( dry_run )); then say "  would: $*"; else "$@"; fi
}

say "gpu-model -> $bin_dir/gpu-model"
run mkdir -p "$bin_dir"
run ln -sf "$here/bin/gpu-model" "$bin_dir/gpu-model"

if [[ -e $conf ]]; then
  say "engine list: $conf (left alone)"
else
  say "engine list: $conf (seeded, everything commented out)"
  run mkdir -p "$(dirname -- "$conf")"
  run cp "$here/examples/engines.conf" "$conf"
fi

case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) say
     say "note: $bin_dir is not on PATH. Add it, e.g. in ~/.bashrc:"
     say "  export PATH=\"$bin_dir:\$PATH\"" ;;
esac

say
say "next:"
say "  1. edit $conf and uncomment one engine per line"
say "  2. write its unit from examples/systemd/, with Conflicts= on the others"
say "  3. gpu-model check && gpu-model status"
say "  4. in Omarchy:  omarchy plugin add $(git -C "$here" remote get-url origin 2>/dev/null || echo "<this repo>") --enable"
