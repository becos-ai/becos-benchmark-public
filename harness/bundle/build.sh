#!/usr/bin/env bash
# Build the read-only tools bundle that is mounted at /opt/bench in every task container
# (PLAN_prereqs.md P3). Everything inside is linux/amd64, whatever the host OS is.
#
#   bundle/dist/
#     bin/opencode      OpenCode V2 (linux x64; baseline build if the installer picks it)
#     bin/bun           Bun (linux x64 baseline: works under Rosetta/QEMU without AVX)
#     python/           python-build-standalone 3.12 (stdlib only; used by the becos plugin and log parsers)
#     plugin/           becos-oc-v2-plugin, built, with production node_modules
#     driver/           the session driver (src + node_modules)
#     scripts/          prepare_repo.sh, extract_patch.sh
#     VERSIONS          what was built, from where
#
# Environment (all optional):
#   OPENCODE_VERSION  version passed to the official V2 installer (default 2.2.6)
#   OPENCODE_LINUX_BIN  path to an existing linux x64 opencode binary to copy instead of installing
#   BUN_VERSION       default 1.4.4
#   PLUGIN_SRC        becos-oc-v2-plugin checkout (default ../becos-oc-v2-plugin next to this repo)
#   PLUGIN_REF        git ref to build (default: the checkout's HEAD; pin a release tag for real runs)
#   PYTHON_MINOR      default 3.12
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
DIST="$HERE/dist"
OPENCODE_VERSION="${OPENCODE_VERSION:-2.2.6}"
BUN_VERSION="${BUN_VERSION:-1.4.4}"
PLUGIN_SRC="${PLUGIN_SRC:-$ROOT/../becos-oc-v2-plugin}"
PYTHON_MINOR="${PYTHON_MINOR:-3.12}"
PLATFORM="linux/amd64"
UBUNTU="ubuntu:22.04"

need() { command -v "$1" >/dev/null || { echo "missing required tool: $1" >&2; exit 1; }; }
need docker; need bun; need git; need curl; need python3

rm -rf "$DIST.tmp"; mkdir -p "$DIST.tmp"/{bin,scripts}
trap 'rm -rf "$DIST.tmp"' EXIT

echo "== opencode"
if [[ -n "${OPENCODE_LINUX_BIN:-}" ]]; then
  cp "$OPENCODE_LINUX_BIN" "$DIST.tmp/bin/opencode"
  OPENCODE_SOURCE="copied from $OPENCODE_LINUX_BIN"
else
  # Run the official installer inside a linux/amd64 container so we get the Linux build
  # (and, under emulation without AVX2, whichever variant the installer selects).
  docker run --rm --platform "$PLATFORM" -v "$DIST.tmp/bin:/out" "$UBUNTU" bash -euc "
    trap 'chown -R $(id -u):$(id -g) /out' EXIT
    apt-get update -qq >/dev/null && apt-get install -y -qq curl ca-certificates unzip >/dev/null
    curl -fsSL -o /tmp/install https://opencode.ai/v2/install
    HOME=/root bash /tmp/install --version '$OPENCODE_VERSION' --no-modify-path >/dev/null
    cp /root/.opencode/bin/opencode /out/opencode
    chmod 755 /out/opencode && chown $(id -u):$(id -g) /out/opencode"
  OPENCODE_SOURCE="https://opencode.ai/v2/install --version $OPENCODE_VERSION"
fi
chmod +x "$DIST.tmp/bin/opencode" 2>/dev/null || true

echo "== bun"
curl -fsSL -o "$DIST.tmp/bun.zip" "https://github.com/oven-sh/bun/releases/download/bun-v$BUN_VERSION/bun-linux-x64-baseline.zip"
python3 - "$DIST.tmp" <<'EOF'
import sys, zipfile, os, stat
d = sys.argv[1]
with zipfile.ZipFile(os.path.join(d, "bun.zip")) as z:
    name = [n for n in z.namelist() if n.endswith("/bun")][0]
    with z.open(name) as src, open(os.path.join(d, "bin", "bun"), "wb") as dst:
        dst.write(src.read())
