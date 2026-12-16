#! /usr/bin/env python
# -*- coding: utf-8 -*-
#
# Zigbee2mqtt - Plugin © Autolog 2023 - 2026
#

try:
    from colormath.color_objects import XYZColor, sRGBColor, xyYColor
    from colormath.color_conversions import convert_color
except ImportError:
    pass

import colorsys
import datetime
try:
    # noinspection PyUnresolvedReferences
    import indigo
except ImportError:
    pass
import json
import queue
import sys
import threading
import traceback

from config_validation import ConfigValidationMixin
from constants import *
from processor_helpers import ProcessorHelpersMixin
from processors import (
    SensorProcessorMixin,
    StateProcessorMixin,
    DimmerProcessorMixin,
    ActionProcessorMixin,
    SpecializedProcessorMixin,
)


def _no_image():
    try:
        return getattr(indigo.kStateImageSel, "NoImage")  # Python 3
    except AttributeError:
        return getattr(indigo.kStateImageSel, "None")  # Python 2


# noinspection PyPep8Naming
class ThreadZigbeeHandler(threading.Thread,
                          ConfigValidationMixin,
                          ProcessorHelpersMixin,
                          SensorProcessorMixin,
                          StateProcessorMixin,
                          DimmerProcessorMixin,
                          ActionProcessorMixin,
                          SpecializedProcessorMixin):

    # This class handles Zigbee Coordinator processing

    def __init__(self, pluginGlobals, event, zc_dev_id):
        try:
            threading.Thread.__init__(self)

            self.globals = pluginGlobals
            self.zc_dev_id = zc_dev_id
            self.zc_address = indigo.devices[self.zc_dev_id].address

            self.key_value_lists = dict()

            self.timers = dict()

            self.zigbee_devices_offline = dict()

            self.zigbee_devices_awaiting_definition = set()  # IEEE addresses of devices Zigbee2mqtt has not yet identified

            self.zigbeeLogger = logging.getLogger("Plugin.Zigbee2mqtt.Zigbee")

            self.properties_set = {"battery", "linkquality"}  # Starter for 10 for compiling a list of properties for documenting all discovered properties

            self.threadStop = event

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def exception_handler(self, exception_error_message, log_failing_statement):
        filename, line_number, method, statement = traceback.extract_tb(sys.exc_info()[2])[-1]  # noqa [Ignore duplicate code warning]
        module = filename.split('/')
        log_message = f"'{exception_error_message}' in module '{module[-1]}', method '{method} [{self.globals[PLUGIN_INFO][PLUGIN_VERSION]}]'"
        if log_failing_statement:
            log_message = log_message + f"\n   Failing statement [line {line_number}]: '{statement}'"
        else:
            log_message = log_message + f" at line {line_number}"
        self.zigbeeLogger.error(log_message)

    def run(self):
        try:
            while not self.threadStop.is_set():
                try:
                    mqtt_message_sequence, zigbee_process_command, zc_dev_id, mqtt_topics, mqtt_topics_list, mqtt_payload = self.globals[QUEUES][MQTT_ZIGBEE2MQTT_QUEUE][self.zc_dev_id].get(True, 5)

                    if zigbee_process_command == HANDLE_ZIGBEE_DEVICE_MQTT_TOPIC:
                        self.handle_zigbee_device_topics(zc_dev_id, mqtt_topics, mqtt_topics_list, mqtt_payload)
                    elif zigbee_process_command == HANDLE_ZIGBEE_COORDINATOR_MQTT_TOPIC:
                        # if self.globals[DEBUG]: self.zigbeeLogger.error(f"=========== > ZIGBEE COORDINATOR TOPIC: {mqtt_topics}")
                        self.handle_zigbee_coordinator_topics(zc_dev_id, mqtt_topics, mqtt_topics_list, mqtt_payload)
                    elif zigbee_process_command == HANDLE_ZIGBEE_GROUP_MQTT_TOPIC:
                        self.handle_zigbee_group_topics(zc_dev_id, mqtt_topics, mqtt_topics_list, mqtt_payload)
                except queue.Empty:
                    pass
                except Exception as exception_error:
                    self.exception_handler(exception_error, True)  # Log error and display failing statement
            else:
                pass
                # TODO: At this point, queue a recovery for n seconds time
                # TODO: In the meanwhile, just disable and then enable the Indigo Zigbee Coordinator device

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def handle_zigbee_coordinator_topics(self, zc_dev_id, topics, topics_list, payload):
        # print(f"Payload Type: {type(payload)}")
        try:
            # self.zigbeeLogger.error(f"Zigbee Coordinator: Topic={topics}")

            coordinator_topic = topics_list[2]
            # self.zigbeeLogger.error(f"Zigbee Coordinator: Coordinator Topic={coordinator_topic}")
            if coordinator_topic == "config":
                self.handle_zigbee_coordinator_topic_config(zc_dev_id, topics, topics_list, payload)
            elif coordinator_topic == "devices":
                self.handle_zigbee_coordinator_topic_devices(zc_dev_id, topics, topics_list, payload)
            elif coordinator_topic == "extensions":
                pass
            elif coordinator_topic == "groups":
                self.handle_zigbee_coordinator_topic_groups(zc_dev_id, topics, topics_list, payload)
            elif coordinator_topic == "info":
                pass
            elif coordinator_topic == "logging":
                pass
            elif coordinator_topic == "state":
                pass

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def handle_zigbee_coordinator_topic_config(self, zc_dev_id, topics, topics_list, payload):
        try:
            # json_payload = json.loads(payload)
            pass
        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def handle_zigbee_coordinator_topic_devices(self, zc_dev_id, topics, topics_list, payload):
        try:
            zc_dev = indigo.devices[zc_dev_id]
            if not zc_dev.enabled:
                return

            json_payload = json.loads(payload)

            zigbee_coordinator_ieee = ""
            for zigbee_device in json_payload:
                if zigbee_device['type'] == "Coordinator":
                    zigbee_coordinator_ieee = zigbee_device['ieee_address']
                    if zigbee_coordinator_ieee not in self.globals[ZD]:
                        self.globals[ZD][zigbee_coordinator_ieee] = dict()
                    coordinator_dev = indigo.devices[zc_dev_id]
                    coordinator_dev_props = coordinator_dev.pluginProps
                    if coordinator_dev.address != zigbee_coordinator_ieee:
                        self.zigbeeLogger.warning(f"Indigo Zigbee Coordinator Device {coordinator_dev.name} address updated from '{coordinator_dev.address} to '{zigbee_coordinator_ieee}")
                        coordinator_dev_props["address"] = zigbee_coordinator_ieee
                        coordinator_dev.replacePluginPropsOnServer(coordinator_dev_props)

                        for zc_ieee, indigo_id in self.globals[ZC_TO_INDIGO_ID].items():
                            if indigo_id == coordinator_dev.id:
                                del self.globals[ZC_TO_INDIGO_ID][zc_ieee]
                                break
                        if zigbee_coordinator_ieee != "":
                            self.globals[ZC][coordinator_dev.id][ZC_IEEE] = zigbee_coordinator_ieee
                            self.globals[ZC_TO_INDIGO_ID][zigbee_coordinator_ieee] = coordinator_dev.id

                        if self.globals[DEBUG]: self.zigbeeLogger.error(f"ZIGBEE COORDINATORS: {self.globals[ZC_TO_INDIGO_ID]}")
                    coordinator_dev.updateStateOnServer("topicFriendlyName", "bridge")

            for zigbee_device in json_payload:
                if (zigbee_device['type'] == "EndDevice" or zigbee_device['type'] == "Router") and zigbee_coordinator_ieee != "":

                    zigbee_device_ieee = zigbee_device['ieee_address']

                    # The definition is null or missing while Zigbee2mqtt is still interviewing a newly paired device (and stays so
                    # if Zigbee2mqtt cannot identify it). Defer the device until a bridge/devices message arrives with its definition.
                    zigbee_device_definition = zigbee_device.get('definition')
                    if not zigbee_device_definition:
                        if zigbee_device_ieee not in self.zigbee_devices_awaiting_definition:
                            self.zigbee_devices_awaiting_definition.add(zigbee_device_ieee)
                            self.zigbeeLogger.info(f"Zigbee device '{zigbee_device.get('friendly_name', zigbee_device_ieee)}' [{zigbee_device_ieee}] is not yet identified by Zigbee2mqtt (interview in progress or device unsupported). It will be made available once Zigbee2mqtt reports its definition.")
                        continue
                    if zigbee_device_ieee in self.zigbee_devices_awaiting_definition:
                        self.zigbee_devices_awaiting_definition.discard(zigbee_device_ieee)
                        self.zigbeeLogger.info(f"Zigbee device '{zigbee_device.get('friendly_name', zigbee_device_ieee)}' [{zigbee_device_ieee}] has now been identified by Zigbee2mqtt and is available.")

                    if zigbee_device_ieee not in self.globals[ZD][zigbee_coordinator_ieee]:
                        self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee] = dict()

                    # Default to the Indigo Device Id associated with this Zigbee device to zero if not setup
                    if ZD_INDIGO_DEVICE_ID not in self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee]:
                        self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] = 0

                    # Now store rest of the device details from the coordinator Bridge mqtt message in the global store
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] = zigbee_device['friendly_name']

                    # self.zigbeeLogger.warning(f"Zigbee Device: IEEE Address={zigbee_device['ieee_address']}, FriendlyName={zigbee_device['friendly_name']}")
                    # Debug code above

                    if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] != 0:
                        zd_dev_id = self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID]
                        if zd_dev_id in indigo.devices:
                            zd_dev = indigo.devices[zd_dev_id]
                            if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] != zd_dev.states["topicFriendlyName"]:
                                zd_dev.updateStateOnServer("topicFriendlyName", self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME])

                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MANUFACTURER] = zigbee_device.get('manufacturer', "")
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MODEL_ID] = zigbee_device.get("model_id", "")
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_POWER_SOURCE] = zigbee_device.get("power_source", "")
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DESCRIPTION_USER] = zigbee_device.get("description", "")
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DISABLED] = zigbee_device.get("disabled", "")
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_SOFTWARE_BUILD_ID] = zigbee_device.get("software_build_id", "")

                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION] = dict()
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_DESCRIPTION_HW] = zigbee_device_definition.get("description", "")
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_VENDOR] = zigbee_device_definition.get("vendor", "")
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_MODEL] = zigbee_device_definition.get("model", "")

                    # self.zigbeeLogger.warning(f"ZD_DEFINITION: Description='{zigbee_device_definition['description']}', Vendor='{zigbee_device_definition['vendor']}', Model='{zigbee_device_definition['model']}'")

                    # Store the exposes array of properties from the coordinator Bridge mqtt message in the global store
                    # So there is a full record of the individual properties capabilities. TODO: Reserved for future use
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_EXPOSES] = zigbee_device_definition.get("exposes") or []  # List of dicts

                    properties = list()
                    properties_message = ""  # To log to the Indigo Event Log (during testing)
                    for zigbee_device_property_dict in self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_EXPOSES]:
                        if "features" in zigbee_device_property_dict:
                            # endpoint = zigbee_device_property_dict.get("endpoint", "")
                            # endpoint = f" [{endpoint}]" if endpoint != "" else "xyz"
                            for zigbee_device_features_property_dict in zigbee_device_property_dict["features"]:
                                if "property" in zigbee_device_features_property_dict:
                                    # property_endpoint = f"{zigbee_device_features_property_dict['property']}{endpoint}"
                                    property_endpoint = f"{zigbee_device_features_property_dict['property']}"
                                    properties.append(property_endpoint)
                                    self.properties_set.add(zigbee_device_features_property_dict['property'])  # This Python set is used to record all properties
                                    properties_message += f", {zigbee_device_features_property_dict['property']}"
                                    if zigbee_device_features_property_dict['property'] == "state":
                                        additional_property = "onoff"
                                        properties.append(additional_property)
                                        self.properties_set.add(additional_property)  # This Python set is used to record all properties
                                        properties_message += f", {additional_property}"

                        elif "property" in zigbee_device_property_dict:
                            properties.append(zigbee_device_property_dict['property'])
                            self.properties_set.add(zigbee_device_property_dict['property'])  # This Python set is used to record all properties
                            properties_message += f", {zigbee_device_property_dict['property']}"
                            if zigbee_device_property_dict['property'] == "state":
                                additional_property = "onoff"
                                properties.append(additional_property)
                                self.properties_set.add(additional_property)  # This Python set is used to record all properties
                                properties_message += f", {additional_property}"
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_PROPERTIES] = properties  # Store properties list in Globals for this zigbee device
                    properties_message = properties_message[2:]  # Removes ", " at start (if present)
                    if self.globals[DEBUG]:
                        self.zigbeeLogger.info(
                        f"Zigbee Device [{zigbee_device['ieee_address']} | {zigbee_device_definition.get('description', '')}]: {zigbee_device['friendly_name']} [{zigbee_device_definition.get('vendor', '')} - {zigbee_device_definition.get('model', '')}]\nProperties: {properties_message}")

                    # if zigbee_device_ieee not in indigo.devices:
                    #     self.globals[ZC][AVAILABLE][zigbee_device_ieee] = True
                    #     continue

                    # At this point there is a an Indigo device for the zigbee device, so update its details
                    # TODO: update device states and props
                else:
                    if self.globals[DEBUG]: self.zigbeeLogger.error(f"UNKNOWN DEVICE TYPE: {zigbee_device['type']}, Details ...\n{payload}")

            # # TESTING Aqara E1 2 gang switch (with neutral) - START ...
            # test_aqara_e1 = False
            # if test_aqara_e1:
            #     aqara_e1_ieee = "0x54ef4410006804af"
            #     zigbee_device_ieee = aqara_e1_ieee
            #     if zigbee_device_ieee not in self.globals[ZD][zigbee_coordinator_ieee]:
            #         self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee] = dict()
            #
            #     # Default to the Indigo Device Id associated with this Zigbee device to zero if not setup
            #     if ZD_INDIGO_DEVICE_ID not in self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee]:
            #         self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] = 0
            #
            #     # Now store rest of the device details from the coordinator Bridge mqtt message in the global store
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] = "Study/Aqara E1 Switch"
            #
            #     if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] != 0:
            #         zd_dev_id = self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID]
            #         if zd_dev_id in indigo.devices:
            #             zd_dev = indigo.devices[zd_dev_id]
            #             if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] != zd_dev.states["topicFriendlyName"]:
            #                 zd_dev.updateStateOnServer("topicFriendlyName", self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME])
            #
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MANUFACTURER] = "LUMI"  # zigbee_device.get('manufacturer', "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MODEL_ID] = ""  # zigbee_device.get("model_id", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_POWER_SOURCE] = "Mains (single phase)"  # zigbee_device.get("power_source", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DESCRIPTION_USER] = ""  # zigbee_device.get("description", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DISABLED] = ""  # zigbee_device.get("disabled", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_SOFTWARE_BUILD_ID] = ""  # zigbee_device.get("software_build_id", "")
            #
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION] = dict()
            #     # zigbee_device_definition = zigbee_device['definition']
            #
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_DESCRIPTION_HW] = "Aqara E1 2 gang switch (with neutral)"  # zigbee_device_definition["description"]
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_VENDOR] = "Lumi"  # zigbee_device_definition["vendor"]
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_MODEL] = "QBKG41LM"  # zigbee_device_definition["model"]
            #
            #     aqara_e1_properties = ["linkquality",
            #                            "action", "device_temperature",
            #                            "state_left", "state_right"]
            #     self.globals[ZD][zigbee_coordinator_ieee][aqara_e1_ieee][ZD_PROPERTIES] = aqara_e1_properties  # Store properties list in Globals for this zigbee device
            #     self.properties_set.add("linkquality")
            #     self.properties_set.add("action")
            #     self.properties_set.add("device_temperature")
            #     self.properties_set.add("state_left")
            #     self.properties_set.add("state_right")
            # # TESTING Aqara E1 2 gang switch (with neutral) - ... END

            # # TESTING Aqara E1 single gang switch (with neutral) - START ...
            # test_aqara_e1_single = False
            # if test_aqara_e1_single:
            #     aqara_e1_ieee = "0x54ef44100065b6ef"
            #     zigbee_device_ieee = aqara_e1_ieee
            #     if zigbee_device_ieee not in self.globals[ZD][zigbee_coordinator_ieee]:
            #         self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee] = dict()
            #
            #     # Default to the Indigo Device Id associated with this Zigbee device to zero if not setup
            #     if ZD_INDIGO_DEVICE_ID not in self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee]:
            #         self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] = 0
            #
            #     # Now store rest of the device details from the coordinator Bridge mqtt message in the global store
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] = "Study/Aqara E1 Single Switch"
            #
            #     if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] != 0:
            #         zd_dev_id = self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID]
            #         if zd_dev_id in indigo.devices:
            #             zd_dev = indigo.devices[zd_dev_id]
            #             if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] != zd_dev.states["topicFriendlyName"]:
            #                 zd_dev.updateStateOnServer("topicFriendlyName", self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME])
            #
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MANUFACTURER] = "LUMI"  # zigbee_device.get('manufacturer', "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MODEL_ID] = ""  # zigbee_device.get("model_id", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_POWER_SOURCE] = "Mains (single phase)"  # zigbee_device.get("power_source", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DESCRIPTION_USER] = ""  # zigbee_device.get("description", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DISABLED] = ""  # zigbee_device.get("disabled", "")
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_SOFTWARE_BUILD_ID] = ""  # zigbee_device.get("software_build_id", "")
            #
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION] = dict()
            #     # zigbee_device_definition = zigbee_device['definition']
            #
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_DESCRIPTION_HW] = "Aqara E1 single gang switch (with neutral)"  # zigbee_device_definition["description"]
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_VENDOR] = "Lumi"  # zigbee_device_definition["vendor"]
            #     self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_MODEL] = "QBKG40LM"  # zigbee_device_definition["model"]
            #
            #     aqara_e1_properties = ["linkquality",
            #                            "action", "device_temperature",
            #                            "state"]
            #     self.globals[ZD][zigbee_coordinator_ieee][aqara_e1_ieee][ZD_PROPERTIES] = aqara_e1_properties  # Store properties list in Globals for this zigbee device
            #     self.properties_set.add("linkquality")
            #     self.properties_set.add("action")
            #     self.properties_set.add("device_temperature")
            #     self.properties_set.add("state")
            #
            # # TESTING Aqara E1 single gang switch (with neutral) - ... END

            # TESTING Tuya Dimmer Module - START ...
            test_tuya_dimmer_module = False
            if test_tuya_dimmer_module:
                tuya_dimmer_module_ieee = "0x123456789"
                zigbee_device_ieee = tuya_dimmer_module_ieee
                if zigbee_device_ieee not in self.globals[ZD][zigbee_coordinator_ieee]:
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee] = dict()

                # Default to the Indigo Device Id associated with this Zigbee device to zero if not setup
                if ZD_INDIGO_DEVICE_ID not in self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee]:
                    self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] = 0

                # Now store rest of the device details from the coordinator Bridge mqtt message in the global store
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] = "Study/Tuya Dimmer Module"

                if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID] != 0:
                    zd_dev_id = self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID]
                    if zd_dev_id in indigo.devices:
                        zd_dev = indigo.devices[zd_dev_id]
                        if "topicFriendlyName" not in zd_dev.states or self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME] != zd_dev.states["topicFriendlyName"]:
                            zd_dev.updateStateOnServer("topicFriendlyName", self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME])

                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MANUFACTURER] = "Tuya"  # zigbee_device.get('manufacturer', "")
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MODEL_ID] = ""  # zigbee_device.get("model_id", "")
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_POWER_SOURCE] = "Mains (single phase)"  # zigbee_device.get("power_source", "")
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DESCRIPTION_USER] = ""  # zigbee_device.get("description", "")
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DISABLED] = ""  # zigbee_device.get("disabled", "")
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_SOFTWARE_BUILD_ID] = ""  # zigbee_device.get("software_build_id", "")

                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION] = dict()
                # zigbee_device_definition = zigbee_device['definition']

                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_DESCRIPTION_HW] = "Tuya Dimmer Module"  # zigbee_device_definition["description"]
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_VENDOR] = "Tuya"  # zigbee_device_definition["vendor"]
                self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_DEFINITION][ZD_MODEL] = "TS0601_dimmer_3"  # zigbee_device_definition["model"]

                tuya_dimmer_properties = ["linkquality",
                                          "brightness_l1", "brightness_l2", "brightness_l3",
                                          "state_l1", "state_l2", "state_l3"]
                self.globals[ZD][zigbee_coordinator_ieee][tuya_dimmer_module_ieee][ZD_PROPERTIES] = tuya_dimmer_properties  # Store properties list in Globals for this zigbee device
                self.properties_set.add("linkquality")
                self.properties_set.add("brightness_l1")
                self.properties_set.add("brightness_l2")
                self.properties_set.add("brightness_l3")
                self.properties_set.add("state_l1")
                self.properties_set.add("state_l2")
                self.properties_set.add("state_l3")

            # TESTING Tuya Dimmer Module - ... END

            if self.globals[DEBUG]: self.zigbeeLogger.warning(f"All Properties: {sorted(self.properties_set)}")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def handle_zigbee_coordinator_topic_groups(self, zc_dev_id, topics, topics_list, payload):
        try:
            zc_dev = indigo.devices[zc_dev_id]
            if not zc_dev.enabled:
                return

            json_payload = json.loads(payload)

            zigbee_coordinator_ieee = zc_dev.address
            if zigbee_coordinator_ieee not in self.globals[ZG]:
                if zigbee_coordinator_ieee[0:2] == "0x":
                    self.globals[ZG][zigbee_coordinator_ieee] = dict()
                else:
                    self.zigbeeLogger.warning(f"Groups has missing | invalid ieee recorded as '{zc_dev.name}' address: '{zigbee_coordinator_ieee}'")
                    return

            for zigbee_group in json_payload:

                if "friendly_name" in zigbee_group:
                    zigbee_friendly_name = zigbee_group["friendly_name"]
                    if zigbee_friendly_name not in self.globals[ZG][zigbee_coordinator_ieee]:
                        self.globals[ZG][zigbee_coordinator_ieee][zigbee_friendly_name] = dict()
                    self.globals[ZG][zigbee_coordinator_ieee][zigbee_friendly_name][ZG_ID] = zigbee_group["id"]
                    self.globals[ZG][zigbee_coordinator_ieee][zigbee_friendly_name][ZG_MEMBERS] = zigbee_group["members"]
                else:
                    continue

                if self.globals[DEBUG]: self.zigbeeLogger.warning(f"{topics} - GROUP: {zigbee_friendly_name}, ID: {self.globals[ZG][zigbee_coordinator_ieee][zigbee_friendly_name][ZG_ID]}")
                for zigbee_member in self.globals[ZG][zigbee_coordinator_ieee][zigbee_friendly_name][ZG_MEMBERS]:
                    #self.zigbeeLogger.warning(f"  ZIGBEE_MEMBER: {zigbee_member} [{type(zigbee_member)}]")
                    # for zigbee_member_detail in zigbee_members:
                    zigbee_endpoint = zigbee_member["endpoint"]
                    ieee_address = zigbee_member["ieee_address"]
                    if self.globals[DEBUG]: self.zigbeeLogger.warning(f"  ZIGBEE_MEMBER - ENDPOINT: {zigbee_endpoint}, IEEE_ADDRESS: {ieee_address}")
                    # self.zigbeeLogger.warning(f"  MEMBERS: {zigbee_member_detail} [{type(zigbee_member_detail)}]")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def handle_zigbee_group_topics(self, zc_dev_id, topics, topics_list, payload):
        try:
            group_friendly_name = topics_list[1]
            zc_dev = indigo.devices[zc_dev_id]
            zigbee_coordinator_ieee = zc_dev.address

            number_of_topics = len(topics_list)
            last_topic_index = number_of_topics - 1
            if topics_list[last_topic_index] in ("set", "get", "availability"):
                return

            if self.globals[DEBUG]: self.zigbeeLogger.warning(f"=========== > HANDLE ZIGBEE GROUP - TOPIC: {topics}, PAYLOAD: {payload}")

            zg_dev_id = self.globals[ZG][zigbee_coordinator_ieee][group_friendly_name].get(ZG_INDIGO_DEVICE_ID, 0)

            if zg_dev_id == 0 or zg_dev_id not in indigo.devices:
                return

            zg_dev = indigo.devices[zg_dev_id]

            if not zg_dev.enabled:
                return

            try:
                json_payload = json.loads(payload)
            except (ValueError, json.JSONDecodeError):
                self.zigbeeLogger.error(f"handle_zigbee_group_topics. Invalid JSON: Topic: {topics}, payload: {payload}")
                return

            self.key_value_lists = dict()
            self.key_value_lists[zg_dev_id] = list()

            if zg_dev.deviceTypeId == "zigbeeGroupRelay":
                self.process_property_state(zg_dev, json_payload)
            elif zg_dev.deviceTypeId == "zigbeeGroupDimmer":
                self.process_property_brightness(zg_dev, json_payload)
                self.process_property_color_mode(zg_dev, json_payload)
                self.process_property_color(zg_dev, json_payload)
                self.process_property_color_temp(zg_dev, json_payload)
                self.process_property_state(zg_dev, json_payload)

            # Now update the Indigo Zigbee device states for all devices in the device group
            for dev_id, key_value_list in self.key_value_lists.items():
                indigo.devices[dev_id].updateStatesOnServer(key_value_list)

            # if "state" in json_payload:
            #     on_off = True if json_payload["state"] == "ON" else False
            #     on_off_ui = json_payload["state"].lower()
            #     zg_dev_id = self.globals[ZG][zigbee_coordinator_ieee][group_friendly_name].get(ZG_INDIGO_DEVICE_ID, 0)
            #     # zg_dev_id = 32563519  # TOD: TEMP DEBUG TEST
            #     if  zg_dev_id != 0:
            #         zg_dev = indigo.devices[zg_dev_id]
            #         zg_dev.updateStateOnServer(key='onOffState', value=on_off, uiValue=on_off_ui)

            # json_payload["device"] = dict()
            # for zigbee_group_member in self.globals[ZG][zigbee_coordinator_ieee][group_friendly_name][ZG_MEMBERS]:
            #     zigbee_device_ieee = zigbee_group_member["ieee_address"]
            #     zigbee_device_friendly_name = self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_FRIENDLY_NAME]
            #
            #     topic_out = f"{self.globals[ZC][zc_dev_id][MQTT_ROOT_TOPIC]}/{zigbee_device_friendly_name}"
            #
            #     json_payload["device"]["ieeeAddr"] = zigbee_device_ieee
            #     json_payload["device"]["friendlyName"] = zigbee_device_friendly_name
            #
            #     payload_out = json.dumps(json_payload)
            #     self.globals[ZC][zc_dev_id][MQTT_CLIENT].publish(topic_out, payload_out)
            #     self.zigbeeLogger.warning(f"                 ZIGBEE DEVICE - TOPIC: {topic_out}, PAYLOAD: {payload_out}")

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def handle_zigbee_device_topics(self, zc_dev_id, topics, topics_list, payload):
        try:
            zc_dev = indigo.devices[zc_dev_id]
            zigbee_coordinator_ieee = zc_dev.address

            # Following statement derives topic friendly name e.g. "Contact Sensor 1" or "study/contact sensor 1" etc
            topic_friendly_name = topics.replace(f"{self.globals[ZC][zc_dev_id][MQTT_ROOT_TOPIC]}/", "").replace("/set", "").replace("/get", "").replace("/availability", "")

            # if self.globals[DEBUG]: self.zigbeeLogger.warning(f"ZIGBEE_TOPIC_FRIENDLY_NAME: {topic_friendly_name}, ")
            if self.globals[DEBUG]: self.zigbeeLogger.warning(f"RECEIVED TOPIC: {topics}, PAYLOAD: {payload}")

            self.mqtt_filter_log_processing(zigbee_coordinator_ieee, topic_friendly_name, topics, payload)

            number_of_topics = len(topics_list)
            last_topic_index = number_of_topics - 1

            if topics_list[last_topic_index] == "availability":
                if payload == "offline":
                    # zc_dev.setErrorStateOnServer("offline")

                    # TODO: Update an internal state of Zigbee devices that are offline

                    self.zigbee_devices_offline[topic_friendly_name] = True

                    self.zigbeeLogger.warning(f"Availability for '{topic_friendly_name}' offline")
                else:
                    self.zigbee_devices_offline[topic_friendly_name] = False
                    zc_dev.setErrorStateOnServer(None)
                return
            elif topics_list[last_topic_index] in ["set", "get", "action"]:  # removes any topics ending in '/set' or '/get' or '/action'. Note: '/action' is added if Home Assistant Integration is enabled in Zigbee2mqtt settings
                return
            elif topics_list[last_topic_index] in ["report_mode", "reporting_interval", "reporting_threshold", "sampling", "sampling_period"]:  # removes any topics ending in '/set' or '/get' or '/action'. Note: '/action' is added if Home Assistant Integration is enabled in Zigbee2mqtt settings
                # Fix for Aqara FP300-1 which has extra topics that we want to ignore
                return

            # Zigbee2mqtt also publishes the 'light_level' property of the Shelly BLU H&T Display ZB as '<friendly name>/level' with
            #   a payload of {"light": "..."}. The property is already in the main device message, so that extra message is ignored below.
            #   It is recognised by having no 'device' key, so a real device whose friendly name ends in '/level' is still processed.
            is_level_topic = topics_list[last_topic_index] == "level"

            try:
                json_payload = json.loads(payload)
            except (ValueError, json.JSONDecodeError):
                if is_level_topic:
                    return
                if payload == "":
                    self.zigbeeLogger.error(f"handle_zigbee_device_topics. Invalid JSON: Topic: {topics}, payload is missing")
                else:
                    self.zigbeeLogger.error(f"handle_zigbee_device_topics. Invalid JSON: Topic: {topics}, payload: {payload}")
                return

            if is_level_topic and (not isinstance(json_payload, dict) or "device" not in json_payload):
                return  # The extra '<friendly name>/level' message - see above

            if "device" not in json_payload or "ieeeAddr" not in json_payload["device"]:
                if len(payload) > 0:
                    if not self.globals[MQTT_SUPPRESS_IEEE_MISSING]:
                        self.zigbeeLogger.error(f"MQTT topic '{topics}' is missing 'device' and|or 'ieeAddr' keys in JSON payload:\n")
                        self.zigbeeLogger.warning(f"    {payload}\n")
                        self.zigbeeLogger.error(f"    See Wiki Installation documentation at: https://github.com/autolog/Zigbee2mqtt_Bridge/wiki/Installation\n")
                else:
                    self.zigbeeLogger.error(f"MQTT topic '{topics}' is missing JSON payload. Payload is empty.")
                return
            zigbee_device_ieee = json_payload["device"]["ieeeAddr"]
            if zigbee_device_ieee not in self.globals[ZD][zigbee_coordinator_ieee]:
                if zigbee_device_ieee != zigbee_coordinator_ieee:
                    if self.globals[DEBUG]: self.zigbeeLogger.error(f"Zigbee Device with ieee '{zigbee_device_ieee}' is not joined to zigbee network - mqtt message ignored. Payload:\n{payload}")
                return

            zigbee_friendly_name = json_payload["device"]["friendlyName"]
            if topic_friendly_name != zigbee_friendly_name:
                self.zigbeeLogger.error(f"Zigbee Device Friendly Name '{zigbee_friendly_name}' differs from topic '{topic_friendly_name}'")
                self.zigbeeLogger.error(f"Zigbee JSON: Topic: {topics}, payload: {payload}")
                return

            # Check if linked to an Indigo device
            zd_dev_id = self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_INDIGO_DEVICE_ID]

            if zd_dev_id == 0:  # Not linked to an Indigo device
                if self.globals[DEBUG]: self.zigbeeLogger.warning(f"Processing unlinked Zigbee device '{zigbee_friendly_name}' [{zigbee_device_ieee}]")
                return

            zd_dev = indigo.devices[zd_dev_id]

            offline = self.zigbee_devices_offline.get(topic_friendly_name, False)
            if offline:
                zd_dev.setErrorStateOnServer("offline")
                return

            if self.globals[DEBUG]: self.zigbeeLogger.error(f"Processing Zigbee device '{zigbee_friendly_name}' [{zigbee_device_ieee}]. Linked to Indigo device '{zd_dev.name}' [{zd_dev.deviceTypeId}]")

            self.iterate_grouped_devices(zd_dev.id)  # Initialise the key value lists for Indigo device updates for each device in the device group

            self.process_topic_last_seen(zd_dev, json_payload)  # For every Indigo Zigbee device type update 'last seen'

            self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT] += 1
            match zd_dev.deviceTypeId:
                case "blind":
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_position(zd_dev, json_payload)
                    self.process_property_state(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)

                case "button":
                    self.process_property_action(zd_dev, json_payload)
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "contactSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_contact(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "waterLeakSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_water_leak(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "dimmer":
                    self.process_property_brightness(zd_dev, json_payload)
                    self.process_property_color_mode(zd_dev, json_payload)
                    self.process_property_color(zd_dev, json_payload)
                    self.process_property_color_temp(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_state(zd_dev, json_payload)

                case "humiditySensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_humidity(zd_dev, json_payload)
                    self.process_property_light_level(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "illuminanceSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_humidity(zd_dev, json_payload)
                    self.process_property_illuminance(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_occupancy(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)

                case "motionSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_humidity(zd_dev, json_payload)
                    self.process_property_illuminance(zd_dev, json_payload)
                    self.process_property_occupancy(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "multiDimmer":
                    self.process_property_multi_brightness(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_multi_state(zd_dev, json_payload)

                case "multiOutlet":
                    self.process_property_action(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_multi_state(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "multiSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_humidity(zd_dev, json_payload)
                    self.process_property_illuminance(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_occupancy(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "multiSocket":
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_power_left_right(zigbee_coordinator_ieee, zd_dev, json_payload)
                    self.process_property_multi_state(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)

                case "multiSwitch":
                    if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT] > 1:
                        self.process_property_action_multi_switch(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_multi_state(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)

                case "outlet":
                    self.process_property_energy(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_power(zigbee_coordinator_ieee, zd_dev, json_payload)
                    self.process_property_state(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "presenceSensor":
                    # TODO: Implement process_property_presence for standalone presence sensors
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)

                case "radarSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_humidity(zd_dev, json_payload)
                    self.process_property_illuminance(zd_dev, json_payload)
                    self.process_property_radar(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_target_distance(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "remoteAudio":
                    # DEBUG self.zigbeeLogger.error(f"{zd_dev.name}: Message Count = {self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT]}")
                    if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT] > 1:
                        self.process_property_action_remote_audio(zd_dev, json_payload)
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)

                case "remoteDimmer":
                    # DEBUG self.zigbeeLogger.error(f"{zd_dev.name}: Message Count = {self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT]}")
                    if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT] > 1:
                        self.process_property_action_remote_dimmer(zd_dev, json_payload)
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)

                case "temperatureSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_humidity(zd_dev, json_payload)
                    self.process_property_light_level(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_pressure(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

                case "sceneRotary":
                    self.process_property_battery(zd_dev, json_payload)
                    if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT] > 1:
                        self.process_property_action_scene_rotary(zd_dev, json_payload, self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee])
                    self.process_property_rotations(zd_dev, json_payload, self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee])

                case "soilSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_humidity(zd_dev, json_payload)
                    self.process_property_illuminance(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_soil_moisture(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)

                case "switch":
                    if self.globals[ZD][zigbee_coordinator_ieee][zigbee_device_ieee][ZD_MESSAGE_COUNT] > 1:
                        self.process_property_action_switch(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_multi_state(zd_dev, json_payload)
                    self.process_property_temperature(zd_dev, json_payload)

                case "thermostat":
                    pass

                case "vibrationSensor":
                    self.process_property_battery(zd_dev, json_payload)
                    self.process_property_link_quality(zd_dev, json_payload)
                    self.process_property_action_vibration(zd_dev, json_payload)
                    self.process_property_angles(zd_dev, json_payload)
                    self.process_property_vibration(zd_dev, json_payload)
                    self.process_property_strength(zd_dev, json_payload)
                    self.process_property_voltage(zd_dev, json_payload)

            # Now update the Indigo Zigbee device states for all devices in the device group
            for dev_id, key_value_list in self.key_value_lists.items():
                dev = indigo.devices[dev_id]
                if dev.enabled:
                    dev.updateStatesOnServer(key_value_list)

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def iterate_grouped_devices(self, dev_id):
        # This method initialises the key value lists for Indigo device updates for each device in a device group
        try:
            self.key_value_lists = dict()
            dev_id_list = indigo.device.getGroupList(dev_id)
            for grouped_dev_id in dev_id_list:
                self.key_value_lists[grouped_dev_id] = list()

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    # if len(topics_list) == 5 and topics_list[4] == "status":
    #     with self.globals[LOCK_ZB_LINKED_INDIGO_DEVICES]:
    #         for dev_id in self.globals[ZB_HUBS][hub_name][ZB_DEVICES][zigbee_device_name][ZB_LINKED_INDIGO_DEVICES]:
    #             dev = indigo.devices[dev_id]
    #             if dev.pluginProps.get("uspContact", False):
    #                 if payload == "open":
    #                     dev.updateStateOnServer(key="onOffState", value=True)
    #                     if topics_list[3] in ZB_PRIMARY_INDIGO_DEVICE_TYPES_AND_HABITAT_PROPERTIES[dev.deviceTypeId]:
    #                         dev.updateStateImageOnServer(indigo.kStateImageSel.SensorOn)
    #                 else:
    #                     dev.updateStateOnServer(key="onOffState", value=False)
    #                     if topics_list[3] in ZB_PRIMARY_INDIGO_DEVICE_TYPES_AND_HABITAT_PROPERTIES[dev.deviceTypeId]:
    #                         dev.updateStateImageOnServer(indigo.kStateImageSel.SensorOff)
    #                 if not bool(dev.pluginProps.get("hideContactBroadcast", False)):
    #                     self.zigbeeLogger.info(f"received \"{dev.name}\" contact sensor \"{payload}\" event")

    #         # Check for HVAC Mode
    #         elif topics_list[3] == "mode":
    #             with self.globals[LOCK_ZB_LINKED_INDIGO_DEVICES]:
    #                 for dev_id in self.globals[ZB_HUBS][hub_name][ZB_DEVICES][zigbee_device_name][ZB_LINKED_INDIGO_DEVICES]:
    #                     dev = indigo.devices[dev_id]
    #                     if dev.deviceTypeId == "thermostat" and dev.pluginProps.get("uspHvacMode", False):
    #                         if payload == "off" or payload == "switched off":
    #                             indigo_state_value = indigo.kHvacMode.Off
    #                         elif payload == "heat":
    #                             indigo_state_value = indigo.kHvacMode.Heat
    #                         elif payload == "eco":
    #                             indigo_state_value = indigo.kHvacMode.Cool
    #                         elif payload == "auto":
    #                             indigo_state_value = indigo.kHvacMode.HeatCool
    #                         else:
    #                             self.zigbeeLogger.warning(f"received \"{dev.name}\" hvac unknown mode update: payload = '{payload}'")
    #                             return
    #
    #                         dev.updateStateOnServer(key='hvacMode', value=payload)
    #                         if not bool(dev.pluginProps.get("hideHvacModeBroadcast", False)):
    #                             dev.updateStateOnServer(key='hvacOperationMode', value=indigo_state_value)
    #                             self.zigbeeLogger.info(f"received \"{dev.name}\" hvac mode update to {payload}")
    #
    #         # Check for HVAC State
    #         elif topics_list[3] == "state":
    #             with self.globals[LOCK_ZB_LINKED_INDIGO_DEVICES]:
    #                 for dev_id in self.globals[ZB_HUBS][hub_name][ZB_DEVICES][zigbee_device_name][ZB_LINKED_INDIGO_DEVICES]:
    #                     dev = indigo.devices[dev_id]
    #                     if dev.subType == indigo.kDimmerDeviceSubType.Blind and dev.pluginProps.get("uspState", False):
    #                         dev.updateStateOnServer(key='state', value=payload)
    #                         if not bool(dev.pluginProps.get("hideStateBroadcast", False)):
    #                             self.zigbeeLogger.info(f"received \"{dev.name}\" state update to {payload}")
    #
    #         # Check for Setpoint
    #         elif topics_list[3] == "thermostat-setpoint":
    #             with self.globals[LOCK_ZB_LINKED_INDIGO_DEVICES]:
    #                 for dev_id in self.globals[ZB_HUBS][hub_name][ZB_DEVICES][zigbee_device_name][ZB_LINKED_INDIGO_DEVICES]:
    #                     dev = indigo.devices[dev_id]
    #                     if dev.pluginProps.get("uspSetpoint", False):
    #                         try:
    #                             setpointUnitsConversion = dev.pluginProps.get("uspSetpointUnitsConversion", "C")
    #                             if setpointUnitsConversion in ["C", "F>C"]:  # noqa [Duplicated code fragment!]
    #                                 setpoint_unit_ui = "°C"
    #                             else:
    #                                 setpoint_unit_ui = "°F"
    #                             if setpointUnitsConversion == "C>F":
    #                                 setpoint = float(((float(payload) * 9) / 5) + 32.0)
    #                             elif setpointUnitsConversion == "F>C":
    #                                 setpoint = float(((float(payload) - 32.0) * 5) / 9)
    #                             else:
    #                                 setpoint = float(payload)
    #                         except ValueError:
    #                             return
    #
    #                         decimal_places = int(dev.pluginProps.get("uspSetpointDecimalPlaces", 0))
    #                         value, uiValue = self.processDecimalPlaces(setpoint, decimal_places, setpoint_unit_ui, INDIGO_NO_SPACE_BEFORE_UNITS)
    #                         dev.updateStateOnServer(key='setpointHeat', value=value, uiValue=uiValue)
    #                         # if topics_list[3] in ZB_DEVICE_TYPES_MAIN_HABITAT_PROPERTIES[dev.deviceTypeId]:
    #                         #     dev.updateStateImageOnServer(indigo.kStateImageSel.TemperatureSensor)
    #                         if not bool(dev.pluginProps.get("hideSetpointBroadcast", False)):
    #                             self.zigbeeLogger.info(f"received \"{dev.name}\" setpoint update to {uiValue}")
    #

    def determine_secondary_device_id(self, dev_id, secondary_dev_type_id):
        try:
            # TODO: Use links stored in Primary
            dev_id_list = indigo.device.getGroupList(dev_id)
            secondary_dev_id = 0
            if len(dev_id_list) > 1:
                for grouped_dev_id in dev_id_list:
                    if grouped_dev_id != dev_id and indigo.devices[grouped_dev_id].deviceTypeId == secondary_dev_type_id:
                        secondary_dev_id = grouped_dev_id
                        break
            return secondary_dev_id

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def processDecimalPlaces(self, field, decimal_places, units, space_before_units):
        try:
            units_plus_optional_space = f" {units}" if space_before_units else f"{units}"  # noqa [Duplicated code fragment!]
            if decimal_places == 0:
                return int(field), f"{int(field)}{units_plus_optional_space}"
            else:
                if type(field) is float:
                    value = round(field, decimal_places)
                else:
                    # Assume field is an int
                    divisor = pow(10, decimal_places)
                    value = round((field / divisor), decimal_places)
                uiValue = "{{0:.{0}f}}{1}".format(decimal_places, units_plus_optional_space).format(value)

                return value, uiValue

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement

    def mqtt_filter_log_processing(self, zigbee_coordinator_ieee, topic_friendly_name, topics, payload):
        try:
            log_mqtt_msg = False  # Assume MQTT message should NOT be logged

            # Check if MQTT message filtering required
            if MQTT_FILTERS in self.globals and zigbee_coordinator_ieee in self.globals[MQTT_FILTERS]:
                if len(self.globals[MQTT_FILTERS][zigbee_coordinator_ieee]) > 0 and self.globals[MQTT_FILTERS][zigbee_coordinator_ieee] != ["NONE"]:
                    # As entries exist in the filter list, only log MQTT message for Zigbee device in the filter list
                    if self.globals[MQTT_FILTERS][zigbee_coordinator_ieee] == ["ALL"]:
                        log_mqtt_msg = True
                    else:
                        if topic_friendly_name in self.globals[MQTT_FILTERS][zigbee_coordinator_ieee]:
                            log_mqtt_msg = True

            if log_mqtt_msg:
                self.zigbeeLogger.debug(f"MQTT logging for '{topic_friendly_name}': Topic='{topics}'\n          Payload='{payload}'\n")  # noqa [Unresolved attribute reference]

        except Exception as exception_error:
            self.exception_handler(exception_error, True)  # Log error and display failing statement
