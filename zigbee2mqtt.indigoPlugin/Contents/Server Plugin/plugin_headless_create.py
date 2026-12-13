#! /usr/bin/env python
# -*- coding: utf-8 -*-
#
# Zigbee2mqtt - Plugin © Autolog 2023-2026
#
# Headless Indigo device creation and reconfiguration, for callers outside the Mac client
# (for example another plugin, or an AI assistant through an MCP server).
#
# Three hidden plugin actions:
#   listUnallocatedZigbeeDevices  - Zigbee devices that have no Indigo device yet
#   createIndigoDevice            - create one by running this plugin's OWN config-dialog
#                                   functions headlessly, so the props are built by the same
#                                   code as a hand-made device.
#   reconfigureIndigoDevice       - change dialog choices on an EXISTING device of this plugin, as opening
#                                   its dialog, changing something and pressing Save would. Never renames
#                                   or deletes.
#
# Pure helpers are module-level functions so they can be unit tested without Indigo.

import json
import logging
import os
import re
import threading
import xml.etree.ElementTree as ET

try:
    # noinspection PyUnresolvedReferences
    import indigo
except ImportError:
    pass

from constants import (
    MQTT_CONNECTED,
    ZC,
    ZC_TO_INDIGO_ID,
    ZD,
    ZD_DEFINITION,
    ZD_DESCRIPTION_HW,
    ZD_FRIENDLY_NAME,
    ZD_INDIGO_DEVICE_ID,
    ZD_MODEL,
    ZD_PRIMARY_INDIGO_DEVICE_TYPES_AND_ZIGBEE_PROPERTIES,
    ZD_PROPERTIES,
    ZD_PROPERTIES_SUPPORTED_BY_DEVICE_TYPES,
    ZD_VENDOR,
)

# Device types that are never created through the primary-device dialog
NON_PRIMARY_DEVICE_TYPES = ("zigbeeCoordinator", "zigbeeGroupDimmer", "zigbeeGroupRelay")

# refresh_ui_callback_device() switches on UpdateDeviceName when the Indigo name starts with this
# (the name Indigo gives a device created in the Mac client). device_start_comm_zigbee_device() then renames.
INDIGO_DEFAULT_NAME_PREFIX = "new device "

LOGGER_NAME = "Plugin.Zigbee2mqtt"

SECRET_KEY_MARKERS = ("password", "username", "encryption")
ZIGBEE_IEEE_PROPS = ("zigbee_device_ieee", "zigbee_coordinator_ieee")

_NO_DEFAULT = object()
_XML_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")
_USP_INDIGO_RE = re.compile(r"^usp.+Indigo$")
_NON_VALUE_FIELD_TYPES = ("label", "separator", "button")

NOTE_LIST = ("suggested_types are hints only (a Zigbee property being offered does not guarantee the type validates); "
             "createIndigoDevice validation decides. Devices that have left the network may still be listed "
             "until Zigbee2MQTT or the plugin forgets them. ready=False means the device is not yet fully "
             "described by Zigbee2MQTT and cannot be created yet.")
NOTE_RECONFIGURE = ("Secondary devices and state changes caused by this change may appear a few seconds after this action "
                    "returns, when Indigo restarts the device. The device was not renamed or deleted.")
NOTE_CREATE = ("Secondary devices, any rename by the plugin and first state readings appear AFTER this action returns, "
               "when Indigo starts the new device.")


class HeadlessCreateError(Exception):
    """A precondition or dialog step failed. The message is a friendly sentence for the caller."""


# =============================================================================
# Pure helpers (no Indigo needed)
# =============================================================================

# ---------- XML-safe return values ----------

def is_valid_xml_name(key):
    """Indigo serialises an action result as XML so every dict key must be a valid XML tag name."""
    return isinstance(key, str) and bool(_XML_NAME_RE.match(key)) and not key.lower().startswith("xml")


