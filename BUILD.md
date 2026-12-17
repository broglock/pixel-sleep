# Building

The Gradle wrapper JAR is not in this tree, because it is a binary that could
not be fetched where the project was generated. Android Studio supplies its own
Gradle and writes the wrapper on first sync, so opening the project is the
shortest path.

## With Android Studio

1. File, Open, then `C:\Users\bob\Projects\pixel-sleep`.
2. Let it sync. It will download Gradle 8.13, Android Gradle Plugin 8.9.2 and
   Kotlin 2.1.20 the first time, which takes a few minutes. If it offers to
   upgrade AGP, accepting is fine.
3. If it reports a missing SDK platform, accept the offer to install API 35.
4. Build, Make Project, to compile without installing.

After the first sync `gradlew.bat` exists and the command line works:

    .\gradlew.bat :wear:assembleDebug
    .\gradlew.bat :mobile:assembleDebug

## Without Android Studio

If a `gradle` command is already on PATH:

    gradle wrapper --gradle-version 8.13
    .\gradlew.bat :wear:assembleDebug

## Modules

    :wear     the recorder, installed on the Pixel Watch 5
    :mobile   the companion, installed on the phone

## The shared application ID

Both modules install under `ca.simplesecurity.pixelsleep`, set once in
`gradle.properties` as `pixelsleep.applicationId` and read by both build files.
This is not a style choice. The Wearable Data Layer only connects two APKs that
share a package name and a signing certificate, and when they differ nothing
reports an error: the phone simply never finds the watch. Each module keeps its
own Kotlin namespace, so the source stays separated.

Debug builds are signed with the same debug keystore automatically. A release
build needs both modules signed with the same key.

## Versions

    :wear     compileSdk 35, targetSdk 35, minSdk 34
    :mobile   compileSdk 35, targetSdk 35, minSdk 30
    AGP 8.9.2, Kotlin 2.1.20, Gradle 8.13, JDK 17

`targetSdk` must stay at 35. See the README for why: at 36 the platform stops
honouring `BODY_SENSORS` and the raw PPG sensor becomes unreachable.

`minSdk` is 34 because the manifest declares a `health` foreground service
type, which was introduced in API 34.

## Installing

The phone is already attached over USB. The watch needs Wi-Fi debugging, see
`tools\watch-setup.md`. With both attached, pass the serial so adb targets the
right one:

    adb devices
    adb -s <phone-serial> install -r mobile\build\outputs\apk\debug\mobile-debug.apk
    adb -s <watch-serial> install -r wear\build\outputs\apk\debug\wear-debug.apk

After the first install the watch no longer needs adb for anything, because the
companion pulls recordings over Bluetooth.

## Dependencies

Kept small on purpose:

    androidx.core:core-ktx:1.15.0
    androidx.wear:wear:1.3.0                      (wear only)
    androidx.appcompat:appcompat:1.7.0            (mobile only)
    com.google.android.material:material:1.12.0   (mobile only)
    com.google.android.gms:play-services-wearable:18.2.0

There is no Compose in either module. The UI is plain XML views, so there is no
Kotlin compiler plugin to keep in step with the Kotlin version, which is the
usual cause of a Wear OS project failing to build on a different machine.
