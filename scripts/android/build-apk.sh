#!/usr/bin/env bash
# Собирает подписанный APK «Holder Sfera» на устройстве.
# aapt2 -> javac -> d8 -> zip -> zipalign -> apksigner
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

# shellcheck source=/dev/null
source "$ROOT/scripts/android/toolchain-check.sh" >/dev/null

APP_DIR="$ROOT/android"
OUT="$APP_DIR/build"
GEN="$OUT/gen"
CLASSES="$OUT/classes"
DEX="$OUT/dex"
MANIFEST="$APP_DIR/AndroidManifest.xml"
KEYSTORE="$APP_DIR/debug.keystore"
FINAL="$OUT/holder-sfera.apk"

rm -rf "$OUT"
mkdir -p "$GEN" "$CLASSES" "$DEX"

echo "[1/6] aapt2 compile"
"$AAPT2" compile --dir "$APP_DIR/res" -o "$OUT/res.zip"

echo "[2/6] aapt2 link"
"$AAPT2" link \
  -o "$OUT/base.apk" \
  -I "$ANDROID_JAR" \
  --manifest "$MANIFEST" \
  --java "$GEN" \
  --min-sdk-version 24 \
  --target-sdk-version 34 \
  "$OUT/res.zip"

echo "[3/6] javac"
mapfile -t JAVA_SRC < <(find "$APP_DIR/src" -name '*.java'; find "$GEN" -name 'R.java')
"$JAVAC" -source 8 -target 8 -Xlint:-options \
  -classpath "$ANDROID_JAR" \
  -d "$CLASSES" \
  "${JAVA_SRC[@]}"

echo "[4/6] d8"
mapfile -t CLASS_FILES < <(find "$CLASSES" -name '*.class')
d8 --lib "$ANDROID_JAR" --min-api 24 --output "$DEX" "${CLASS_FILES[@]}"

cp "$DEX/classes.dex" "$OUT/classes.dex"
python3 - "$OUT/base.apk" "$OUT/classes.dex" <<'PY'
import sys, zipfile
apk, dex = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(apk, "a", zipfile.ZIP_DEFLATED) as z:
    z.write(dex, "classes.dex", compress_type=zipfile.ZIP_STORED)
PY
unzip -l "$OUT/base.apk" | grep -q "classes.dex" || { echo "ERROR: classes.dex not added" >&2; exit 1; }

echo "[5/6] zipalign"
"$ZIPALIGN" -f 4 "$OUT/base.apk" "$OUT/aligned.apk"

echo "[6/6] sign"
if [[ ! -f "$KEYSTORE" ]]; then
  "$KEYTOOL" -genkeypair -v \
    -keystore "$KEYSTORE" \
    -alias androiddebugkey \
    -storepass android -keypass android \
    -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi
"$APKSIGNER" sign \
  --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android \
  --out "$FINAL" \
  "$OUT/aligned.apk"

echo "OK -> $FINAL"
ls -la "$FINAL"