def validate_xml_safe(value, path="result"):
    """Raise ValueError unless value is made only of None/bool/int/float/str/dict/list/tuple with XML-safe dict keys."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return
    if isinstance(value, dict):
        for key, sub_value in value.items():
            if not is_valid_xml_name(key):
                raise ValueError(f"Invalid XML dict key {key!r} at {path} (keys must start with a letter or '_'; put ids in values)")
            validate_xml_safe(sub_value, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, sub_value in enumerate(value):
            validate_xml_safe(sub_value, f"{path}[{index}]")
        return
    raise ValueError(f"Unsupported type {type(value).__name__} at {path}")


def to_indigo(value):
    """Validate then convert a Python structure to indigo.Dict / indigo.List."""
    validate_xml_safe(value)

    def convert(item):
        if isinstance(item, dict):
            result = indigo.Dict()
            for key, sub_item in item.items():
                result[key] = convert(sub_item)
            return result
        if isinstance(item, (list, tuple)):
            result = indigo.List()
            for sub_item in item:
                result.append(convert(sub_item))
            return result
        return item

    return convert(value)


# ---------- Parameter parsing ----------

def parse_bool_param(value, name, default=False):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise HeadlessCreateError(f"Parameter '{name}' must be true or false (got {value!r}).")


def parse_int_param(value, name):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise HeadlessCreateError(f"Parameter '{name}' must be an integer (got {value!r}).")
    try:
        return int(str(value).strip())
    except ValueError:
        raise HeadlessCreateError(f"Parameter '{name}' must be an integer (got {value!r}).")


def parse_overrides_param(value):
    """overrides may be absent, a JSON object string, or a dict-like. Returns a plain dict."""
    if value is None or value == "":
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as err:
            raise HeadlessCreateError(f"Parameter 'overrides' is not valid JSON: {err}")
    try:
        if not isinstance(value, dict):
            value = dict(value)  # indigo.Dict
    except (TypeError, ValueError):
        raise HeadlessCreateError("Parameter 'overrides' must be a JSON object of field id to value.")
    return dict(value)


# ---------- Config dialog XML model ----------

def _parse_xml_fragment(xml_text):
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", xml_text).strip()
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        return ET.fromstring(f"<Root>{text}</Root>")


def _field_model(element):
    list_element = element.find("List")
    list_model = None
    if list_element is not None:
        list_model = {
            "class": list_element.get("class"),
            "method": list_element.get("method"),
            "filter": list_element.get("filter"),
            "options": [option.get("value") for option in list_element.findall("Option")],
        }
    default = element.get("defaultValue")
    if default is None:
        default = element.get("default")
    return {
        "id": element.get("id"),
        "type": element.get("type"),
        "default": default,
        "visible_binding_id": element.get("visibleBindingId"),
        "visible_binding_value": element.get("visibleBindingValue"),
        "list": list_model,
    }


def _collect_fields(element, template_dir, fields):
    for child in element:
        if child.tag == "Field":
            if child.get("id"):
                fields.append(_field_model(child))
        elif child.tag == "Template":
            template_file = child.get("file")
            if not template_dir or not template_file:
                raise ValueError(f"Unresolved <Template file={template_file!r}> and no template directory given")
            with open(os.path.join(template_dir, template_file), "r", encoding="utf-8") as template_handle:
                _collect_fields(_parse_xml_fragment(template_handle.read()), template_dir, fields)
        else:
            _collect_fields(child, template_dir, fields)


def parse_config_fields(xml_text, template_dir=None):
    """Parse a ConfigUI XML string into a list of field models, in document order.
    Any <Template file=...> element still present is resolved from template_dir."""
    fields = []
    _collect_fields(_parse_xml_fragment(xml_text), template_dir, fields)
    return fields


def default_for_field(field):
    """Dialog default as the Mac client applies it, or _NO_DEFAULT.
    checkbox: default or False; textfield: default or ""; menu/list: default if present else unset."""
    field_type = field["type"]
    default = field["default"]
    if field_type in _NON_VALUE_FIELD_TYPES:
        return _NO_DEFAULT
    if field_type == "checkbox":
        return default is not None and default.strip().lower() == "true"
    if field_type == "textfield":
        return default if default is not None else ""
    if field_type in ("menu", "list"):
        return default if default is not None else _NO_DEFAULT
    return _NO_DEFAULT


def is_deferred_menu(field):
    """A dynamic-list usp* menu with a visibleBindingId: the Mac client does not apply its XML default up front."""
    list_model = field["list"]
    return (field["id"].startswith("usp") and field["type"] in ("menu", "list")
            and list_model is not None and bool(list_model["method"])
            and bool(field.get("visible_binding_id")))


def seed_defaults(values, fields):
    """Set dialog defaults for keys STILL missing from values (deferred menus are skipped). Returns the keys seeded."""
    seeded = []
    for field in fields:
        if field["id"] in values or is_deferred_menu(field):
            continue
        default = default_for_field(field)
        if default is _NO_DEFAULT:
            continue
        values[field["id"]] = default
        seeded.append(field["id"])
    return seeded


def build_usp_property_map(fields):
    """{usp checkbox id: zigbeeProperty* field id}, built ONLY from visibleBindingId in the XML."""
    mapping = {}
    for field in fields:
        if (field["type"] == "checkbox" and field["id"].startswith("usp")
                and (field["visible_binding_id"] or "").startswith("zigbeeProperty")
                and (field["visible_binding_value"] or "").lower() == "true"):
            mapping[field["id"]] = field["visible_binding_id"]
    return mapping


def tick_properties(values, usp_map):
    """Tick each usp checkbox whose bound zigbeeProperty* value is True. Returns the ticked ids."""
    ticked = []
    for usp_id, property_id in usp_map.items():
        if values.get(property_id, False) is True:
            values[usp_id] = True
            ticked.append(usp_id)
    return ticked


def usp_fields(fields):
    """{id: field} for the usp value fields of a dialog."""
    return {f["id"]: f for f in fields
            if f["id"].startswith("usp") and f["type"] in ("checkbox", "menu", "list", "textfield")}


def is_usp_indigo_menu(field):
    return field["type"] in ("menu", "list") and bool(_USP_INDIGO_RE.match(field["id"]))


def validate_overrides(overrides, fields):
    """Check overrides against the dialog's usp fields; return normalised {key: value}. Raises HeadlessCreateError."""
    usp = usp_fields(fields)
    clean = {}
    for key, value in overrides.items():
        if key not in usp:
            raise HeadlessCreateError(f"Override '{key}' is not a usp field of this device type's dialog.")
        field = usp[key]
        if field["type"] == "checkbox":
            if not isinstance(value, bool):
                raise HeadlessCreateError(f"Override '{key}' is a checkbox and must be true or false (got {value!r}).")
            clean[key] = value
        elif is_usp_indigo_menu(field):
            if str(value) not in ("0", "1", "2", "3"):
                raise HeadlessCreateError(f"Override '{key}' must be \"0\", \"1\", \"2\" or \"3\" (got {value!r}).")
            clean[key] = str(value)
        elif field["type"] in ("menu", "list"):
            static_options = (field["list"] or {}).get("options") or []
            if static_options and str(value) not in static_options:
                raise HeadlessCreateError(f"Override '{key}' must be one of {static_options} (got {value!r}).")
            clean[key] = str(value)
        else:  # textfield
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise HeadlessCreateError(f"Override '{key}' must be a string or number (got {value!r}).")
            clean[key] = str(value)
    return clean


def _is_visible(field, values):
    """The Mac client shows a field when it has no visibleBindingId, or the bound value equals visibleBindingValue.
    A missing binding key counts as not visible."""
    binding_id = field.get("visible_binding_id")
    if not binding_id:
        return True
    if binding_id not in values:
        return False
    return _normalise(values.get(binding_id)) == _normalise(field.get("visible_binding_value"))


def normalise_usp_menus(values, fields, get_option_ids, override_keys=()):
    """Imitate the Mac client's treatment of dynamic usp* menus ("unset" = None or ""):
    - hidden, unset: "" (key made to exist; get_option_ids is not called);
    - hidden, set: offered -> left; not offered -> raises if overridden, else "";
    - visible: options must be non-empty (else raises); set and offered -> left; set, not offered -> raises if
      overridden, usp*Indigo menu -> first option, other menu -> left; unset -> the XML default if offered,
      else first option for a usp*Indigo menu, else "".
    Static-option menus are untouched. get_option_ids(field) -> list of option ids. Returns
    [{"key", "from", "to"}, ...] for the values that were changed."""
    changes = []

    def record(key, current, new_value):
        values[key] = new_value
        changes.append({"key": key, "from": "" if current is None else str(current), "to": new_value})

    for field in fields:
        if not (field["id"].startswith("usp") and field["type"] in ("menu", "list")):
            continue
        list_model = field["list"]
        if list_model is None or not list_model["method"]:
            continue
        key = field["id"]
        current = values.get(key)
        unset = current in (None, "")
        if not _is_visible(field, values):
            if unset:
                values[key] = ""
                if current is None:
                    changes.append({"key": key, "from": "", "to": ""})
                continue
            option_ids = [str(o) for o in get_option_ids(field)]
            if str(current) in option_ids:
                continue
            if key in override_keys:
                raise HeadlessCreateError(f"Override '{key}'={current!r} conflicts with the options offered for this device: valid options are {option_ids}.")
            record(key, current, "")
            continue
        option_ids = [str(o) for o in get_option_ids(field)]
        if not option_ids:
            raise HeadlessCreateError(f"No options are offered for '{field['id']}' for this device type.")
        if not unset:
            if str(current) in option_ids:
                continue
            if key in override_keys:
                raise HeadlessCreateError(f"Override '{key}'={current!r} conflicts with the options offered for this device: valid options are {option_ids}.")
            if is_usp_indigo_menu(field):
                record(key, current, option_ids[0])
            continue
        default = field.get("default")
        if default is not None and str(default) in option_ids:
            record(key, current, str(default))
        elif is_usp_indigo_menu(field):
            record(key, current, option_ids[0])
        else:
            record(key, current, "")
    return changes


# ---------- Device type / list helpers ----------

def parse_devices_xml_creatable(xml_text):
    """Set of device ids in devices.xml that are not allowUserCreation="false". Commented-out devices are absent."""
    root = _parse_xml_fragment(xml_text)
    creatable = set()
    for device in root.iter("Device"):
        if (device.get("allowUserCreation") or "true").strip().lower() != "false" and device.get("id"):
            creatable.add(device.get("id"))
    return creatable


def compute_creatable_types(primary_map, type_ids_available, devices_xml_creatable):
    return sorted(t for t in primary_map
                  if t not in NON_PRIMARY_DEVICE_TYPES and t in type_ids_available and t in devices_xml_creatable)


def suggest_types(properties, primary_map, creatable):
    offered = set(properties or [])
    return sorted(t for t in creatable if any(p in offered for p in primary_map.get(t, [])))


def resolve_coordinator(globals_dict, coordinator_ieee):
    """-> (coordinator_ieee, None) or (None, friendly error). Refuses when none exists or it is not connected."""
    coordinators = globals_dict.get(ZC_TO_INDIGO_ID) or {}
    if not coordinators:
        return None, "No Zigbee Coordinator device is configured in the Zigbee2MQTT plugin."
    if coordinator_ieee in (None, ""):
        if len(coordinators) != 1:
            return None, f"Several Zigbee Coordinators exist; pass 'coordinator_ieee' (one of {sorted(coordinators)})."
        coordinator_ieee = next(iter(coordinators))
    if coordinator_ieee not in coordinators:
        return None, f"Unknown Zigbee Coordinator '{coordinator_ieee}' (known: {sorted(coordinators)})."
    zc_dev_id = coordinators[coordinator_ieee]
    if not (globals_dict.get(ZC) or {}).get(zc_dev_id, {}).get(MQTT_CONNECTED, False):
        return None, (f"Zigbee Coordinator '{coordinator_ieee}' is not connected to its MQTT broker, so the Zigbee device "
                      f"list may be missing or stale. Check the coordinator device and the MQTT broker, then retry.")
    return coordinator_ieee, None


def format_errors(errors):
    try:
        return "; ".join(f"{k}: {v}" for k, v in errors.items())
    except AttributeError:
        return str(errors)


def check_postconditions(values, zigbee_device_ieee, coordinator_ieee):
    """List of problems with the values about to be saved (empty list = fine)."""
    problems = []
    if values.get("zigbeePropertiesInitialised") is not True:
        problems.append("zigbeePropertiesInitialised is not True")
    if not values.get("address"):
        problems.append("address is not set")
    elif values.get("address") != zigbee_device_ieee:
        problems.append(f"address is {values.get('address')!r}, expected {zigbee_device_ieee!r}")
    if values.get("zigbee_device_ieee") != zigbee_device_ieee:
        problems.append(f"zigbee_device_ieee is {values.get('zigbee_device_ieee')!r}, expected {zigbee_device_ieee!r}")
    if values.get("zigbee_coordinator_ieee") != coordinator_ieee:
        problems.append(f"zigbee_coordinator_ieee is {values.get('zigbee_coordinator_ieee')!r}, expected {coordinator_ieee!r}")
    if values.get("primaryIndigoDevice") is not True:
        problems.append("primaryIndigoDevice is not True")
    return problems


# ---------- Dry-run diff ----------

