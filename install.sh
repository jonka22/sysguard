#!/bin/sh
# Установка на Fedora: зависимости и значок в меню приложений.
set -e
DIR=$(cd "$(dirname "$0")" && pwd)
sudo dnf install -y python3-pyside6 python3-psutil libnotify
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
echo "Готово. Найди SysGuard в меню приложений."