os.chmod(os.path.join(d, "bin", "bun"), 0o755)
os.remove(os.path.join(d, "bun.zip"))
EOF

echo "== python (python-build-standalone $PYTHON_MINOR, linux x86_64)"
PY_URL="$(python3 - "$PYTHON_MINOR" <<'EOF'
import json, re, sys, urllib.request
minor = re.escape(sys.argv[1])
req = urllib.request.Request("https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest",
                             headers={"User-Agent": "bench-bundle"})
rel = json.load(urllib.request.urlopen(req, timeout=60))
pat = re.compile(rf"cpython-{minor}\.\d+\+\d+-x86_64-unknown-linux-gnu-install_only\.tar\.gz$")
print(next(a["browser_download_url"] for a in rel["assets"] if pat.search(a["name"])))
EOF
)"
curl -fsSL "$PY_URL" | tar -xz -C "$DIST.tmp"   # unpacks to ./python

echo "== becos V2 plugin"
[[ -d "$PLUGIN_SRC/.git" ]] || { echo "PLUGIN_SRC is not a git checkout: $PLUGIN_SRC" >&2; exit 1; }
PLUGIN_REF="${PLUGIN_REF:-$(git -C "$PLUGIN_SRC" rev-parse HEAD)}"
PLUGIN_COMMIT="$(git -C "$PLUGIN_SRC" rev-parse "$PLUGIN_REF^{commit}")"
PLUGIN_DESC="$(git -C "$PLUGIN_SRC" describe --tags --always "$PLUGIN_COMMIT")"
mkdir -p "$DIST.tmp/plugin"
git -C "$PLUGIN_SRC" archive "$PLUGIN_COMMIT" | tar -x -C "$DIST.tmp/plugin"
( cd "$DIST.tmp/plugin" && bun install --frozen-lockfile >/dev/null && bun run build >/dev/null \
  && rm -rf node_modules && bun install --production --frozen-lockfile >/dev/null )

echo "== driver"
mkdir -p "$DIST.tmp/driver"
cp -R "$ROOT/driver/src" "$ROOT/driver/package.json" "$DIST.tmp/driver/"
[[ -f "$ROOT/driver/bun.lock" ]] && cp "$ROOT/driver/bun.lock" "$DIST.tmp/driver/"
( cd "$DIST.tmp/driver" && bun install --production >/dev/null )

echo "== scripts"
cp "$ROOT/runner/prepare_repo.sh" "$ROOT/runner/extract_patch.sh" "$DIST.tmp/scripts/"
cp "$ROOT/runner/capture_gate.py" "$DIST.tmp/scripts/"
chmod +x "$DIST.tmp/scripts/"*.sh

echo "== verify inside $UBUNTU ($PLATFORM)"
docker run --rm --platform "$PLATFORM" -v "$DIST.tmp:/opt/bench:ro" "$UBUNTU" bash -euc '
  /opt/bench/bin/opencode --version
  /opt/bench/bin/bun --version
  /opt/bench/python/bin/python3 -c "import ssl, sqlite3, json; print(\"python ok\")"'
OC_VERSION="$(docker run --rm --platform "$PLATFORM" -v "$DIST.tmp:/opt/bench:ro" "$UBUNTU" /opt/bench/bin/opencode --version)"

cat > "$DIST.tmp/VERSIONS" <<EOF
built_at: $(date -u +%Y-%m-%dT%H:%M:%SZ)
opencode: $OC_VERSION ($OPENCODE_SOURCE)
bun: $BUN_VERSION (linux-x64-baseline)
python: $PY_URL
plugin: $PLUGIN_DESC ($PLUGIN_COMMIT) from $PLUGIN_SRC
harness: $(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)
EOF
rm -rf "$DIST"; mv "$DIST.tmp" "$DIST"; trap - EXIT
echo "bundle ready: $DIST"; cat "$DIST/VERSIONS"
