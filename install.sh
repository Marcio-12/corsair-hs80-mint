#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if ! command -v sudo >/dev/null 2>&1; then
    printf 'Erro: sudo nao esta instalado.\n' >&2
    exit 1
fi

sudo apt install -y \
    python3 \
    python3-venv \
    python3-pip \
    python3-gi \
    gir1.2-gtk-3.0 \
    gir1.2-ayatanaappindicator3-0.1 \
    wireplumber \
    speech-dispatcher \
    espeak-ng

if [[ ! -e .venv ]]; then
    python3 -m venv --system-site-packages .venv
elif [[ ! -x .venv/bin/pip ]]; then
    printf 'Erro: .venv existe, mas nao contem .venv/bin/pip.\n' >&2
    exit 1
fi

.venv/bin/pip install .

sudo install -D -m 0644 \
    packaging/99-corsair-hs80.rules \
    /etc/udev/rules.d/99-corsair-hs80.rules
sudo udevadm control --reload-rules && sudo udevadm trigger

python3 - \
    packaging/corsair-hs80-tray.desktop \
    "$HOME/.local/share/applications/corsair-hs80-tray.desktop" \
    "$HOME/.config/autostart/corsair-hs80-tray.desktop" \
    "$PWD/.venv/bin/corsair-hs80-tray" <<'PY'
from pathlib import Path
import os
import sys

template_path, *arguments = sys.argv[1:]
desktop_targets = [Path(path) for path in arguments[:-1]]
executable = arguments[-1]
lines = Path(template_path).read_text(encoding="utf-8").splitlines(keepends=True)
exec_entries = [index for index, line in enumerate(lines) if line.startswith("Exec=")]
if len(exec_entries) != 1:
    raise SystemExit(f"Esperada uma linha Exec= no arquivo {template_path}")

escaped_executable = executable.replace("\\", "\\\\").replace('"', '\\"')
lines[exec_entries[0]] = f'Exec="{escaped_executable}"\n'
content = "".join(lines)
for target in desktop_targets:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    os.chmod(target, 0o644)
PY

printf 'Instalacao concluida. Reconecte o HS80 para aplicar a regra udev.\n'
