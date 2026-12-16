# Zigbee2mqtt Bridge — Release 2026.1.12

This release adds support for two kinds of device. It follows [2026.1.11](https://github.com/autolog/Zigbee2mqtt_Bridge/releases/tag/2026.1.11) and contains no changes to existing device types.

Both additions were contributed by [simons-plugins](https://github.com/simons-plugins). Thank you.

> **Updating from 2026.1.11:** install over your existing plugin as usual. No device reconfiguration is needed, and existing devices are unaffected.

---

## Highlights

- **New Soil Sensor device type**, for soil moisture sensors such as the HOBEIAN ZG-303Z and the Third Reality 3RSM0347Z.
- **New "Light Level" property** for the Shelly BLU H&T Display ZB, which reports the room as dark, twilight or bright.
- **No more repeated error for the Shelly BLU H&T Display ZB.** The plugin logged a "missing 'device'" error for this device about once a minute; that has stopped.

---

## New Device Support

### Soil Sensor device type
([PR #9](https://github.com/autolog/Zigbee2mqtt_Bridge/pull/9), [Issue #4](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/4))

A new **Soil Sensor** device type whose main sensor value is the Zigbee `soil_moisture` property.

Some soil sensors report soil moisture and air humidity as two separate readings. On those, the Humidity Sensor device type showed the air humidity as the main value. The Soil Sensor type shows the soil moisture, and keeps humidity as a reading of its own.

- Main sensor value — soil moisture, with your choice of units (default `%`) and decimal places.
- Humidity, temperature and illuminance, where the sensor reports them — each as an additional state or as a separate secondary device.
- Battery level and link quality.
- A "hide broadcasts" option for soil moisture messages in the Event Log.

A Soil Sensor device must be associated with the `soil_moisture` property; the device dialog says so if it isn't.

Sensors this has been run with:

| Sensor | Notes |
|--------|-------|
| HOBEIAN ZG-303Z | Reports soil moisture and humidity separately. Supported by Zigbee2mqtt as standard. |
| Third Reality 3RSM0347Z | Reports the same value as both soil moisture and humidity. Needs the Zigbee2mqtt external converter described in Issue #4. |

**Already using a 3RSM0347Z as a Humidity Sensor device?** It carries on working exactly as before, and you don't need to change it: this sensor reports the same value either way.

### Shelly BLU H&T Display ZB (SBHT-103C): Light Level
([PR #10](https://github.com/autolog/Zigbee2mqtt_Bridge/pull/10))

This sensor reports a `light_level` of `dark`, `twilight` or `bright` alongside temperature, humidity and battery.

Temperature Sensor and Humidity Sensor devices now offer a **Light Level** property when the Zigbee device reports one. When ticked:

- the device gains a `lightLevel` text state holding the current value, which you can use in triggers and on control pages;
- changes are logged, with a "hide broadcasts" option.

To turn it on for an existing device, open its settings, tick **Light Level** and save.

The sensor's `dark_threshold` and `bright_threshold` settings are not handled by the plugin; set them in Zigbee2mqtt.

---

## Fixed

### Repeated "missing 'device'" error for the Shelly BLU H&T Display ZB

For this sensor Zigbee2mqtt publishes a second message on a topic ending in `/level`, carrying only the light level. It has none of the device details the plugin expects, so the plugin logged this each time the sensor reported, about once a minute:

```
MQTT topic 'zigbee2mqtt/<device name>/level' is missing 'device' and|or 'ieeAddr' keys in JSON payload
```

That extra message is now ignored. Nothing is lost: the light level is also in the sensor's main message, which is where the plugin reads it from.

A device whose own name happens to end in `/level` is not affected and is processed as normal.

---

## Compatibility

- **Indigo:** Server API 3.4
- **Python:** 3.10+
- Tested on Indigo 2025.2 with Python 3.13

---

## Version history

| Version | Status | Summary |
|---------|--------|---------|
| 2026.1.12 | this release | Soil Sensor device type ([#9](https://github.com/autolog/Zigbee2mqtt_Bridge/pull/9)); Light Level property and `/level` error fix for the Shelly BLU H&T Display ZB ([#10](https://github.com/autolog/Zigbee2mqtt_Bridge/pull/10)) |
| 2026.1.11 | previously published | Dimmer brightness fixes, Adaptive Lighting and Aqara FP1 fixes, quieter pairing |
