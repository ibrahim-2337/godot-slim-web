#!/usr/bin/env bash
# The steps of action.yml. Settings come in as environment variables.
set -euo pipefail
out="${RUNNER_TEMP:-/tmp}/slim-engine"
mkdir -p "$out"
template="$out/slim_web_release.zip"
echo "folder=$out" >> "$GITHUB_OUTPUT"
slim() { python3 "$TOOL/slim.py" "$@"; }
section() { { echo "### $1"; echo '```'; cat "$2"; echo '```'; } >> "$GITHUB_STEP_SUMMARY"; }

options=(--out "$template" --jobs "$(nproc)")
if [ -n "${PARTS:-}" ]; then options+=(--with "$PARTS"); fi
if [ "${SMALLEST:-}" = true ]; then options+=(--smallest); fi
read -ra keep <<< "${KEEP:-}"
for name in "${keep[@]}"; do options+=(--keep "$name"); done
if [ -n "${PROJECT:-}" ]; then
  bash "$TOOL/ci/get_godot.sh"
  export PATH="$HOME/godot-test:$PATH"
  # Lets the scan read what imported 3D files contain. Import errors show up again in the test, if they matter.
  godot --headless --path "$PROJECT" --import > "$out/import.log" 2>&1 || true
  options=("$PROJECT" "${options[@]}")
fi

slim setup
slim build "${options[@]}" 2>&1 | tee "$out/build.txt"
cp "$TOOL/GODOT_LICENSE.txt" "$TOOL/GODOT_COPYRIGHT.txt" "$out/"
echo "template=$template" >> "$GITHUB_OUTPUT"
section "Your engine" "$out/build.txt"

if [ -n "${PROJECT:-}" ]; then
  read -ra keys <<< "${KEYS:-}"
  worst=0
  for browser in ${BROWSERS:-google-chrome}; do
    result=0
    slim test "$PROJECT" --template "$template" --browser "$browser" --pictures "$out/pictures/$browser" --until "${UNTIL:-}" --keys "${keys[@]}" 2>&1 \
      | tee "$out/test_$browser.txt" || result=$?
    section "Test against the official engine, in $browser" "$out/test_$browser.txt"
    if [ "$result" = 2 ]; then
      echo "::warning::No new errors in $browser, but the pictures differ. Compare them in the slim-engine download."
    elif [ "$result" != 0 ]; then
      echo "::error::The test in $browser failed. The engine is in the download anyway, with the details."
      worst=$result
    fi
  done
  exit "$worst"
fi
