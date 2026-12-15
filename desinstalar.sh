#!/bin/bash
# Elimina el plugin. SwiftBar y el registro de lecturas se conservan.
set -euo pipefail
carpeta="$(defaults read com.ameba.SwiftBar PluginDirectory 2>/dev/null || echo "$HOME/SwiftBarPlugins")"
carpeta="${carpeta/#\~/$HOME}"
rm -f "$carpeta/bateria.30s.py"
open -g "swiftbar://refreshallplugins" 2>/dev/null || true
echo "Plugin eliminado."
echo "Para borrar el registro: rm -r \"$HOME/Library/Application Support/MonitorBateria\""
echo "Para quitar SwiftBar:    brew uninstall --cask swiftbar"
