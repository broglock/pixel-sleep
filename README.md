# pixel-sleep

Overnight sleep recording on a Pixel Watch 5, with cardiopulmonary coupling
analysis of the kind the SleepImage system performs.

Local path: `C:\Users\bob\Projects\pixel-sleep`

Related: `C:\Users\bob\Projects\sleepimage` holds the earlier work on getting
data out of the SleepImage ring and phone app.

## What this is not

Not a medical device, and nothing it produces is a diagnosis. The coupling
analysis is a reimplementation of the published method, not the cleared
SleepImage algorithm, and its numbers are not interchangeable with SleepImage
output or with a sleep study. Saturation comes from an undocumented sensor
through coefficients that need calibrating before any absolute value means
anything.

## Why it works this way

SpO2 on a Pixel Watch is closed to third party apps. Health Services has no
SpO2 data type, and the saturation Google Health records is available to system
apps only. What Health Connect exposes is a read only `OxygenSaturationRecord`
carrying last night's summary, which is not enough to compute a desaturation
index or a hypoxic burden.

The raw optical front end is reachable. It is published as a vendor sensor
through the ordinary Android `SensorManager`, under the string type
`com.google.wear.sensor.ppg`, at 100 Hz. Each sample is one value per LED and
photodiode time slot. Google documents neither the slot order nor which slots
are driven, so the app measures that rather than assuming it. The crown
electrode is similarly reachable as `com.google.sensor.ecg`, which this version
does not use.

From one 100 Hz optical stream all three inputs the analysis needs are
available: heart period from beat to beat timing, a respiration surrogate from
pulse amplitude modulation, and saturation from the ratio of the red and
infrared pulsatile fractions.

### Target SDK is deliberately 35

Android 16, API level 36, replaced `BODY_SENSORS` with granular
`android.permission.health.*` permissions. An app targeting 36 cannot reach the
raw sensor through `BODY_SENSORS` any more. Wear OS apps are allowed to target
35 on Play, so the module targets 35 and declares both permission sets. Raising
`targetSdk` to 36 will stop the recorder working until the health permission
path is confirmed on hardware.

## Layout

    wear/        Wear OS recorder, Kotlin, plain views, no Compose
    mobile/      phone companion, pulls recordings off the watch
    analysis/    Python pipeline and report generator
    tools/       synthetic night generator, validation, adb helpers
    data/        pulled recordings, one directory per session
    reports/     generated PNG, HTML and JSON

## Prerequisites

- Android Studio with the Android SDK, or a command line SDK install. JDK 17.
- `adb` on PATH. Already present on win10goob.
- Python 3.10 or later with `numpy`, `scipy` and `matplotlib`.
  `pip install -r analysis\requirements.txt`
- A fingertip pulse oximeter, for the one point saturation calibration.

## Recording a night

1. Build and install. See `tools\watch-setup.md` for pairing the watch, which
   has to happen over Wi-Fi because the Pixel Watch charging contacts carry no
   data.

        .\gradlew.bat :wear:assembleDebug
        adb -s <watch-serial> install -r wear\build\outputs\apk\debug\wear-debug.apk

2. Open the app once and grant the sensor and notification permissions.

3. Press Sensor list and confirm that PPG resolves to
   `com.google.wear.sensor.ppg`. If it says NOT FOUND, nothing else will work;
   `adb shell dumpsys sensorservice` lists what the watch actually offers.

4. Press Probe channels, hold still for thirty seconds, and note which slots
   come back as red, infrared and green. The analysis repeats this over the
   whole night, so the on watch result is a sanity check rather than the final
   answer.

5. Press Start recording before bed and Stop in the morning.

6. Pull and analyse. The companion app on the phone does the first hop over
   Bluetooth, into `Downloads/PixelSleep/<session>` where a file manager or USB
   can reach it. Then:

        .\tools\pull-session.ps1 -From Phone -Latest
        cd analysis
        python analyze.py ..\data\<session> --out ..\reports

   To skip the phone and take it straight off the watch over Wi-Fi debugging,
   use `-From Watch` instead.

