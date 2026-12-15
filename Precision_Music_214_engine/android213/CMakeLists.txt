# Android NDK build of the JNI bridge (externalNativeBuild { cmake { path "android213/CMakeLists.txt" } }).
# 214: built with the official Android NDK r30 for arm64-v8a, armeabi-v7a, x86_64 and x86
# (qa/universal214/test_android214_ndk.py). Not yet run on an Android device or under ART.
cmake_minimum_required(VERSION 3.18)
project(pm213jni C)
set(CMAKE_C_STANDARD 99)
add_library(pm213jni SHARED
    ${CMAKE_CURRENT_LIST_DIR}/jni/pm213_jni.c
    ${CMAKE_CURRENT_LIST_DIR}/../native213/pm_kernel.c)
target_include_directories(pm213jni PRIVATE ${CMAKE_CURRENT_LIST_DIR}/../native213)
target_link_libraries(pm213jni m)
# no fused multiply-add contraction: the same rounding as the desktop build (-std=c99) and the Python reference
target_compile_options(pm213jni PRIVATE -ffp-contract=off)