def _normalise(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    if text.strip().lower() in ("true", "false"):
        return text.strip().lower()
    return text


def is_secret_key(key):
    return any(marker in key.lower() for marker in SECRET_KEY_MARKERS)


def is_gated_key(key):
    return key == "address" or key == "primaryIndigoDevice" or key.startswith("Supports") or key.startswith("usp") or key in ZIGBEE_IEEE_PROPS


def classify_diff(generated, real):
    """Compare generated props with a real device's props. Values of secret keys are never included."""
    different, only_generated, only_real = [], [], []
    for key in sorted(generated):
        if key not in real:
            only_generated.append(key)
        elif _normalise(generated[key]) != _normalise(real[key]):
            masked = is_secret_key(key)
            different.append({"key": key,
                              "generated": "<masked>" if masked else str(generated[key]),
                              "real": "<masked>" if masked else str(real[key])})
    for key in sorted(real):
        if key not in generated:
            only_real.append(key)
    return {"different": different,
            "only_generated": only_generated,
            "only_real": only_real,
            "gated_different": [d for d in different if is_gated_key(d["key"])]}


# ---------- Reconfigure helpers ----------

def diff_props(current, new):
    """Compare a device's current pluginProps with the values about to be saved.
    Returns (changed, added_keys, removed_keys). changed = [{"key", "from", "to"}, ...] sorted by key; a value counts as
    unchanged only when _normalise() gives the same text (the same rule as classify_diff). Values of secret keys are
    masked but a change to them is still reported."""
    changed = []
    for key in sorted(new):
        if key in current and _normalise(new[key]) != _normalise(current[key]):
            masked = is_secret_key(key)
            changed.append({"key": key,
                            "from": "<masked>" if masked else str(current[key]),
                            "to": "<masked>" if masked else str(new[key])})
    added_keys = sorted(key for key in new if key not in current)
    removed_keys = sorted(key for key in current if key not in new)
    return changed, added_keys, removed_keys


def check_overrides_offered(overrides, usp_map, values):
    """Refuse an override that ticks a usp checkbox whose paired zigbeeProperty* value is not True in values
    (the device does not offer the property, or this device type does not support it). Unticking is always fine.
    usp checkboxes without a pairing in usp_map are not checked here. Raises HeadlessCreateError."""
    for key, value in overrides.items():
        property_id = usp_map.get(key)
        if property_id is None or value is not True:
            continue
        if values.get(property_id) is not True:
            raise HeadlessCreateError(f"Override '{key}' cannot be ticked: this device's type does not support the property "
                                      f"('{property_id}' is not offered for it), so it cannot be added.")


def reconfigure_target_ieees(plugin_props):
    """-> (coordinator_ieee, zigbee_device_ieee) from an existing device's pluginProps. Raises HeadlessCreateError when
    the device is not a saved primary Zigbee device."""
    coordinator_ieee = (plugin_props.get("zigbee_coordinator_ieee") or "").strip()
    zigbee_device_ieee = (plugin_props.get("zigbee_device_ieee") or "").strip()
    if not coordinator_ieee or not zigbee_device_ieee or coordinator_ieee.startswith("-") or zigbee_device_ieee.startswith("-"):
        raise HeadlessCreateError("This Indigo device is not linked to a Zigbee device (no zigbee_coordinator_ieee / zigbee_device_ieee "
                                  "in its settings), so it cannot be reconfigured here.")
    if plugin_props.get("zigbeePropertiesInitialised") is not True:
        raise HeadlessCreateError("This Indigo device has never been saved in the plugin's settings dialog "
                                  "(zigbeePropertiesInitialised is not True); open its Settings in Indigo and press Save once first.")
    return coordinator_ieee, zigbee_device_ieee


def zd_entry_is_ready(zd_entry):
    """True when a globals[ZD][coordinator][ieee] entry is fully described by Zigbee2MQTT (same test create uses)."""
    return (zd_entry is not None and ZD_PROPERTIES in zd_entry
            and ZD_FRIENDLY_NAME in zd_entry and ZD_DEFINITION in zd_entry)


# ---------- What each device type would use (list action) ----------

# Zigbee properties the plugin looks up under another key of ZD_PROPERTIES_SUPPORTED_BY_DEVICE_TYPES
# (plugin_list_generators.list_zigbee_device_selected: angle*/action_rotation* -> "rotations",
#  illuminance_lux -> "illuminance", device_temperature -> "temperature").
PROPERTY_TABLE_ALIASES = {
    "angle": "rotations", "angle_x": "rotations", "angle_x_absolute": "rotations", "angle_y": "rotations",
    "angle_y_absolute": "rotations", "angle_z": "rotations",
    "action_rotation_angle": "rotations", "action_rotation_angle_speed": "rotations", "action_rotation_percent": "rotations",
    "action_rotation_percent_speed": "rotations", "action_rotation_time": "rotations",
    "illuminance_lux": "illuminance", "device_temperature": "temperature",
}


def type_properties(properties, type_ids, table=None):
    """For each type in type_ids: {"type", "used", "not_used"}. A Zigbee property is "used" when the type is in
    table[property] (after PROPERTY_TABLE_ALIASES), "not_used" when the table knows the property but not that type.
    Properties the table does not know at all are neither (the plugin offers no choice for them). Names are
    de-duplicated, in the device's order."""
    if table is None:
        table = ZD_PROPERTIES_SUPPORTED_BY_DEVICE_TYPES
    known = []
    for name in properties or []:
        if name in known:
            continue
        key = name if name in table else PROPERTY_TABLE_ALIASES.get(name)
        if key in table:
            known.append(name)
    result = []
    for type_id in type_ids:
        used, not_used = [], []
        for name in known:
            key = name if name in table else PROPERTY_TABLE_ALIASES[name]
            (used if type_id in table[key] else not_used).append(name)
        result.append({"type": type_id, "used": used, "not_used": not_used})
    return result


# ---------- Swallowed-failure detection ----------

class FailureRecorder:
    """Context manager. The plugin's functions catch their own exceptions and call self.exception_handler() or
    self.logger.error(). While active, any call to plugin.exception_handler and any ERROR record logged on this
    thread to the plugin logger is recorded in .messages. Everything is restored on exit."""

    def __init__(self, plugin, logger_name=LOGGER_NAME):
        self.plugin = plugin
        self.logger_name = logger_name
        self.messages = []
        self._thread_id = None
        self._handler = None
        self._had_instance_attr = False
        self._original = None

    @property
    def failed(self):
        return bool(self.messages)

    def __enter__(self):
        recorder = self
        self._thread_id = threading.get_ident()

        class _Handler(logging.Handler):
            def emit(self, record):
                if record.levelno >= logging.ERROR and record.thread == recorder._thread_id:
                    recorder.messages.append(f"log error: {record.getMessage()}")

        self._had_instance_attr = "exception_handler" in vars(self.plugin)
        self._original = self.plugin.exception_handler

        def wrapper(exception_error_message, log_failing_statement=False):
            if threading.get_ident() == recorder._thread_id:
                recorder.messages.append(f"exception_handler: {exception_error_message}")
            return recorder._original(exception_error_message, log_failing_statement)

        self.plugin.exception_handler = wrapper
        self._handler = _Handler(level=logging.ERROR)
        logging.getLogger(self.logger_name).addHandler(self._handler)
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            logging.getLogger(self.logger_name).removeHandler(self._handler)
        finally:
            if self._had_instance_attr:
                self.plugin.exception_handler = self._original
            else:
                del self.plugin.exception_handler
        return False


# =============================================================================
# Mixin
# =============================================================================

# noinspection PyPep8Naming
class HeadlessCreateMixin:
    """Hidden actions letting another plugin list and create Zigbee2MQTT Indigo devices."""

    # ----------------------------- shared lookups -----------------------------

    def _hl_server_plugin_dir(self):
        return os.path.join(self.pluginFolderPath, "Contents", "Server Plugin")

    def _hl_creatable_types(self):
        cached = getattr(self, "_hl_creatable_cache", None)
        if cached is not None:
            return cached
        devices_xml = os.path.join(self._hl_server_plugin_dir(), "devices.xml")
        try:
            with open(devices_xml, "r", encoding="utf-8") as handle:
                xml_creatable = parse_devices_xml_creatable(handle.read())
        except (OSError, ET.ParseError) as err:
            raise HeadlessCreateError(f"Could not read devices.xml to work out which device types can be created: {err}")
        creatable = compute_creatable_types(ZD_PRIMARY_INDIGO_DEVICE_TYPES_AND_ZIGBEE_PROPERTIES,
                                            set(self.devicesTypeDict.keys()), xml_creatable)
        self._hl_creatable_cache = creatable
        return creatable

    def _hl_coordinator(self, props):
        coordinator_ieee, error = resolve_coordinator(self.globals, props.get("coordinator_ieee"))
        if error:
            raise HeadlessCreateError(error)
        return coordinator_ieee

    @staticmethod
    def _hl_find_device_name_owner(name, ignore_id=None):
        """Return the existing device id using this name, or None. A failed lookup is not 'free'."""
        if name in indigo.devices:
            existing = indigo.devices[name]
            if existing.id != ignore_id:
                return existing.id
        return None

    # ----------------------------- action 1: list -----------------------------

    def list_unallocated_zigbee_devices(self, action, dev=None, callerWaitingForResult=None):  # noqa [parameter value is not used]
        try:
            props = action.props
            coordinator_ieee = self._hl_coordinator(props)
            creatable = self._hl_creatable_types()
            zigbee_devices = list(self.globals[ZD].get(coordinator_ieee, {}).items())  # snapshot: another thread inserts

            devices = []
            for zigbee_device_ieee, info in zigbee_devices:
                if zigbee_device_ieee == "" or info.get(ZD_INDIGO_DEVICE_ID) != 0:
                    continue  # mirrors list_zigbee_devices(): only entries explicitly unallocated
                if ZD_FRIENDLY_NAME not in info:
                    continue  # mirrors list_zigbee_devices()
                definition = info.get(ZD_DEFINITION) or {}
                properties = list(info.get(ZD_PROPERTIES, []))
                suggested = suggest_types(properties, ZD_PRIMARY_INDIGO_DEVICE_TYPES_AND_ZIGBEE_PROPERTIES, creatable)
                devices.append({
                    "ieee": zigbee_device_ieee,
                    "friendly_name": info[ZD_FRIENDLY_NAME],
                    "vendor": definition.get(ZD_VENDOR, ""),
                    "model": definition.get(ZD_MODEL, ""),
                    "description": definition.get(ZD_DESCRIPTION_HW, ""),
                    "properties": properties,
                    "suggested_types": suggested,
                    "type_properties": type_properties(properties, suggested),
                    "ready": ZD_PROPERTIES in info and ZD_DEFINITION in info,
                })
            devices.sort(key=lambda d: d["friendly_name"].lower())

            return to_indigo({"ok": True, "coordinator_ieee": coordinator_ieee, "count": len(devices),
                              "devices": devices, "creatable_types": creatable, "note": NOTE_LIST})
        except HeadlessCreateError as err:
            return to_indigo({"ok": False, "error": str(err)})
        except Exception as exception_error:  # an action that raises can hang the caller
            self.logger.exception(exception_error)
            return to_indigo({"ok": False, "error": f"Unexpected error: {exception_error}"})

    # ----------------------------- action 2: create -----------------------------

    def create_indigo_device(self, action, dev=None, callerWaitingForResult=None):  # noqa [parameter value is not used]
        try:
            return to_indigo(self._hl_create(action.props))
        except HeadlessCreateError as err:
            return to_indigo({"ok": False, "error": str(err)})
        except Exception as exception_error:  # an action that raises can hang the caller
            self.logger.exception(exception_error)
            return to_indigo({"ok": False, "error": f"Unexpected error: {exception_error}"})

    def _hl_create(self, props):
        # ---- A. early refusals: nothing has been created ----
        zigbee_device_ieee = (props.get("zigbee_device_ieee") or "").strip()
        type_id = (props.get("device_type") or "").strip()
        if not zigbee_device_ieee:
            raise HeadlessCreateError("Parameter 'zigbee_device_ieee' is required.")
        if not type_id:
            raise HeadlessCreateError("Parameter 'device_type' is required.")
        name = (props.get("name") or "").strip()
        dry_run = parse_bool_param(props.get("dry_run"), "dry_run")
        compare_device_id = parse_int_param(props.get("compare_device_id"), "compare_device_id")
        folder_id = parse_int_param(props.get("folder_id"), "folder_id")
        overrides_raw = parse_overrides_param(props.get("overrides"))

        if compare_device_id is not None and not dry_run:
            raise HeadlessCreateError("'compare_device_id' is only valid with dry_run=true.")
        if dry_run and compare_device_id is None:
            raise HeadlessCreateError("dry_run needs 'compare_device_id': an existing device of this type for this Zigbee device, "
                                      "because the dialog functions read an existing Indigo device.")

        coordinator_ieee = self._hl_coordinator(props)

        zd_entry = self.globals[ZD].get(coordinator_ieee, {}).get(zigbee_device_ieee)
        if (zd_entry is None or ZD_PROPERTIES not in zd_entry
                or ZD_FRIENDLY_NAME not in zd_entry or ZD_DEFINITION not in zd_entry):
            # ZD_FRIENDLY_NAME / ZD_DEFINITION guard: list_zigbee_device_selected() would otherwise write placeholders into globals
            raise HeadlessCreateError(f"Zigbee device '{zigbee_device_ieee}' is unknown, or still being interviewed by Zigbee2MQTT "
                                      f"- try again shortly.")

        owner_id = zd_entry.get(ZD_INDIGO_DEVICE_ID, 0)
        if owner_id != 0 and not (dry_run and owner_id == compare_device_id):
            owner_name = self._hl_device_name_for_message(owner_id)
            raise HeadlessCreateError(f"Zigbee device '{zigbee_device_ieee}' already has an Indigo device: {owner_name} (id {owner_id}).")

        creatable = self._hl_creatable_types()
        if type_id not in creatable:
            raise HeadlessCreateError(f"Device type '{type_id}' cannot be created. Creatable types: {creatable}.")

        if name:
            clash_id = self._hl_find_device_name_owner(name, ignore_id=compare_device_id)
            if clash_id is not None:
                raise HeadlessCreateError(f"An Indigo device named '{name}' already exists (id {clash_id}).")
        if folder_id is not None:
            self._hl_check_device_folder(folder_id)

        try:
            ui_xml = self.devicesTypeDict[type_id]["ConfigUIRawXml"]
        except KeyError:
            raise HeadlessCreateError(f"No dialog definition found for device type '{type_id}'.")
        try:
            fields = parse_config_fields(ui_xml, self._hl_server_plugin_dir())
        except (OSError, ValueError, ET.ParseError) as err:
            raise HeadlessCreateError(f"Could not read the dialog definition for '{type_id}': {err}")
        overrides = validate_overrides(overrides_raw, fields)

        if dry_run:
            return self._hl_dry_run(compare_device_id, type_id, coordinator_ieee, zigbee_device_ieee, fields, overrides, name)

        initial_name = name or f"{INDIGO_DEFAULT_NAME_PREFIX}{zigbee_device_ieee}"
        if not name and self._hl_find_device_name_owner(initial_name) is not None:
            raise HeadlessCreateError(f"An Indigo device named '{initial_name}' already exists (id {self._hl_find_device_name_owner(initial_name)}).")

        # ---- B. create first: the dialog functions index indigo.devices[dev_id] ----
        create_kwargs = dict(protocol=indigo.kProtocol.Plugin, name=initial_name, pluginId=self.pluginId,
                             deviceTypeId=type_id, props=indigo.Dict())
        if folder_id is not None:
            create_kwargs["folder"] = folder_id
        new_dev = indigo.device.create(**create_kwargs)

        saved = False
        recorder = FailureRecorder(self)
        try:
            with recorder:
                values, info = self._hl_run_dialog(new_dev.id, type_id, coordinator_ieee, zigbee_device_ieee, fields, overrides, bool(name))
                problems = check_postconditions(values, zigbee_device_ieee, coordinator_ieee)
                if problems:
                    raise HeadlessCreateError("Generated properties failed checks: " + "; ".join(problems))
                if recorder.failed:
                    raise HeadlessCreateError("The plugin reported errors while building the device: " + " | ".join(recorder.messages))

                # ---- G. save. From here on never auto-delete ----
                new_dev.replacePluginPropsOnServer(values)
                saved = True
                self.closed_device_config_ui(values, False, type_id, new_dev.id)

            linked = self.globals[ZD][coordinator_ieee][zigbee_device_ieee].get(ZD_INDIGO_DEVICE_ID) == new_dev.id
            if not linked:
                return {"ok": False, "created_id": new_dev.id, "routing_linked": False,
                        "error": (f"Device '{new_dev.name}' (id {new_dev.id}) was created but is NOT linked to Zigbee device "
                                  f"'{zigbee_device_ieee}', so it will not receive updates. Delete it or restart the plugin.")}
            result = {"ok": True, "created_id": new_dev.id, "created_name": indigo.devices[new_dev.id].name,
                      "routing_linked": True, "ticked_properties": info["ticked"], "coerced_menus": info["coerced"],
                      "note": NOTE_CREATE}
            if recorder.failed:
                result["warnings"] = list(recorder.messages)
            return result
        except Exception as err:
            if saved:
                self.logger.exception(err)
                return {"ok": False, "created_id": new_dev.id, "routing_linked": False,
                        "error": (f"Device id {new_dev.id} was created and saved but a later step failed ({err}); "
                                  f"it exists but may not be linked.")}
            deleted, delete_error = self._hl_delete_created(new_dev)
            message = str(err) if isinstance(err, HeadlessCreateError) else f"Unexpected error: {err}"
            if not isinstance(err, HeadlessCreateError):
                self.logger.exception(err)
            if not deleted:
                message += f" Also could not delete the just-created device id {new_dev.id} ({delete_error}); please delete it manually."
            return {"ok": False, "error": message, "deleted_created_device": deleted}

    # ----------------------------- action 3: reconfigure -----------------------------

    def reconfigure_indigo_device(self, action, dev=None, callerWaitingForResult=None):  # noqa [parameter value is not used]
        try:
            return to_indigo(self._hl_reconfigure(action.props))
        except HeadlessCreateError as err:
            return to_indigo({"ok": False, "error": str(err)})
        except Exception as exception_error:  # an action that raises can hang the caller
            self.logger.exception(exception_error)
            return to_indigo({"ok": False, "error": f"Unexpected error: {exception_error}"})

    def _hl_reconfigure(self, props):
        # ---- A. early refusals: nothing has been changed ----
        device_id = parse_int_param(props.get("device_id"), "device_id")
        if device_id is None:
            raise HeadlessCreateError("Parameter 'device_id' is required.")
        dry_run = parse_bool_param(props.get("dry_run"), "dry_run")
        overrides_raw = parse_overrides_param(props.get("overrides"))
        if not overrides_raw and not dry_run:
            raise HeadlessCreateError("Parameter 'overrides' must be a non-empty JSON object unless dry_run is true.")

        target = self._hl_get_device(device_id)  # "no such device" and "lookup failed" are different errors
        if target.pluginId != self.pluginId:
            raise HeadlessCreateError(f"Indigo device id {device_id} does not belong to the Zigbee2MQTT plugin.")
        type_id = target.deviceTypeId
        creatable = self._hl_creatable_types()
        if type_id not in creatable:
            raise HeadlessCreateError(f"Indigo device id {device_id} is of type '{type_id}', which cannot be reconfigured here. "
                                      f"Supported types: {creatable}.")

        current_props = dict(target.pluginProps)
        coordinator_ieee, zigbee_device_ieee = reconfigure_target_ieees(current_props)
        self._hl_coordinator({"coordinator_ieee": coordinator_ieee})  # refuses when unknown or not connected

        zd_entry = self.globals[ZD].get(coordinator_ieee, {}).get(zigbee_device_ieee)
        if not zd_entry_is_ready(zd_entry):
            raise HeadlessCreateError(f"Zigbee device '{zigbee_device_ieee}' is unknown to the plugin, or still being interviewed by "
                                      f"Zigbee2MQTT - try again shortly.")
        if zd_entry.get(ZD_INDIGO_DEVICE_ID) != target.id:
            raise HeadlessCreateError(f"Zigbee device '{zigbee_device_ieee}' is linked to Indigo device id "
                                      f"{zd_entry.get(ZD_INDIGO_DEVICE_ID)}, not {target.id}; refusing to change it.")

        try:
            ui_xml = self.devicesTypeDict[type_id]["ConfigUIRawXml"]
        except KeyError:
            raise HeadlessCreateError(f"No dialog definition found for device type '{type_id}'.")
        try:
            fields = parse_config_fields(ui_xml, self._hl_server_plugin_dir())
        except (OSError, ValueError, ET.ParseError) as err:
            raise HeadlessCreateError(f"Could not read the dialog definition for '{type_id}': {err}")
        overrides = validate_overrides(overrides_raw, fields)

        group_before = [int(i) for i in indigo.device.getGroupList(target.id)]

        # ---- B. run the dialog on a copy of the current props; nothing is written until the end ----
        recorder = FailureRecorder(self)
        saved = False
        try:
            with recorder:
                values, coerced = self._hl_run_reconfigure_dialog(target.id, type_id, current_props, fields, overrides)
                problems = check_postconditions(values, zigbee_device_ieee, coordinator_ieee)
                if problems:
                    raise HeadlessCreateError("Generated properties failed checks: " + "; ".join(problems))
                if recorder.failed:
                    raise HeadlessCreateError("The plugin reported errors while building the device settings: " + " | ".join(recorder.messages))

                changed, added_keys, removed_keys = diff_props(current_props, dict(values))
                result = {"ok": True, "dry_run": dry_run, "device_id": target.id, "device_name": target.name,
                          "changed": changed, "added_keys": added_keys, "removed_keys": removed_keys,
                          "coerced_menus": coerced}
                if dry_run:
                    return result

                # ---- C. save. From here on never delete or rename ----
                target.replacePluginPropsOnServer(values)
                saved = True
                self.closed_device_config_ui(values, False, type_id, target.id)
                if recorder.failed:
                    raise HeadlessCreateError("The plugin reported errors while closing the dialog: " + " | ".join(recorder.messages))

            if self.globals[ZD][coordinator_ieee][zigbee_device_ieee].get(ZD_INDIGO_DEVICE_ID) != target.id:
                raise HeadlessCreateError("the Zigbee device is no longer linked to this Indigo device")
            result["group_before"] = group_before
            result["group_after"] = [int(i) for i in indigo.device.getGroupList(target.id)]
            result["note"] = NOTE_RECONFIGURE
            return result
        except Exception as err:
            if not saved:
                raise
            self.logger.exception(err)
            return {"ok": False, "device_id": target.id,
                    "error": (f"The settings of Indigo device id {target.id} were ALREADY WRITTEN, but a later step failed ({err}). "
                              f"Check the device in Indigo.")}

    # ----------------------------- dialog run (C) -----------------------------

    def _hl_run_dialog(self, dev_id, type_id, coordinator_ieee, zigbee_device_ieee, fields, overrides, name_given):
        """Build the values dict exactly as the Mac client dialog would. Mutates nothing but the returned values
        (and, in the create path, nothing beyond what the plugin's own dialog functions do)."""
        # 1. dialog opens
        result = self.get_device_config_ui_values(indigo.Dict(), type_id, dev_id)
        if not (isinstance(result, tuple) and len(result) == 2 and result[0] is not None):
            raise HeadlessCreateError("get_device_config_ui_values did not return values.")
        values = result[0]
        if not isinstance(values, indigo.Dict):
            raise HeadlessCreateError("get_device_config_ui_values did not return an indigo.Dict.")

        # 2. defaults the client would apply to still-missing fields
        seed_defaults(values, fields)

        # 3. user picks coordinator, then device
        values["zigbee_coordinator_ieee"] = coordinator_ieee
        self.list_zigbee_coordinator_selected(values, type_id, dev_id)
        values["zigbee_device_ieee"] = zigbee_device_ieee
        if self.list_zigbee_device_selected(values, type_id, dev_id) is None:
            raise HeadlessCreateError("list_zigbee_device_selected failed (see plugin log).")

        # 4. dialog refresh
        refreshed = self.refresh_ui_callback_device(values, type_id, dev_id)
        if not (isinstance(refreshed, tuple) and refreshed[0] is not None):
            raise HeadlessCreateError("refresh_ui_callback_device failed (see plugin log).")
        values = refreshed[0]

        # 5. tick offered properties (pairing from the XML only). The refresh above does not read any usp checkbox,
        #    so no second refresh is needed.
        ticked = tick_properties(values, build_usp_property_map(fields))

        # 6. overrides
        for key, value in overrides.items():
            values[key] = value
        if name_given:
            values["UpdateDeviceName"] = False
            values["show_name_exists_warning"] = False

        # 7-8. menu coercion, validate
        values, coerced = self._hl_coerce_and_validate(values, fields, type_id, dev_id, overrides)
        return values, {"ticked": ticked, "coerced": coerced}

    def _hl_coerce_and_validate(self, values, fields, type_id, dev_id, overrides):
        """Dialog steps shared by create and reconfigure. Returns (validated values, coerced menu changes)."""
        # 7. menu coercion
        def get_option_ids(field):
            list_model = field["list"]
            if list_model["method"]:
                if list_model["class"] not in (None, "self"):
                    raise HeadlessCreateError(f"Menu '{field['id']}' uses list class '{list_model['class']}', which is not supported.")
                options = getattr(self, list_model["method"])(list_model["filter"] or "", values, type_id, dev_id)
                if options is None:
                    raise HeadlessCreateError(f"Option list '{list_model['method']}' for '{field['id']}' failed (see plugin log).")
                return [option[0] for option in options]
            return list_model["options"]

        coerced = normalise_usp_menus(values, fields, get_option_ids, override_keys=set(overrides))

        # 8. validate
        validated = self.validate_device_config_ui(values, type_id, dev_id)
        if not isinstance(validated, tuple) or validated[0] is not True:
            if isinstance(validated, tuple) and len(validated) == 3:
                detail = format_errors(validated[2])
            else:
                detail = "validation raised an error (see plugin log)"
            raise HeadlessCreateError(f"The plugin rejected the device settings: {detail}")
        return validated[1], coerced

    def _hl_run_reconfigure_dialog(self, dev_id, type_id, current_props, fields, overrides):
        """Build the values the Mac dialog would save when opened on an EXISTING device and pressed Save after the
        overrides were applied. Starts from a copy of the device's props; never calls tick_properties and never
        re-selects the coordinator or device (those are menu-change callbacks and would not fire on open).
        Returns (values, coerced menu changes). Writes nothing to Indigo."""
        # 1. dialog opens on a copy of the stored props
        seed = indigo.Dict()
        for key, value in current_props.items():
            seed[key] = value
        result = self.get_device_config_ui_values(seed, type_id, dev_id)
        if not (isinstance(result, tuple) and len(result) == 2 and result[0] is not None):
            raise HeadlessCreateError("get_device_config_ui_values did not return values.")
        values = result[0]
        if not isinstance(values, indigo.Dict):
            raise HeadlessCreateError("get_device_config_ui_values did not return an indigo.Dict.")

        # 2. defaults only for keys still missing (seed_defaults never overwrites)
        seed_defaults(values, fields)

        # 3. refresh. The plugin stores list_zigbee_device_selected=False after every save, so on open the refresh runs
        #    list_zigbee_device_selected itself (refreshes the zigbeeProperty* flags). Make that explicit.
        values["list_zigbee_device_selected"] = False
        refreshed = self.refresh_ui_callback_device(values, type_id, dev_id)
        if not (isinstance(refreshed, tuple) and refreshed[0] is not None):
            raise HeadlessCreateError("refresh_ui_callback_device failed (see plugin log).")
        values = refreshed[0]

        # 4. overrides: refuse to tick a property the device/type does not offer, then apply
        check_overrides_offered(overrides, build_usp_property_map(fields), values)
        for key, value in overrides.items():
            values[key] = value

        # 5. a reconfigure never renames
        values["UpdateDeviceName"] = False
        values["show_name_exists_warning"] = False

        # 6-7. menu coercion, validate
        values, coerced = self._hl_coerce_and_validate(values, fields, type_id, dev_id, overrides)
        return values, coerced

    # ----------------------------- dry run (I) -----------------------------

    def _hl_dry_run(self, compare_device_id, type_id, coordinator_ieee, zigbee_device_ieee, fields, overrides, name):
        compare_dev = self._hl_get_device(compare_device_id)
        if compare_dev.pluginId != self.pluginId or compare_dev.deviceTypeId != type_id:
            raise HeadlessCreateError(f"compare_device_id {compare_device_id} is not a '{type_id}' device of this plugin.")
        real_props = dict(compare_dev.pluginProps)
        if real_props.get("zigbee_device_ieee") != zigbee_device_ieee:
            raise HeadlessCreateError(f"compare_device_id {compare_device_id} is not the Indigo device for Zigbee device '{zigbee_device_ieee}'.")

        recorder = FailureRecorder(self)
        with recorder:
            values, info = self._hl_run_dialog(compare_device_id, type_id, coordinator_ieee, zigbee_device_ieee,
                                               fields, overrides, bool(name))
        if recorder.failed:
            raise HeadlessCreateError("The plugin reported errors while building the device: " + " | ".join(recorder.messages))

        result = {"ok": True, "dry_run": True, "compare_device_id": compare_device_id,
                  "ticked_properties": info["ticked"], "coerced_menus": info["coerced"],
                  "zigbee_properties": list(self.globals[ZD][coordinator_ieee][zigbee_device_ieee][ZD_PROPERTIES])}
        result.update(classify_diff(dict(values), real_props))
        return result

    # ----------------------------- small Indigo lookups -----------------------------

    @staticmethod
    def _hl_get_device(dev_id):
        try:
            return indigo.devices[dev_id]
        except KeyError:
            raise HeadlessCreateError(f"Indigo device id {dev_id} does not exist.")
        except Exception as err:  # lookup itself failed: not the same thing as "gone"
            raise HeadlessCreateError(f"Could not look up Indigo device id {dev_id}: {err}")

    def _hl_device_name_for_message(self, dev_id):
        try:
            return f"'{indigo.devices[dev_id].name}'"
        except Exception:  # noqa
            return "(name unavailable)"

    @staticmethod
    def _hl_check_device_folder(folder_id):
        try:
            indigo.devices.folders[folder_id]
        except KeyError:
            raise HeadlessCreateError(f"folder_id {folder_id} is not an existing device folder.")
        except Exception as err:
            raise HeadlessCreateError(f"Could not look up device folder {folder_id}: {err}")

    def _hl_delete_created(self, new_dev):
        try:
            indigo.device.delete(new_dev)
            return True, ""
        except Exception as err:  # noqa
            self.logger.exception(err)
            return False, str(err)
