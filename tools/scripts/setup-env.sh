#!/usr/bin/env bash
set -euo pipefail
IFS=$'\n\t'

BLUE='\033[1;34m'
GREEN='\033[1;32m'
NC='\033[0m'
INFO="${BLUE}ℹ${NC}"
OK="${GREEN}✓${NC}"

if [ -f "/etc/os-release" ] && grep -q "rodete" /etc/os-release; then
    rm -f uv.toml
    echo -e "${INFO} Detected internal environment (Rodete)."
    echo -e "${INFO} Creating uv.toml to configure public PyPI registry..."
    cat <<'EOF' > uv.toml
exclude-newer = "7 days"

[exclude-newer-package]
ruff = false
zuban = false
uv-build = false

[[index]]
name = "pypi"
url = "https://pypi.org/simple"
default = true
EOF
    echo -e "${OK} uv.toml configured."
else
    echo -e "${INFO} Not running on Rodete. Skipping internal environment setup."
fi
