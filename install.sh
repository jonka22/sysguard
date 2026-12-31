#!/bin/sh
# Установка на Fedora: зависимости и значок в меню приложений.
set -e
DIR=$(cd "$(dirname "$0")" && pwd)
sudo dnf install -y python3-pyside6 python3-psutil libnotify clamav clamav-freshclam clamd
# Базы вирусов: скачать сейчас и обновлять автоматически. Без них остальное работает.
sudo freshclam || echo "Базы вирусов не скачались, повтори позже: sudo freshclam"
sudo systemctl enable --now clamav-freshclam || true
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/sysguard.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SysGuard
Comment=Монитор системы в реальном времени
Exec=python3 -m sysguard
Path=$DIR
Icon=security-high
Categories=System;Monitor;
Terminal=false
DESKTOP
# Модель для 3D-персонажа. Без неё остаются рисованные.
MODELS="${XDG_DATA_HOME:-$HOME/.local/share}/sysguard/models"
if [ ! -e "$MODELS/pixiv.vrm" ]; then
    mkdir -p "$MODELS"
    if curl -fsSL -o "$MODELS/pixiv.part" https://raw.githubusercontent.com/pixiv/three-vrm/dev/packages/three-vrm/examples/models/VRM1_Constraint_Twist_Sample.vrm \
        && echo "12c2b97e95e700783a6a550dc0eee2d7880aeedccef9ae67bc4c5a2f0f2631a2  $MODELS/pixiv.part" | sha256sum -c --quiet; then
        mv "$MODELS/pixiv.part" "$MODELS/pixiv.vrm"
    else
        rm -f "$MODELS/pixiv.part"
        echo "Модель 3D-персонажа не скачалась, это необязательно."
    fi
fi
echo "Готово. Найди SysGuard в меню приложений."
