#!/bin/bash
# Instala el plugin de batería en SwiftBar.
set -euo pipefail
origen="$(cd "$(dirname "$0")" && pwd)/bateria.30s.py"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "Este monitor solo funciona en macOS."; exit 1
fi
if ! xcode-select -p >/dev/null 2>&1; then
  echo "Falta Python 3 de Apple. Ejecuta: xcode-select --install"; exit 1
fi

app="/Applications/SwiftBar.app"
if [ ! -d "$app" ]; then
  if ! command -v brew >/dev/null; then
    echo "Falta SwiftBar. Instálalo desde https://swiftbar.app y repite."; exit 1
  fi
  read -r -p "SwiftBar no está instalado. ¿Instalarlo con Homebrew? [s/N] " respuesta
  case "$respuesta" in
    [sS]*) brew install --cask swiftbar ;;
    *) echo "Instalación cancelada."; exit 1 ;;
  esac
fi

# Se respeta la carpeta de plugins ya configurada en SwiftBar.
carpeta="$(defaults read com.ameba.SwiftBar PluginDirectory 2>/dev/null || true)"
if [ -z "$carpeta" ]; then
  carpeta="$HOME/SwiftBarPlugins"
  defaults write com.ameba.SwiftBar PluginDirectory -string "$carpeta"
fi
carpeta="${carpeta/#\~/$HOME}"
mkdir -p "$carpeta"
destino="$carpeta/bateria.30s.py"

# Una versión previa distinta se guarda fuera de la carpeta de plugins.
if [ -f "$destino" ] && ! cmp -s "$origen" "$destino"; then
  respaldo="$HOME/bateria.30s.py.anterior"
  cp "$destino" "$respaldo"
  echo "Versión anterior guardada en $respaldo"
fi
cp "$origen" "$destino"
chmod +x "$destino"
open "$app"
sleep 2
open -g "swiftbar://refreshallplugins"
echo "Listo. Plugin instalado en $destino"
