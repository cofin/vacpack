#!/usr/bin/env bash
set -euo pipefail
IFS=$'\n\t'

BLUE='\033[1;34m'
GREEN='\033[1;32m'
NC='\033[0m'
INFO="${BLUE}ℹ${NC}"
OK="${GREEN}✓${NC}"

if [ "${VACPACK_WRITE_UV_TOML:-0}" = "1" ] || [ -n "${VACPACK_INDEX_URL:-}" ]; then
    index_url="${VACPACK_INDEX_URL:-https://pypi.org/simple}"
    rm -f uv.toml
    echo -e "${INFO} Writing uv.toml targeting ${index_url}..."
    cat <<EOF > uv.toml
exclude-newer = "7 days"

[exclude-newer-package]
ruff = false
zuban = false
uv-build = false

[[index]]
name = "pypi"
url = "${index_url}"
default = true
EOF
    echo -e "${OK} uv.toml configured."
else
    echo -e "${INFO} Using default uv configuration (set VACPACK_WRITE_UV_TOML=1 to generate uv.toml)."
fi
