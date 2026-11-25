#!/usr/bin/env bash
# PipeCrate bootstrap. Checks prerequisites and installs the CLI into a local virtualenv.
# It never pulls images or starts any data platform component.
set -euo pipefail
cd "$(dirname "$0")"

ok()   { printf '  \033[32mok\033[0m    %s\n' "$1"; }
warn() { printf '  \033[33mwarn\033[0m  %s\n' "$1"; }
fail() { printf '  \033[31mfail\033[0m  %s\n' "$1"; exit 1; }

echo "PipeCrate setup ($(uname -s) $(uname -m))"

command -v python3 >/dev/null || fail "python3 not found: install Python 3.11+"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
  || fail "Python 3.11+ required (found $(python3 -V 2>&1))"
ok "$(python3 -V)"

command -v uv >/dev/null \
  || fail "uv not found: install it from https://docs.astral.sh/uv/getting-started/installation/"
ok "$(uv --version)"

# Docker is only needed to run generated stacks, not to design or generate projects.
if ! command -v docker >/dev/null; then
  warn "docker not found: you can generate projects, but not run them (install Docker Engine)"
elif ! docker compose version >/dev/null 2>&1; then
  warn "Docker Compose plugin not found: install Compose v2.20+ to run generated stacks"
elif ! docker info >/dev/null 2>&1; then
  warn "Docker daemon not reachable: start Docker before running 'pipecrate up'"
else
  ok "$(docker compose version)"
fi

uv sync --quiet
ok "CLI installed in .venv"

# The web UI is optional: without Node.js the CLI and the API (/api/docs) still work.
if command -v npm >/dev/null; then
  (cd apps/web && npm ci --no-audit --no-fund --silent && npm run build --silent >/dev/null)
  ok "web UI built (apps/web/dist)"
else
  warn "npm not found: skipping the web UI build (install Node.js 20+ to get the UI)"
fi

cat <<'EOF'

Next steps:
  uv run pipecrate ui                      # web UI at http://127.0.0.1:8090
  uv run pipecrate modules list
  uv run pipecrate init my-platform -m trino --dir ~/projects/my-platform
  uv run pipecrate plan -p ~/projects/my-platform
  uv run pipecrate generate -p ~/projects/my-platform

The UI and the CLI use the same core engine; nothing starts until you ask.
EOF
