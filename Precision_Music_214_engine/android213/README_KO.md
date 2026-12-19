# Precision Music 213/214 — 안드로이드 JNI 다리

## 상태(214에서 다시 측정)

| 항목 | 상태 | 근거 |
|---|---|---|
| NDK 빌드(CMakeLists.txt) | **VERIFIED** | 공식 Android NDK r30(`android-ndk-r30-linux.zip`, SHA-1이 공식 목록과 일치)의 CMake 툴체인으로 arm64-v8a, armeabi-v7a, x86_64, x86 네 ABI를 빌드했습니다. 각 `libpm213jni.so`의 ELF 기계 종류, bionic `libc.so`/`libm.so` 의존, `Java_..._PmKernel_*` 네 진입점을 확인합니다(`qa/universal214/test_android214_ndk.py`). |
| ARM 코드 실행(arm64-v8a, armeabi-v7a) | **VERIFIED(qemu-user, bionic 정적 실행 파일)** | 같은 JNI·커널 소스를 bionic에 정적으로 묶고 `ndk_test/jni_harness.c`(JNIEnv 대역)로 qemu-aarch64/qemu-arm에서 5개 사례를 실행해 Python 기준값과 일치했습니다. ART 위의 ARM 실행은 아닙니다. |
| 안드로이드 ART에서 실행 | **VERIFIED(에뮬레이터, x86_64·x86)** | 공식 안드로이드 에뮬레이터(시스템 이미지 `sdk_phone_x86_64`, Android 11/API 30, ART 2.1.0)에서 `dalvikvm64`/`dalvikvm32`가 NDK로 빌드한 x86_64/x86 라이브러리를 불러 5개 사례 모두 PASS(`qa/universal214/test_android214_emulator.py`). |
| 설치한 APK에서 실행 | **VERIFIED(에뮬레이터)** | `apk/build_apk.sh`가 aapt2·d8·zipalign·apksigner로 네 ABI 라이브러리를 담은 APK를 만들고, `adb install` 후 `am instrument`로 실행했습니다. `PmKernel`이 `System.loadLibrary("pm213jni")`로 APK의 `lib/x86_64/`(기본 설치)와 `lib/x86/`(`--abi x86` 설치)에서 라이브러리를 불러 5개 사례 모두 PASS, `version=213000`. |
| 실제 휴대폰(물리 기기) | **UNVERIFIED** | 이 작업 환경에는 물리 기기가 없습니다. |
| ART 위의 ARM 실행 | **UNVERIFIED** | x86_64 호스트에서 쓸 수 있는 Android 11 이미지는 x86_64/x86 ABI만 지원하고 ARM 변환층이 없습니다. ARM은 qemu-user 정적 실행으로만 확인했습니다. |
| 에뮬레이터 가속 | 참고 | KVM이 없어 소프트웨어 에뮬레이션(TCG, `ANDROID_I_WANT_MY_TCG=yes`, `-accel off`)으로 실행했습니다. 부팅에 약 5분 걸렸습니다. |

원본 212.0.12 패키지에는 안드로이드 소스가 0개였습니다. 이 폴더는 213에서 새로 만들고 214에서 빌드·실행했습니다.

## 들어 있는 것

- `jni/pm213_jni.c`: `version`, `kweightCoeffs(sr)`, `peak(x)`, `integratedLufs(interleaved, channels, sr)` 네 함수. 계산은 `native213/pm_kernel.c`를 그대로 씁니다. 214에서 `-ffp-contract=off`를 넣어 ARM에서도 곱셈·덧셈 융합 없이 데스크톱과 같은 비트 결과가 나오게 했습니다.
- `java/com/precisionmusic/pm213/PmKernel.java`: 자바 쪽 선언. `-Dpm213.lib=<경로>`가 있으면 그 파일을, 없으면 `System.loadLibrary("pm213jni")`를 부릅니다.
- `CMakeLists.txt`: NDK CMake 툴체인용(안드로이드 Gradle의 `externalNativeBuild { cmake { ... } }`에도 쓸 수 있음).
- `desktop_test/PmKernelDesktopTest.java`, `build_desktop.sh`: PC의 JVM에서 같은 코드를 검사하는 도구(ART에서도 dex로 바꿔 그대로 씀).
- `ndk_test/jni_harness.c`: JVM 없이 bionic 실행 파일로 JNI 함수를 부르는 최소 JNIEnv 대역(qemu-user 검사용).
- `apk/`: 검사용 APK(`AndroidManifest.xml`, `src/.../PmApkCheck.java` 계측 클래스, `build_apk.sh`). 화면이나 권한이 없고 `am instrument -w com.precisionmusic.pm213.check/com.precisionmusic.pm213.PmApkCheck`로만 실행합니다.

## 검사 방법

```
# 1) NDK 빌드 + qemu-user ARM 실행
PM214_ANDROID_NDK=/경로/android-ndk-r30 python3 -m pytest -q qa/universal214/test_android214_ndk.py
# 2) 에뮬레이터/기기(adb에 부팅 완료로 보여야 함): ART + APK
ANDROID_SDK=/경로/android_sdk python3 -m pytest -q -s qa/universal214/test_android214_emulator.py
```

필요한 것이 없으면 테스트는 SKIP으로 표시됩니다(PASS가 아닙니다). 사용한 SDK 구성요소: platform-tools r37.0.3, build-tools 37.0.0, platform android-30 r03, emulator 37.3.10, 시스템 이미지 android-30 default x86_64 r11(모두 공식 저장소 목록의 SHA-1과 일치 확인).

APK는 시험용 키로 서명되어 있습니다. 배포용이 아닙니다.
