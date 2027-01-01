#!/usr/bin/env bash
# Puts Godot and its web export templates in ~/godot-test/VERSION, for the test on a build server.
# Usage: get_godot.sh VERSION EDITOR_SHA256 TEMPLATES_SHA256   (what `slim.py version` prints)
set -euo pipefail
version=$1
base="https://github.com/godotengine/godot/releases/download/$version"
folder="$HOME/godot-test/$version"
templates="$HOME/.local/share/godot/export_templates/${version/-/.}"
if [ ! -x "$folder/godot" ]; then
  work=$(mktemp -d)
  curl -sSfL -o "$work/godot.zip" "$base/Godot_v${version}_linux.x86_64.zip"
  curl -sSfL -o "$work/templates.tpz" "$base/Godot_v${version}_export_templates.tpz"
  sha256sum --check --quiet <<SUMS
$2  $work/godot.zip
$3  $work/templates.tpz
SUMS
  mkdir -p "$folder"
  unzip -q -j "$work/templates.tpz" "templates/web*.zip" templates/version.txt -d "$folder/templates"
  unzip -q -j "$work/godot.zip" -d "$work"
  mv "$work/Godot_v${version}_linux.x86_64" "$folder/godot"
  rm -rf "$work"
fi
mkdir -p "$templates"
cp "$folder"/templates/* "$templates/"
