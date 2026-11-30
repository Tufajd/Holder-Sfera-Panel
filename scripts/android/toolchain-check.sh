#!/usr/bin/env bash
# Resolves the on-device Android build toolchain and exports it.
# Source this file: `source scripts/android/toolchain-check.sh`
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

ANDROID_JAR="${ANDROID_JAR:-}"
if [[ -z "$ANDROID_JAR" ]]; then
  if [[ -f "$ROOT/toolchain/android.jar" ]]; then
    ANDROID_JAR="$ROOT/toolchain/android.jar"
  else
    ANDROID_JAR="$(ls -1 /usr/lib/android-sdk/platforms/*/android.jar 2>/dev/null | sort -V | tail -1)"
  fi
fi

R8_JAR="${R8_JAR:-$ROOT/toolchain/r8.jar}"
JAVAC="$(command -v javac || true)"
AAPT2="$(command -v aapt2 || true)"
ZIPALIGN="$(command -v zipalign || true)"
APKSIGNER="$(command -v apksigner || true)"
ZIP="$(command -v zip || true)"
KEYTOOL="$(command -v keytool || true)"

d8() { java -cp "$R8_JAR" com.android.tools.r8.D8 "$@"; }

missing=()
[[ -n "$JAVAC" && -x "$JAVAC" ]] || missing+=("javac")
[[ -n "$AAPT2" && -x "$AAPT2" ]] || missing+=("aapt2")
[[ -n "$ZIPALIGN" && -x "$ZIPALIGN" ]] || missing+=("zipalign")
[[ -n "$APKSIGNER" && -x "$APKSIGNER" ]] || missing+=("apksigner")
[[ -n "$ZIP" && -x "$ZIP" ]] || missing+=("zip")
[[ -n "$KEYTOOL" && -x "$KEYTOOL" ]] || missing+=("keytool")
[[ -f "$ANDROID_JAR" ]] || missing+=("android.jar ($ANDROID_JAR)")
[[ -f "$R8_JAR" ]] || missing+=("r8.jar ($R8_JAR)")

if (( ${#missing[@]} )); then
  echo "toolchain-check: MISSING -> ${missing[*]}" >&2
  exit 1
fi

export ROOT ANDROID_JAR R8_JAR JAVAC AAPT2 ZIPALIGN APKSIGNER ZIP KEYTOOL
export -f d8

echo "toolchain-check: OK"
echo "  JAVAC      = $JAVAC"
echo "  AAPT2      = $AAPT2"
echo "  ZIPALIGN   = $ZIPALIGN"
echo "  APKSIGNER  = $APKSIGNER"
echo "  ZIP        = $ZIP"
echo "  KEYTOOL    = $KEYTOOL"
echo "  ANDROID_JAR= $ANDROID_JAR"
echo "  R8_JAR     = $R8_JAR"
