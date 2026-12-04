#!/usr/bin/env bash
# Install or upgrade PipeCrate with Docker Compose. Safe to run again: existing settings
# and data are kept, and settings added in a new version are appended to deploy/.env.
# On Windows, use deploy/install.ps1 (or run this one in WSL or Git Bash).
#   --no-start   only create or update deploy/.env (to change settings before starting)
set -euo pipefail
cd "$(dirname "$0")"

start=true
for arg in "$@"; do
  case "$arg" in
    --no-start) start=false ;;
    *) echo "Unknown option: $arg (use --no-start)" >&2; exit 2 ;;
  esac
done

if $start; then
  command -v docker >/dev/null || { echo "Docker is required: https://docs.docker.com/get-docker/" >&2; exit 1; }
  docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required." >&2; exit 1; }
  docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker (Docker Desktop: wait for 'Engine running'), then run this again." >&2; exit 1; }
fi

random_value() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32 || true; }
filled() {
  set -- "${1%$'\r'}"  # a file saved with Windows line endings
  if [[ "$1" == *=__GENERATE__ ]]; then echo "${1%=__GENERATE__}=$(random_value)"; else echo "$1"; fi
}

umask 077
if [[ ! -f .env ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do filled "$line"; done < .env.example > .env
  echo "Created deploy/.env with generated passwords (mode 600). Do not commit it."
else
  added=()
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ "$line" =~ ^([A-Z][A-Z0-9_]*)= ]] || continue
    key="${BASH_REMATCH[1]}"
    grep -qE "^${key}=" .env && continue
    if [[ ${#added[@]} -eq 0 ]]; then printf '\n# Added by install.sh\n' >> .env; fi
    filled "$line" >> .env
    added+=("$key")
  done < .env.example
  if [[ ${#added[@]} -gt 0 ]]; then echo "Added to deploy/.env: ${added[*]}"; fi
fi

if ! $start; then
  echo "deploy/.env is ready. Start PipeCrate with: ./deploy/install.sh"
  exit 0
fi

files=(-f compose.yaml)
if [[ -f compose.override.yaml ]]; then files+=(-f compose.override.yaml); fi
docker compose --env-file .env "${files[@]}" up -d --build --wait

port=$(grep -E '^PIPECRATE_PORT=' .env | cut -d= -f2 || true)
echo
echo "PipeCrate is running: http://127.0.0.1:${port:-8070}"
echo "Sign in as admin. The password is PIPECRATE_ADMIN_PASSWORD in deploy/.env."
