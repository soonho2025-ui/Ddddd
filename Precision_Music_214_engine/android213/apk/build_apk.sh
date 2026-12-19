#!/bin/sh
# Builds the PM213 JNI check APK (214) from the official SDK build tools and the NDK-built libraries.
# usage: sh android213/apk/build_apk.sh <out_dir> <ndk_build_root (holds <abi>/libpm213jni.so)> <case files...>
# env: ANDROID_SDK (default /home/user/work/android_sdk), BUILD_TOOLS (default 37.0.0), PLATFORM (default android-11)
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$1; LIBS=$2; shift 2
SDK=${ANDROID_SDK:-/home/user/work/android_sdk}
BT=$SDK/build-tools/${BUILD_TOOLS:-37.0.0}
JAR=$SDK/platforms/${PLATFORM:-android-11}/android.jar
rm -rf "$OUT"; mkdir -p "$OUT/classes" "$OUT/dex" "$OUT/assets/cases" "$OUT/stage"
for f in "$@"; do cp "$f" "$OUT/assets/cases/"; done
javac --release 8 -nowarn -cp "$JAR" -d "$OUT/classes" "$HERE/../java/com/precisionmusic/pm213/PmKernel.java" \
  "$HERE/src/com/precisionmusic/pm213/PmApkCheck.java" 2>/dev/null
"$BT/d8" --min-api 24 --lib "$JAR" --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')
"$BT/aapt2" link -o "$OUT/base.apk" --manifest "$HERE/AndroidManifest.xml" -I "$JAR" -A "$OUT/assets"
cp "$OUT/dex/classes.dex" "$OUT/stage/"
for abi in arm64-v8a armeabi-v7a x86_64 x86; do
  mkdir -p "$OUT/stage/lib/$abi"; cp "$LIBS/$abi/libpm213jni.so" "$OUT/stage/lib/$abi/"
done
(cd "$OUT/stage" && python3 -I -c "
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1], 'a', zipfile.ZIP_DEFLATED)
for p in sys.argv[2:]: z.write(p, p)
z.close()" "$OUT/base.apk" classes.dex lib/arm64-v8a/libpm213jni.so lib/armeabi-v7a/libpm213jni.so lib/x86_64/libpm213jni.so lib/x86/libpm213jni.so)
"$BT/zipalign" -f -p 4 "$OUT/base.apk" "$OUT/aligned.apk"
[ -f "$OUT/../pm214-debug.keystore" ] || keytool -genkeypair -keystore "$OUT/../pm214-debug.keystore" -storepass android \
  -keypass android -alias pm214 -keyalg RSA -keysize 2048 -validity 3650 -dname "CN=PM214 test key" >/dev/null 2>&1
"$BT/apksigner" sign --ks "$OUT/../pm214-debug.keystore" --ks-pass pass:android --ks-key-alias pm214 --out "$OUT/pm213-jni-check.apk" "$OUT/aligned.apk"
"$BT/apksigner" verify "$OUT/pm213-jni-check.apk"
echo "APK $OUT/pm213-jni-check.apk"
