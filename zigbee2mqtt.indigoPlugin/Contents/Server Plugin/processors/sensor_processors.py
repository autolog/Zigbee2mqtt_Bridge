#! /usr/bin/env python
# -*- coding: utf-8 -*-
#
# Zigbee2mqtt - Plugin © Autolog 2023-2026
#
# Sensor processor methods extracted from zigbeeHandler.py

from __future__ import annotations

from typing import Any, Dict

try:
    # noinspection PyUnresolvedReferences
    import indigo
except ImportError:
    pass

from constants import *


class SensorProcessorMixin:
    """Mixin class containing sensor processing methods (battery, humidity, illuminance, pressure, soil moisture, temperature, voltage)."""

    def process_property_battery(self, zd_dev, json_payload):
        try:
            if not zd_dev.enabled:
                return
            if "battery" in json_payload:
                if zd_dev.pluginProps.get("SupportsBatteryLevel", False):
                    valid = False
                    try:
                        battery_level = int(json_payload["battery"])
                        valid = True
                    except TypeError:
                        pass
                    except ValueError:
                        try:
                            battery_level = int(float(json_payload["battery"]))
                            valid = True
                        except ValueError:
                            self.zigbeeLogger.warning(
                                f"received battery level event with an invalid payload of \"{json_payload['battery']}\" for device \"{zd_dev.name}\". Event discarded and ignored.")
                    if valid:
                        if zd_dev.states["batteryLevel"] != battery_level:  # noqa: reference before assignment
                            self.key_value_lists[zd_dev.id].append({'key': 'batteryLevel', 'value': battery_level})
                            self.zigbeeLogger.info(f"received \"{zd_dev.name}\" battery level {battery_level}%")
                        else:
                            if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev.name}\" unchanged battery level: {battery_level}%")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def process_property_humidity(self, zd_dev, json_payload):
        try:
            if not zd_dev.pluginProps.get("uspHumidity", False) or not "humidity" in json_payload:
                return

            uspHumidityIndigo = zd_dev.pluginProps.get("uspHumidityIndigo", INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE)
            zd_dev_to_process = zd_dev
            update_secondary_device = False
            state_to_update = "sensorValue"  # Primary device - Main UI State
            if uspHumidityIndigo == INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE:
                state_to_update = "humidity"  # Primary device - Additional State
            secondary_dev_id = zd_dev.pluginProps.get("secondaryDeviceHumiditySensor", 0)  # Returns int zero if no secondary humidity device
            if uspHumidityIndigo == INDIGO_SECONDARY_DEVICE and secondary_dev_id != 0:  # noqa: Duplicate code
                if secondary_dev_id in indigo.devices:
                    zd_dev_to_process = indigo.devices[secondary_dev_id]
                    update_secondary_device = True
                    state_to_update = "sensorValue"  # Secondary device

            if not zd_dev_to_process.enabled:
                return

            if uspHumidityIndigo == INDIGO_SECONDARY_DEVICE and not update_secondary_device:
                self.zigbeeLogger.warning(f"received humidity event with a raw payload of \"{json_payload['humidity']}\" for a missing secondary device associated with device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                return

            # At this point we have a primary device 'zd_dev' and a 'zd_dev_to_process' device which can either be the primary devoice or a secondary device.
            # The "humidityInput1" (primary) or "sensorValue" (secondary) state will be updated on the 'zd_dev_to_process' device if valid and has a changed value

            try:
                humidity = float(json_payload["humidity"])
                valid = True
            except (ValueError, TypeError):
                self.zigbeeLogger.warning(f"received humidity event with an invalid payload of \"{json_payload['humidity']}\" for device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                valid = False

            if valid:
                decimal_places = int(zd_dev.pluginProps.get("uspHumidityDecimalPlaces", 0))
                humidity_value, ui_humidity_value = self.processDecimalPlaces(humidity, decimal_places, "%", INDIGO_ONE_SPACE_BEFORE_UNITS)  # noqa: reference before assignment
                if state_to_update in zd_dev_to_process.states:
                    if zd_dev_to_process.states[state_to_update] != humidity_value:  # noqa: Reference before assignment
                        if state_to_update == "sensorValue":
                            zd_dev_to_process.updateStateImageOnServer(indigo.kStateImageSel.HumiditySensor)
                        self.key_value_lists[zd_dev_to_process.id].append({'key': state_to_update, 'value': humidity_value, 'uiValue': ui_humidity_value})
                        if not bool(zd_dev.pluginProps.get("hideHumidityBroadcast", False)):
                            self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" humidity level {ui_humidity_value}")
                    else:
                        if not bool(zd_dev.pluginProps.get("hideHumidityBroadcast", False)):
                            if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" unchanged humidity level {ui_humidity_value}")
                else:
                    self.zigbeeLogger.error(f"received \"{zd_dev_to_process.name}\" status update of \"{ui_humidity_value}\" for missing humidity state.")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def process_property_illuminance(self, zd_dev, json_payload):
        try:
            if not zd_dev.pluginProps.get("uspIlluminance", False):
                return

            if not "illuminance" in json_payload and not "illuminance_lux" in json_payload:
                return

            uspIlluminanceIndigo = zd_dev.pluginProps.get("uspIlluminanceIndigo", INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE)
            zd_dev_to_process = zd_dev
            update_secondary_device = False
            state_to_update = "illuminance"  # Primary device
            secondary_dev_id = zd_dev.pluginProps.get("secondaryDeviceIlluminanceSensor", 0)  # Returns int zero if no secondary illuminance device
            if uspIlluminanceIndigo == INDIGO_SECONDARY_DEVICE and secondary_dev_id != 0:  # noqa: Duplicate code
                if secondary_dev_id in indigo.devices:
                    zd_dev_to_process = indigo.devices[secondary_dev_id]
                    update_secondary_device = True
                    state_to_update = "sensorValue"  # Secondary device

            if not zd_dev_to_process.enabled:
                return

            if "illuminance_lux" in json_payload:
                illuminance = json_payload["illuminance_lux"]
            else:
                illuminance = json_payload["illuminance"]

            if uspIlluminanceIndigo == INDIGO_SECONDARY_DEVICE and not update_secondary_device:
                self.zigbeeLogger.warning(f"received illuminance event with a raw payload of \"{illuminance}\" for a missing secondary device associated with device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                return

            # At this point we have a primary device 'zd_dev' and a 'zd_dev_to_process' device which can either be the primary devoice or a secondary device.
            # The "illuminance" (primary) or "sensorValue" (secondary) state will be updated on the 'zd_dev_to_process' device if valid and has a changed value

            try:
                raw_value = json_payload.get("illuminance_lux", json_payload.get("illuminance"))
                if raw_value is None:
                    return
                illuminance = float(raw_value)
                valid = True
            except (ValueError, TypeError):
                self.zigbeeLogger.warning(f"received illuminance event with an invalid payload of \"{json_payload}\" for device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                valid = False

            if valid:
                decimal_places = int(zd_dev.pluginProps.get("uspIlluminanceDecimalPlaces", 0))
                illuminance_units_ui = zd_dev.pluginProps.get("uspIlluminanceUnits", "")
                illuminance_value, ui_illuminance_value = self.processDecimalPlaces(illuminance, decimal_places, illuminance_units_ui, INDIGO_ONE_SPACE_BEFORE_UNITS)  # noqa: reference before assignment
                if state_to_update in zd_dev_to_process.states:
                    if zd_dev_to_process.states[state_to_update] != illuminance:  # noqa: Reference bdeore assignment
                        if state_to_update == "sensorValue":
                            zd_dev_to_process.updateStateImageOnServer(indigo.kStateImageSel.LightSensor)
                        self.key_value_lists[zd_dev_to_process.id].append({'key': state_to_update, 'value': illuminance_value, 'uiValue': ui_illuminance_value})
                        if not bool(zd_dev.pluginProps.get("hideIlluminanceBroadcast", False)):
                            self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" illuminance {ui_illuminance_value}")
                    else:
                        if not bool(zd_dev.pluginProps.get("hideIlluminanceBroadcast", False)):
                            if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" unchanged illuminance {ui_illuminance_value}")
                else:
                    self.zigbeeLogger.error(f"received \"{zd_dev_to_process.name}\" status update of \"{ui_illuminance_value}\" for missing illuminance state.")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def process_property_light_level(self, zd_dev, json_payload):
        try:
            if not zd_dev.pluginProps.get("uspLightLevel", False) or not "light_level" in json_payload:
                return

            # Light level is a text value (e.g. "dark", "twilight", "bright") and is only ever an Additional State
            #   on the primary device - there is no secondary device handling.
            if not zd_dev.enabled:
                return

            light_level = json_payload["light_level"]
            if not isinstance(light_level, str) or light_level == "":  # Can be null on Zigbee2mqtt startup
                self.zigbeeLogger.warning(f"received light level event with an invalid payload of \"{light_level}\" for device \"{zd_dev.name}\". Event discarded and ignored.")
                return

            if "lightLevel" in zd_dev.states:
                if zd_dev.states["lightLevel"] != light_level:
                    self.key_value_lists[zd_dev.id].append({'key': 'lightLevel', 'value': light_level})
                    if not bool(zd_dev.pluginProps.get("hideLightLevelBroadcast", False)):
                        self.zigbeeLogger.info(f"received \"{zd_dev.name}\" light level '{light_level}'")
                else:
                    if not bool(zd_dev.pluginProps.get("hideLightLevelBroadcast", False)):
                        if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev.name}\" unchanged light level '{light_level}'")
            else:
                self.zigbeeLogger.error(f"received \"{zd_dev.name}\" status update of \"{light_level}\" for missing lightLevel state.")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def process_property_pressure(self, zd_dev, json_payload):
        try:
            if not zd_dev.pluginProps.get("uspPressure", False) or not "pressure" in json_payload:
                return

            uspPressureIndigo = zd_dev.pluginProps.get("uspPressureIndigo", INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE)
            zd_dev_to_process = zd_dev
            update_secondary_device = False
            state_to_update = "pressure"  # Primary device
            secondary_dev_id = zd_dev.pluginProps.get("secondaryDevicePressureSensor", 0)  # Returns int zero if no secondary pressure device
            if uspPressureIndigo == INDIGO_SECONDARY_DEVICE and secondary_dev_id != 0:  # noqa: Duplicate code
                if secondary_dev_id in indigo.devices:
                    zd_dev_to_process = indigo.devices[secondary_dev_id]
                    update_secondary_device = True
                    state_to_update = "sensorValue"  # Secondary device
            if not zd_dev_to_process.enabled:
                return
            if uspPressureIndigo == INDIGO_SECONDARY_DEVICE and not update_secondary_device:
                self.zigbeeLogger.warning(f"received pressure event with a raw payload of \"{json_payload['pressure']}\" for a missing secondary device associated with device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                return

            # At this point we have a primary device 'zd_dev' and a 'zd_dev_to_process' device which can either be the primary devoice or a secondary device.
            # The "pressure" (primary) or "sensorValue" (secondary) state will be updated on the 'zd_dev_to_process' device if valid and has a changed value

            try:
                pressure = float(json_payload["pressure"])
                valid = True
            except (ValueError, TypeError):
                self.zigbeeLogger.warning(f"received pressure event with an invalid payload of \"{json_payload['pressure']}\" for device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                valid = False

            if valid:
                decimal_places = int(zd_dev.pluginProps.get("uspPressureDecimalPlaces", 0))
                pressure_units_ui = zd_dev.pluginProps.get("uspPressureUnits", "")
                pressure_value, ui_pressure_value = self.processDecimalPlaces(pressure, decimal_places, pressure_units_ui, INDIGO_ONE_SPACE_BEFORE_UNITS)  # noqa: reference before assignment
                if state_to_update in zd_dev_to_process.states:
                    if zd_dev_to_process.states[state_to_update] != pressure_value:  # noqa: Reference before assignment
                        self.key_value_lists[zd_dev_to_process.id].append({'key': state_to_update, 'value': pressure_value, 'uiValue': ui_pressure_value})
                        if not bool(zd_dev.pluginProps.get("hidePressureBroadcast", False)):
                            self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" pressure level {ui_pressure_value}")
                    else:
                        if not bool(zd_dev.pluginProps.get("hidePressureBroadcast", False)):
                            if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" unchanged pressure level {ui_pressure_value}")
                else:
                    self.zigbeeLogger.error(f"received \"{zd_dev_to_process.name}\" status update of \"{ui_pressure_value}\" for missing pressure state.")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def process_property_soil_moisture(self, zd_dev, json_payload):
        try:
            if not zd_dev.pluginProps.get("uspSoilMoisture", False) or not "soil_moisture" in json_payload:
                return

            # Soil moisture is only ever the primary device's Main UI State or an Additional State -
            #   there is no soilSensorSecondary device type, so no secondary device handling is needed.
            uspSoilMoistureIndigo = zd_dev.pluginProps.get("uspSoilMoistureIndigo", INDIGO_PRIMARY_DEVICE_MAIN_UI_STATE)
            zd_dev_to_process = zd_dev
            state_to_update = "sensorValue"  # Primary device - Main UI State
            if uspSoilMoistureIndigo == INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE:
                state_to_update = "soilMoisture"  # Primary device - Additional State

            if not zd_dev_to_process.enabled:
                return

            try:
                soil_moisture = float(json_payload["soil_moisture"])
                valid = True
            except (ValueError, TypeError):
                self.zigbeeLogger.warning(f"received soil moisture event with an invalid payload of \"{json_payload['soil_moisture']}\" for device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                valid = False

            if valid:
                decimal_places = int(zd_dev.pluginProps.get("uspSoilMoistureDecimalPlaces", 0))
                soil_moisture_units_ui = zd_dev.pluginProps.get("uspSoilMoistureUnits", "%")
                soil_moisture_value, ui_soil_moisture_value = self.processDecimalPlaces(soil_moisture, decimal_places, soil_moisture_units_ui, INDIGO_ONE_SPACE_BEFORE_UNITS)
                if state_to_update in zd_dev_to_process.states:
                    if zd_dev_to_process.states[state_to_update] != soil_moisture_value:
                        if state_to_update == "sensorValue":
                            zd_dev_to_process.updateStateImageOnServer(indigo.kStateImageSel.HumiditySensor)
                        self.key_value_lists[zd_dev_to_process.id].append({'key': state_to_update, 'value': soil_moisture_value, 'uiValue': ui_soil_moisture_value})
                        if not bool(zd_dev.pluginProps.get("hideSoilMoistureBroadcast", False)):
                            self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" soil moisture {ui_soil_moisture_value}")
                    else:
                        if not bool(zd_dev.pluginProps.get("hideSoilMoistureBroadcast", False)):
                            if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" unchanged soil moisture {ui_soil_moisture_value}")
                else:
                    self.zigbeeLogger.error(f"received \"{zd_dev_to_process.name}\" status update of \"{ui_soil_moisture_value}\" for missing soilMoisture state.")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def process_property_temperature(self, zd_dev, json_payload):
        try:
            if not zd_dev.pluginProps.get("uspTemperature", False):
                return
            if not "temperature" in json_payload and not "device_temperature" in json_payload:
                return

            uspTemperatureIndigo = zd_dev.pluginProps.get("uspTemperatureIndigo", INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE)
            zd_dev_to_process = zd_dev
            update_secondary_device = False
            state_to_update = "sensorValue"  # Primary device - Main UI State
            if uspTemperatureIndigo == INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE:
                state_to_update = "temperature"  # Primary device - Additional State
            secondary_dev_id = zd_dev.pluginProps.get("secondaryDeviceTemperatureSensor", 0)  # Returns int zero if no secondary temperature device
            if uspTemperatureIndigo == INDIGO_SECONDARY_DEVICE and secondary_dev_id != 0:
                if secondary_dev_id in indigo.devices:
                    zd_dev_to_process = indigo.devices[secondary_dev_id]
                    update_secondary_device = True
                    state_to_update = "sensorValue"  # Primary device
            if not zd_dev_to_process.enabled:
                return
            if uspTemperatureIndigo == INDIGO_SECONDARY_DEVICE and not update_secondary_device:
                self.zigbeeLogger.warning(f"received temperature event with a raw payload of \"{json_payload['temperature']}\" for a missing secondary device associated with device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                return

            # At this point we have a primary device 'zd_dev' and a 'zd_dev_to_process' device which can either be the primary devoice or a secondary device.
            # The "temperature" (primary) or "sensorValue" (secondary) state will be updated on the 'zd_dev_to_process' device if valid and has a changed value

            try:
                temperatureUnitsConversion = zd_dev.pluginProps.get("uspTemperatureUnitsConversion", "C")
                if temperatureUnitsConversion in ["C", "F>C"]:  # noqa [Duplicated code fragment!]
                    temperature_unit_ui = "°C"
                else:
                    temperature_unit_ui = "°F"

                if "device_temperature" in json_payload:
                    temperature = float(json_payload["device_temperature"])
                else:
                    temperature = float(json_payload["temperature"])

                if temperatureUnitsConversion == "C>F":
                    temperature = float(((float(temperature) * 9) / 5) + 32.0)
                elif temperatureUnitsConversion == "F>C":
                    temperature = float(((float(temperature) - 32.0) * 5) / 9)
                valid = True
            except (ValueError, TypeError):
                valid = False

            if not valid:
                self.zigbeeLogger.warning(f"received temperature event with an invalid payload of \"{json_payload['temperature']}\" for device \"{zd_dev.name}\". Event discarded and ignored.")
                return

            if valid:
                decimal_places = int(zd_dev.pluginProps.get("uspTemperatureDecimalPlaces", 0))
                temperature_value, ui_temperature_value = self.processDecimalPlaces(temperature, decimal_places, temperature_unit_ui, INDIGO_ONE_SPACE_BEFORE_UNITS)  # noqa: reference before assignment
                if state_to_update in zd_dev_to_process.states:
                    if zd_dev_to_process.states[state_to_update] != temperature_value:
                        self.key_value_lists[zd_dev_to_process.id].append({'key': state_to_update, 'value': temperature_value, 'uiValue': ui_temperature_value})
                        if state_to_update == "sensorValue":
                            zd_dev_to_process.updateStateImageOnServer(indigo.kStateImageSel.TemperatureSensor)
                        if not bool(zd_dev.pluginProps.get("hideTemperatureBroadcast", False)):
                            self.zigbeeLogger.info(f"received \"{zd_dev.name}\" temperature {ui_temperature_value}")
                    else:
                        if not bool(zd_dev.pluginProps.get("hideTemperatureBroadcast", False)):
                            if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev.name}\" unchanged temperature {ui_temperature_value}")
                else:
                    self.zigbeeLogger.error(f"received \"{zd_dev_to_process.name}\" update of \"{ui_temperature_value}\" for missing temperature state.")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def process_property_voltage(self, zd_dev, json_payload):
        try:
            if not zd_dev.pluginProps.get("uspVoltage", False) or "voltage" not in json_payload:
                return

            uspVoltageIndigo = zd_dev.pluginProps.get("uspVoltageIndigo", INDIGO_PRIMARY_DEVICE_ADDITIONAL_STATE)
            zd_dev_to_process = zd_dev
            update_secondary_device = False
            state_to_update = "voltage"  # Primary device
            secondary_dev_id = zd_dev.pluginProps.get("secondaryDeviceVoltageSensor", 0)  # Returns int zero if no secondary voltage device
            if uspVoltageIndigo == INDIGO_SECONDARY_DEVICE and secondary_dev_id != 0:
                if secondary_dev_id in indigo.devices:
                    zd_dev_to_process = indigo.devices[secondary_dev_id]
                    update_secondary_device = True
                    state_to_update = "sensorValue"  # Primary device
            if not zd_dev_to_process.enabled:
                return
            if uspVoltageIndigo == INDIGO_SECONDARY_DEVICE and not update_secondary_device:
                self.zigbeeLogger.warning(f"received voltage event with a raw payload of \"{json_payload['voltage']}\" for a missing secondary device associated with device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                return

            # At this point we have a primary device 'zd_dev' and a 'zd_dev_to_process' device which can either be the primary devoice or a secondary device.
            # The "voltage" (primary) or "sensorValue" (secondary) state will be updated on the 'zd_dev_to_process' device if valid and has a changed value

            try:
                if json_payload["voltage"] is None:
                    # self.zigbeeLogger.warning(f"received voltage event with an invalid payload of \"None\" for device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                    valid = False
                else:
                    voltage = int(json_payload["voltage"])
                    valid = True
            except ValueError:
                self.zigbeeLogger.warning(f"received voltage event with an invalid payload of \"{json_payload['voltage']}\" for device \"{zd_dev_to_process.name}\". Event discarded and ignored.")
                valid = False

            if valid:
                decimal_places = int(zd_dev.pluginProps.get("uspVoltageDecimalPlaces", 0))
                voltage_value, ui_voltage_value = self.processDecimalPlaces(voltage, decimal_places, "Volts", INDIGO_ONE_SPACE_BEFORE_UNITS)  # noqa: reference before assignment
                if state_to_update in zd_dev_to_process.states:
                    if zd_dev_to_process.states[state_to_update] != voltage_value:
                        self.key_value_lists[zd_dev_to_process.id].append({'key': state_to_update, 'value': voltage_value, 'uiValue': ui_voltage_value})
                        if not bool(zd_dev.pluginProps.get("hideVoltageBroadcast", False)):
                            self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" voltage {ui_voltage_value}")
                    else:
                        if not bool(zd_dev.pluginProps.get("hideVoltageBroadcast", False)):
                            if self.globals[DEBUG]: self.zigbeeLogger.info(f"received \"{zd_dev_to_process.name}\" unchanged voltage {ui_voltage_value}")
                else:
                    self.zigbeeLogger.error(f"received \"{zd_dev_to_process.name}\" update of \"{ui_voltage_value}\" for missing voltage state.")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement
