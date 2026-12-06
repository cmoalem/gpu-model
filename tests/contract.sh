#!/usr/bin/env bash
# The two things the widget reads from the CLI must stay parseable, and both
# Model.js files must expose the parsers. This exists because an examples/Model.js
# that was only the naming table (no parseHelp/parseStatus) looked fine until the
# popup had nothing to draw.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if ! command -v node >/dev/null 2>&1; then
  echo "skip: node not installed (this test needs it)"
  exit 0
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# A fixture wide enough to catch a column that collapses into one space.
cat >"$tmp/engines.conf" <<'CONF'
port = 8888
alpha|alpha.service|alpha-model-1.0|/v1/models|Alpha|a
beta-longer|beta.service|a-considerably-longer-model-id-2.0|/health|Beta longer|-
CONF

GPU_MODEL_CONFIG="$tmp/engines.conf" "$here/bin/gpu-model" --help >"$tmp/help.txt"
GPU_MODEL_CONFIG="$tmp/engines.conf" "$here/bin/gpu-model" status >"$tmp/status.txt"

# No list file at all: --help and --version must still work, because the widget
# runs --help on every open and a fresh install has no config yet.
GPU_MODEL_CONFIG="$tmp/absent.conf" "$here/bin/gpu-model" --version >/dev/null
GPU_MODEL_CONFIG="$tmp/absent.conf" "$here/bin/gpu-model" --help >/dev/null
if ! GPU_MODEL_CONFIG="$tmp/absent.conf" "$here/bin/gpu-model" config | grep -q '^[a-z0-9][a-z0-9-]*|.*\.service|'; then
  echo "FAIL no config: 'config' printed no engine lines" >&2
  exit 1
fi

# The CLI also has to survive the first minute after install, when the engine
# list exists but is still all comments.
printf '# nothing yet\n' >"$tmp/empty.conf"
GPU_MODEL_CONFIG="$tmp/empty.conf" "$here/bin/gpu-model" --version >/dev/null
GPU_MODEL_CONFIG="$tmp/empty.conf" "$here/bin/gpu-model" --help >/dev/null
if GPU_MODEL_CONFIG="$tmp/empty.conf" "$here/bin/gpu-model" status >/dev/null 2>&1; then
  echo "FAIL empty config: status should refuse to run" >&2
  exit 1
fi

node - "$here" "$tmp" <<'JS'
const fs = require('fs'), path = require('path')
const [root, tmp] = process.argv.slice(2)

// Tolerant on purpose: a Model.js that is only the naming table has to fail as
// "parseHelp is missing", not as a stack trace from inside the loader.
function load(file) {
  const src = fs.readFileSync(path.join(root, file), 'utf8').replace(/^\.pragma library\s*/, '')
  return new Function(src + '; return {'
    + '  parseHelp: typeof parseHelp === "function" ? parseHelp : null,'
    + '  parseStatus: typeof parseStatus === "function" ? parseStatus : null,'
    + '  byId: typeof byId === "function" ? byId : null,'
    + '  toggles: typeof toggles !== "undefined" ? toggles : null'
    + ' }')()
}

let failed = 0
const fail = (msg) => { console.error('FAIL ' + msg); failed++ }

for (const file of ['Model.js', 'examples/Model.js']) {
  const M = load(file)
  for (const fn of ['parseHelp', 'parseStatus', 'byId']) {
    if (typeof M[fn] !== 'function') fail(`${file}: ${fn} is not exported`)
  }
  if (!Array.isArray(M.toggles)) fail(`${file}: toggles is not an array`)
  // Nothing below can run without the parsers; the failures above say why.
  if (!M.parseHelp || !M.parseStatus || !M.byId) continue

  const help = M.parseHelp(fs.readFileSync(path.join(tmp, 'help.txt'), 'utf8'))
  const ids = Object.keys(help).sort().join(' ')
  if (ids !== 'alpha beta-longer') fail(`${file}: --help parsed as [${ids}]`)
  if (!help['beta-longer'] || help['beta-longer'].model !== 'a-considerably-longer-model-id-2.0')
    fail(`${file}: a long model id broke the column split`)

  const status = M.parseStatus(fs.readFileSync(path.join(tmp, 'status.txt'), 'utf8'))
  const seen = Object.keys(status.toggles).sort().join(' ')
  if (seen !== 'alpha beta-longer') fail(`${file}: status parsed as [${seen}]`)
}

if (failed) process.exit(1)
console.log('contract OK: Model.js and examples/Model.js both parse --help and status')
JS
