# Connecting the Pixel Watch 5 to adb

The watch has never been attached to this PC, so wireless debugging has to be
turned on first. There is no USB data path on a Pixel Watch; the charging
contacts do not carry data, so Wi-Fi debugging is the only route.

Both devices must be on the same network, and the PC must not be on a VPN that
blocks local subnet traffic.

## On the watch

1. Settings, System, About, then tap Build number seven times. Developer
   options appears under Settings, Developer options.
2. In Developer options turn on ADB debugging, then Wireless debugging.
3. Open Wireless debugging and choose Pair new device. The watch shows a
   pairing code and an IP address with a port, for example 192.168.1.42:37105.
   This pairing port is not the same as the connection port.

## On the PC

Pair once, using the address and code from the pairing screen:

    adb pair 192.168.1.42:37105

Enter the six digit code when prompted.

Then connect, using the address and port shown on the main Wireless debugging
screen, which is a different port from the pairing one:

    adb connect 192.168.1.42:5555
    adb devices

The watch should appear as a device. The phone may be attached at the same
time, so pass `-s <serial>` to target the watch specifically.

## Installing

    .\gradlew.bat :wear:assembleDebug
    adb -s <watch-serial> install -r wear\build\outputs\apk\debug\wear-debug.apk

## Notes

The pairing survives reboots but the connection does not. After the watch
restarts, run `adb connect` again. The port changes when wireless debugging is
toggled off and on.

Keep the watch on its charger while building and installing, and take it off
the charger before recording, because a charging watch reports motion
differently and the optical contact is not against skin.
