#!/usr/bin/env bash
# Puts Godot and its web export templates in ~/godot-test, for the test on a build server.
set -euo pipefail
version=4.8-stable
base="https://github.com/godotengine/godot/releases/download/$version"
folder="$HOME/godot-test"
templates="$HOME/.local/share/godot/export_templates/${version/-/.}"
if [ ! -x "$folder/godot" ]; then
  work=$(mktemp -d)
  curl -sSfL -o "$work/godot.zip" "$base/Godot_v${version}_linux.x86_64.zip"
  curl -sSfL -o "$work/templates.tpz" "$base/Godot_v${version}_export_templates.tpz"
  sha256sum --check --quiet <<SUMS
df6cc1aa1dab73ae61bfe9607a4cbcd8e9d8312f1c2792bc7234c2c3bb3b8893  $work/godot.zip
b8469c093e25fab3b78c8e3e12474cd962550116ba363eac7bb83adc9c730c78  $work/templates.tpz
SUMS
  mkdir -p "$folder"
  unzip -q -j "$work/templates.tpz" "templates/web*.zip" templates/version.txt -d "$folder/templates"
  unzip -q -j "$work/godot.zip" -d "$work"
  mv "$work/Godot_v${version}_linux.x86_64" "$folder/godot"
  rm -rf "$work"
fi
mkdir -p "$templates"
cp "$folder"/templates/* "$templates/"