## The phone companion

Open it with the watch nearby. It lists the nights on the watch with their size
and duration, pulls one over Bluetooth, deletes one from the watch, and starts
or stops a recording remotely.

Transfer is the slow part. A full night is somewhere around 64 MB and Bluetooth
between a watch and a phone runs at roughly 150 KB/s, so expect several minutes
rather than seconds. The app estimates it before you tap and shows the measured
rate while it runs. Keep both devices close, and do not expect it to finish in
the background if the phone is locked and walked away from.

Recordings land in `Downloads/PixelSleep/<session>`, which is deliberate.
Anything under `Android/data` is unreachable over USB on a modern Android, and
the point of the companion is to get a night onto this PC without adb.

## Calibrating saturation

Until calibrated, saturation uses a = 110 and b = 25 in `SpO2 = a - b * R`,
which gives the right shape and an offset that can be several percent out.
Desaturation counts survive a constant offset; the mean does not.

To calibrate, wear a fingertip oximeter during a two minute recording, note a
steady reference reading, then pass the corrected intercept:

    python analyze.py ..\data\<session> --channels-only

Read the ratio for that period, then solve `a = reference + 25 * R` and pass it
as `--cal-a`.

## Validating against the SleepImage ring

The ring is the better reference here, because it is cleared and it reports an
sAHI for the same night. Wearing both and comparing is the way to find out
whether this implementation is measuring anything real.

One threshold in `analysis/pixelsleep/cpc.py` has not been validated against
any reference: `NARROW_BAND_CONCENTRATION`, which decides when low frequency
coupling is a narrow enough line to count as periodic breathing. On synthetic
nights 0.95 separates a fixed apnoea cycle from a wandering instability. On
real recordings it may not. The per window concentration value is kept in the
result, so a night can be rescored at a different threshold with
`--narrow-threshold` without recomputing anything.

## Comparing against Google Health

A Google Takeout sleep export can be overlaid:

    python analyze.py ..\data\<session> --out ..\reports --takeout <takeout-dir>

The export carries sessions, thirty second stages and a composite score. It
carries no oximetry at all, which is the gap this project exists to fill. Note
that Google's stages and the coupling stages measure different things: light,
deep and REM describe EEG depth, while stable and unstable describe how
regularly heart period and breathing move together. Expect close agreement on
sleep against wake and disagreement on depth.

## Testing without a recording

    python tools\make_synthetic.py data\synthetic-night --hours 3
    python tools\validate.py data\synthetic-night

The generator builds a night from labelled segments with known breathing
frequencies, apnoea cycles and saturation floors, so the validator can report
how much of it the pipeline recovers. As of 17 December 2026 it recovers 100
percent of the staging, the correct red, infrared and green slots, a saturation
nadir within 0.5 percent of the designed floor, and 15 of 17 periodic breathing
windows with 7 false positives in the unstable segment.

## Costs

Raw PPG at 100 Hz is the expensive part. Roughly 13 percent of battery per
hour, and about 8 MB per hour after compression. An eight hour night is near
the limit of a full charge, so start from 100 percent.

## Known limits

- Starting a recording from the phone may not work. A Data Layer message
  arrives in the background, and Android 12 and later refuse a foreground
  service started from there. The watch reports the refusal and the phone shows
  it, but the reliable way to start a night is the button on the watch.

- Beat detection runs on the green slot, which has the strongest wrist pulse.
  A loose strap degrades it before it degrades the red and infrared slots.
- Coupling needs a 512 second window, so recordings under about ten minutes
  produce nothing.
- Sleep onset and conclusion come from movement alone. Lying awake and still
  will be scored as sleep.
- The crown ECG sensor is not recorded. It would give a cleaner interval series
  than PPG but needs a finger held on the crown, so it cannot run overnight.
