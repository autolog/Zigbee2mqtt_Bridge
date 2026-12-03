# Zigbee2mqtt Bridge — Release 2026.1.11

This release rolls up all changes since the **2026.1.4** pre-release. It includes versions 2026.1.5 through 2026.1.10, which were not separately published.

> **Updating from 2026.1.4:** install over your existing plugin as usual. No device reconfiguration is needed, and existing devices pick up the fixes straight away:
> - Humidity Sensor devices whose main value was stuck at 0 start updating with their next reading.
> - Radar Sensor devices (e.g. Aqara FP1) with "Presence Event" unticked start receiving presence updates again.
> - White-temperature commands, for example from Apple Adaptive Lighting, are sent exactly as requested.
> - Dimmers report the brightness you set, and a dimmer turned right down stays on at 1%.
> - Multi-channel dimmers whose L2/L3 channels are separate Indigo devices are re-linked automatically the first time the plugin starts. One line per channel is logged: *"Repaired link from … to secondary dimmer …"*.
>
> **Updating from a version earlier than 2026.1.4?** Read the [2026.1.4 release notes](https://github.com/autolog/Zigbee2mqtt_Bridge/releases/tag/2026.1.4) as well. That release upgraded the bundled MQTT library and changed how the plugin reconnects to the broker.

---

## Highlights

- **Dimmer brightness is now exact.** A level set from Indigo reads back as that level, instead of one lower. A dimmer turned right down no longer flips between "on at 100%" and "off at 0%".
- **Multi-channel dimmers: the L2 and L3 channels now work as separate Indigo devices.** Before, those devices never received updates and every message from the dimmer logged an error.
- **Pairing a Zigbee device no longer logs errors.** Devices that Zigbee2mqtt is still interviewing are now deferred quietly and picked up automatically once identified.
- **Apple Adaptive Lighting now works correctly with white-temperature bulbs.** Commanded white temperatures are sent to the bulb exactly as requested, instead of being rounded to preset values — this stops the command loop that re-issued the same white temperature every few seconds.
- **Aqara FP1: presence updates now work with "Presence Event" disabled.** Presence-only mode gives clean occupancy without lingering "on" states.
- **Humidity Sensor devices now update properly.** The main sensor value on a Humidity Sensor device was never updated and repeated errors were logged; this is fixed.
- **New device supported:** Third Reality Smart Soil Moisture Sensor Gen2 (3RSM0347Z), via the Humidity Sensor device type.

---

## Fixed

### Dimmer brightness read back one lower than it was set
([Issue #7](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/7))

Indigo uses brightness 0–100 and Zigbee uses 0–255. The plugin cut off the fraction when converting in both directions, so most levels came back one lower than set. For example, setting 75 sent 191 to the device, and 191 was read back as 74. Automations that compared the brightness with the level they had set could keep re-sending it.

Both conversions now round. All 100 levels read back exactly, and a device at its maximum (254 or 255) reads as 100%.

### Dimmer at its lowest setting flipped between "on at 100%" and "off at 0%"
([Issue #8](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/8))

A dimmer that was on at the lowest raw brightness of 1, such as a Samotech SM323_v2 with its dial turned fully down, was converted to 0%. Indigo then received "on" and "brightness 0" in the same update. On a dimmer those two contradict each other, so Indigo showed the device either on at 100% or off at 0%, depending on what had changed before.

A device that is on now never reads lower than 1%. It shows as on at 1%, and a device reporting OFF still shows as off at 0%.

### Multi-channel dimmers: L2/L3 secondary devices never updated

On a multi-channel dimmer with channels L2 and L3 set up as separate Indigo devices, a typo meant the main device never recorded which devices they were. As a result:

- the L2 and L3 devices never received brightness or on/off updates;
- every message from the dimmer logged an error (`KeyError: 0`).

Now:

- New L2/L3 devices are linked correctly.
- Existing L2/L3 devices are re-linked automatically the first time the plugin starts. One line per channel is logged: *"Repaired link from … to secondary dimmer …"*. Saving the link restarts that device once.
- Each channel's on/off is now read from that channel's own state. Before, it used the dimmer's main state, which could mark a lit channel as off.
- A channel with no separate device, or one whose device has been deleted, is skipped quietly instead of logging an error. This also applies to the channels of multi-outlet and multi-switch devices.
- An invalid (null) brightness on a channel is discarded quietly instead of logging an error.

### Errors logged while a newly paired device is being interviewed

When a Zigbee device was paired (or an existing device re-paired), the plugin logged an error such as:

```
Zigbee2mqtt Bridge Error: ''definition'' in module 'zigbeeHandler.py',
method 'handle_zigbee_coordinator_topic_devices'
```

once for every device-list update Zigbee2mqtt published during the interview — often several times in the same second. While a device is being interviewed, Zigbee2mqtt lists it without a device definition (the definition only arrives when the interview completes), and the plugin assumed one was always present.

The error also had a hidden side effect: it stopped processing of the whole device list, so any devices listed after the one being interviewed missed that update too.

Now:

- A device without a definition is skipped without an error, and one informational line is logged for it: *"…is not yet identified by Zigbee2mqtt (interview in progress or device unsupported)…"*.
- When the interview completes, the device is picked up automatically from Zigbee2mqtt's next device-list update, and a second line confirms it *"…has now been identified by Zigbee2mqtt and is available"*. No plugin restart is needed.
- A device being **re-paired** keeps its existing details (model, vendor, properties) during the re-interview, instead of having them cleared.
- All other devices in the list continue to be processed normally.
- A device that Zigbee2mqtt can never identify (unsupported) is logged once and then ignored, rather than producing an error on every update.

### Aqara FP1: unticking "Presence Event" silently stopped all presence updates
([Issue #6](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/6))

On a Radar Sensor device (e.g. Aqara FP1 / RTCZCGQ11LM), disabling the "Presence Event" property while keeping "Presence" enabled caused all presence updates to stop silently — `onOffState` and `presence` froze at their last values with nothing logged. The FP1 always includes both `presence` and `presence_event` in its payloads, and the processing logic required both properties to be enabled whenever both keys were present.

Presence updates are now processed whenever the "Presence" property is enabled, with the presence-event handling applied additively only when "Presence Event" is also enabled:

- **Both enabled** — behaviour unchanged: presence events such as "enter"/"approach" turn the device on immediately, and the `presenceEvent` state is updated.
- **Presence only** — `onOffState` and `presence` now update cleanly, driven purely by the radar's presence detection. This also gives the clean occupancy behaviour that motivated disabling the option: stale "enter" events no longer hold the device on after presence has ended, so no filtering workaround is needed.

### White temperature quantisation / Adaptive Lighting command loop
([Issue #5](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/5))

Commanded white temperatures were snapped to the nearest entry in a table of preset Kelvin values before being converted to mireds and sent to the bulb. Around the warm end of the range (2000–2500K) — exactly where Apple Adaptive Lighting operates in the evening — the presets were far apart, so a request such as 2347K was silently sent as 2500K. Controllers (e.g. Adaptive Lighting via a Matter/HomeKit bridge) saw the device state disagree with what they had commanded and re-asserted the same command every ~3 seconds, indefinitely.

White temperature commands are now converted directly and exactly (`round(1,000,000 / kelvin)`), and the reverse conversion when the bulb reports its state uses proper rounding as well. The command → device state → controller round trip now converges instead of oscillating. Verified across the full Adaptive Lighting range (2200K–6500K).

Also in this area:
- White level percentages are now rounded (not truncated) when converted to the 0–255 range.
- A bulb reporting a colour temperature of 0 no longer causes an error log entry; the event is discarded like other invalid payloads.
- A White Level command sent to a device whose white temperature has never been set (or reads as invalid) no longer risks an error; the device is switched into white mode at a safe default of 1500K, matching previous behaviour.

### Humidity Sensor main state never updated
(Reported in [Issue #4](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/4))

On a Humidity Sensor device, humidity readings were written to a state that does not exist in the device's default configuration, so the main sensor value stayed at 0 and every reading logged an error ("…for missing humidity state"). Humidity is now correctly routed to the device's main sensor value, and the humidity state icon is set. Additionally, unchanged readings are no longer logged as updates when decimal places are limited.

---

## New Device Support

### Third Reality Smart Soil Moisture Sensor Gen2 (3RSM0347Z)
([Issue #4](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/4))

With the Humidity Sensor fix above, this soil moisture sensor is supported using the **Humidity Sensor** device type (it reports its soil moisture reading through the standard humidity property). Configure it with the humidity, temperature and battery properties enabled:

- Main sensor value — soil moisture (%)
- `temperature` state — temperature
- `batteryLevel` state — battery (%)

Requires Zigbee2mqtt with the device's external converter (the device is not yet in Zigbee2mqtt core — see the linked issue). Support for additional soil moisture sensors is being evaluated.

---

## Under the hood (2026.1.6)

- Completed the internal consolidation of message-processing code into the `processors/` modules. All processing logic now lives in exactly one place. This was verified to be behaviour-identical — no functional change.

---

## Compatibility

- **Indigo:** Server API 3.4
- **Python:** 3.10+
- Tested on Indigo 2025.2 with Python 3.13

---

## Version history covered by this release

| Version | Status | Summary |
|---------|--------|---------|
| 2026.1.11 | this release | Exact dimmer brightness ([#7](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/7)); a dimmer at its lowest setting stays on at 1% ([#8](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/8)); multi-channel dimmer L2/L3 devices fixed |
| 2026.1.10 | unpublished | No errors when pairing a device; interviewing devices are deferred and picked up automatically |
| 2026.1.9 | unpublished | Aqara FP1 presence-only mode fix ([#6](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/6)) |
| 2026.1.8 | unpublished | Robustness: safe handling of an unset white temperature in White Level commands |
| 2026.1.7 | unpublished | White temperature sent exactly as commanded; fixes Adaptive Lighting command loop ([#5](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/5)) |
| 2026.1.6 | unpublished | Internal consolidation of processor code (no behaviour change) |
| 2026.1.5 | unpublished | Humidity Sensor main-state fix; enables 3RSM0347Z soil sensor ([#4](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/4)) |
| 2026.1.4 | previously published (pre-release) | Null-payload crash/log-spam fix ([#3](https://github.com/autolog/Zigbee2mqtt_Bridge/issues/3)), paho-mqtt 2.1.0 and MQTT auto-reconnect |
