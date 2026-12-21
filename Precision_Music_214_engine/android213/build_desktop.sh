#!/bin/sh
# Desktop build and check of the JNI bridge (does NOT prove Android: it runs on the desktop JVM).
# usage: sh android213/build_desktop.sh <out_dir> <case files...>
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$1; shift
JH=${JAVA_HOME:-$(dirname "$(dirname "$(readlink -f "$(command -v javac)")")")}
OS=linux; [ "$(uname)" = "Darwin" ] && OS=darwin
mkdir -p "$OUT/classes"
${CC:-cc} -std=c99 -O2 -Wall -Wextra -pedantic -fPIC -shared -I"$JH/include" -I"$JH/include/$OS" -I"$HERE/../native213" \
  "$HERE/jni/pm213_jni.c" "$HERE/../native213/pm_kernel.c" -o "$OUT/libpm213jni.so" -lm
javac -d "$OUT/classes" "$HERE/java/com/precisionmusic/pm213/PmKernel.java" "$HERE/desktop_test/PmKernelDesktopTest.java"
java -Dpm213.lib="$OUT/libpm213jni.so" -cp "$OUT/classes" PmKernelDesktopTest "$@"
