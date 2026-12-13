import json
import logging
import sys
from pathlib import Path

import pytest

import plugin_headless_create as hc
from conftest import FakeIndigoDict, FakeIndigoList, SERVER_PLUGIN_DIR
from constants import MQTT_CONNECTED, ZC, ZC_TO_INDIGO_ID

indigo = sys.modules["indigo"]


def read(rel):
    return (SERVER_PLUGIN_DIR / rel).read_text(encoding="utf-8")


def fields_from(xml):
    return hc.parse_config_fields(xml)


def device_fields(type_id="dimmer"):
    """Dialog fields of a real device type, with its <Template> elements resolved from the real Templates/."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(read("devices.xml"))
    ui = [d for d in root.iter("Device") if d.get("id") == type_id][0].find("ConfigUI")
    return hc.parse_config_fields(ET.tostring(ui, encoding="unicode"), str(SERVER_PLUGIN_DIR))


# ---------------------------------------------------------------- XML-safe return values

def test_xml_key_that_is_a_numeric_string_raises():
    with pytest.raises(ValueError):
        hc.validate_xml_safe({"123": 1})


def test_xml_key_that_is_an_ieee_address_raises():
    with pytest.raises(ValueError):
        hc.validate_xml_safe({"0x00158d0001a2b3c4": "x"})


def test_xml_key_nested_inside_a_list_is_still_checked():
    with pytest.raises(ValueError):
        hc.validate_xml_safe({"devices": [{"ok": True}, {"9bad": 1}]})


def test_xml_key_with_space_or_xml_prefix_or_non_string_raises():
    for bad in ("has space", "xmlThing", 5):
        with pytest.raises(ValueError):
            hc.validate_xml_safe({bad: 1})


def test_unsupported_value_type_raises():
    with pytest.raises(ValueError):
        hc.validate_xml_safe({"a": object()})


def test_to_indigo_converts_nested_and_ids_live_in_values():
    out = hc.to_indigo({"ok": True, "devices": [{"ieee": "0x1", "properties": ["a"]}]})
    assert isinstance(out, FakeIndigoDict)
    assert isinstance(out["devices"], FakeIndigoList)
    assert isinstance(out["devices"][0], FakeIndigoDict)
    assert out["devices"][0]["ieee"] == "0x1"


def test_to_indigo_raises_before_building_anything_on_bad_key():
    with pytest.raises(ValueError):
        hc.to_indigo({"ok": True, "0xabc": 1})


# ---------------------------------------------------------------- defaults parser

def test_defaults_checkbox_without_default_is_false_textfield_is_empty_menu_unset():
    fields = fields_from('<ConfigUI><Field id="c" type="checkbox"/><Field id="t" type="textfield"/>'
                         '<Field id="m" type="menu"><List><Option value="1">x</Option></List></Field></ConfigUI>')
    values = FakeIndigoDict()
    hc.seed_defaults(values, fields)
    assert values["c"] is False
    assert values["t"] == ""
    assert "m" not in values  # menu with no default must stay unset (client leaves it empty)


def test_defaults_reads_both_defaultValue_and_default_attributes():
    fields = fields_from('<ConfigUI><Field id="a" type="menu" default="-FIRST-"/><Field id="b" type="textfield" defaultValue="7"/>'
                         '<Field id="c" type="checkbox" defaultValue="True"/><Field id="d" type="checkbox" default="true"/></ConfigUI>')
    values = FakeIndigoDict()
    hc.seed_defaults(values, fields)
    assert values["a"] == "-FIRST-" and values["b"] == "7"
    assert values["c"] is True and values["d"] is True


def test_defaults_skip_label_separator_button():
    fields = fields_from('<ConfigUI><Field id="l" type="label" defaultValue="x"/><Field id="s" type="separator"/>'
                         '<Field id="b" type="button" defaultValue="y"/></ConfigUI>')
    values = FakeIndigoDict()
    assert hc.seed_defaults(values, fields) == []
    assert values == {}


def test_defaults_never_overwrite_a_value_already_set():
    fields = fields_from('<ConfigUI><Field id="t" type="textfield" defaultValue="x"/></ConfigUI>')
    values = FakeIndigoDict(t="already")
    hc.seed_defaults(values, fields)
    assert values["t"] == "already"


def test_unresolved_template_without_directory_raises_rather_than_returning_no_fields():
    with pytest.raises(ValueError):
        hc.parse_config_fields('<ConfigUI><Template file="Templates/template_zigbee.xml"/></ConfigUI>')


def test_real_dimmer_dialog_resolves_templates_and_seeds_hidden_flags():
    fields = device_fields("dimmer")
    values = FakeIndigoDict()
    hc.seed_defaults(values, fields)
    for key in ("name_exists", "show_name_exists_warning", "UpdateDeviceName", "zigbeePropertiesInitialised"):
        assert values[key] is False  # refresh_ui_callback_device indexes these directly
    assert values["SupportsOnState"] is True


# ---------------------------------------------------------------- usp <-> zigbeeProperty pairing

def test_usp_map_from_real_template_has_color_irregular_pair():
    mapping = hc.build_usp_property_map(device_fields("dimmer"))
    assert mapping["uspColorRGB"] == "zigbeePropertyColor"
    assert mapping["uspOnOff"] == "zigbeePropertyOnOff"


def test_usp_map_has_nothing_for_properties_without_a_usp_checkbox():
    mapping = hc.build_usp_property_map(device_fields("dimmer"))
    bound = set(mapping.values())
    for orphan in ("zigbeePropertyBattery", "zigbeePropertyColorName", "zigbeePropertyRefresh",
                   "zigbeePropertyBrightnessL4", "zigbeePropertyBrightnessL5", "zigbeePropertyDim"):
        assert orphan not in bound
    assert "uspBattery" not in mapping and "uspColor" not in mapping


def test_usp_map_ignores_hidden_enabled_helper_checkbox():
    assert "uspPowerIndigoEnabled" not in hc.build_usp_property_map(device_fields("dimmer"))


def test_tick_only_where_the_zigbee_property_is_true():
    mapping = {"uspColorRGB": "zigbeePropertyColor", "uspOnOff": "zigbeePropertyOnOff"}
    values = FakeIndigoDict(zigbeePropertyColor=True, zigbeePropertyOnOff=False, uspColorRGB=False, uspOnOff=False)
    assert hc.tick_properties(values, mapping) == ["uspColorRGB"]
    assert values["uspColorRGB"] is True and values["uspOnOff"] is False


def test_tick_does_not_treat_the_string_false_as_true():
    values = FakeIndigoDict(zigbeePropertyOnOff="false")
    assert hc.tick_properties(values, {"uspOnOff": "zigbeePropertyOnOff"}) == []


# ---------------------------------------------------------------- menu coercion

MENU_XML = ('<ConfigUI>'
            '<Field id="uspStateL2Indigo" type="menu" defaultValue="0"><List class="self" filter="f2" method="opts"/></Field>'
            '<Field id="uspOnOffIndigo" type="menu" defaultValue="0"><List class="self" filter="f0" method="opts"/></Field>'
            '<Field id="uspRotationVariableId" type="menu" defaultValue="0"><List class="self" method="list_rotation_variables"/></Field>'
            '<Field id="uspEnergyDecimalPlaces" type="menu" defaultValue="0"><List><Option value="0">a</Option></List></Field>'
            '</ConfigUI>')


def _binding_xml(field_id, binding_id=None, binding_value="true", method="opts"):
    binding = f' visibleBindingId="{binding_id}" visibleBindingValue="{binding_value}"' if binding_id else ""
    return (f'<ConfigUI><Field id="{field_id}" type="menu" defaultValue="0"{binding}>'
            f'<List class="self" method="{method}"/></Field></ConfigUI>')


def test_visible_single_option_usp_indigo_menu_gets_that_option_and_valid_value_is_left():
    fields = fields_from(MENU_XML)
    values = FakeIndigoDict(uspStateL2Indigo="0", uspOnOffIndigo="1", uspRotationVariableId="42")
    offered = {"f2": ["2"], "f0": ["0", "1"], None: ["42"]}
    changes = hc.normalise_usp_menus(values, fields, lambda f: offered[f["list"]["filter"]])
    assert values["uspStateL2Indigo"] == "2"
    assert values["uspOnOffIndigo"] == "1"
    assert changes == [{"key": "uspStateL2Indigo", "from": "0", "to": "2"}]


def test_static_option_menu_is_never_asked_about_or_touched():
    fields = fields_from(MENU_XML)
    asked = []

    def fatal_if_static(field):
        asked.append(field["id"])
        if field["id"] == "uspEnergyDecimalPlaces":
            raise AssertionError("touched a static-options menu")
        return ["0"]

    values = FakeIndigoDict(uspStateL2Indigo="0", uspOnOffIndigo="0", uspRotationVariableId="0", uspEnergyDecimalPlaces="9")
    hc.normalise_usp_menus(values, fields, fatal_if_static)
    assert values["uspEnergyDecimalPlaces"] == "9"
    assert "uspEnergyDecimalPlaces" not in asked


def test_non_usp_menu_is_never_asked_about():
    fields = fields_from(_binding_xml("somethingElseIndigo"))
    values = FakeIndigoDict(somethingElseIndigo="7")

    def fatal(field):
        raise AssertionError("asked about a non-usp field")

    assert hc.normalise_usp_menus(values, fields, fatal) == []
    assert values["somethingElseIndigo"] == "7"


def test_hidden_menu_with_unoffered_value_becomes_empty_string():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2Indigo="0", uspStateL2=False)
    changes = hc.normalise_usp_menus(values, fields, lambda f: ["2"])
    assert values["uspStateL2Indigo"] == ""
    assert changes == [{"key": "uspStateL2Indigo", "from": "0", "to": ""}]


def test_hidden_menu_with_offered_value_is_untouched():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2Indigo="1", uspStateL2=False)
    assert hc.normalise_usp_menus(values, fields, lambda f: ["1", "2"]) == []
    assert values["uspStateL2Indigo"] == "1"


def test_visible_rotation_variable_with_unoffered_value_is_untouched():
    fields = fields_from(_binding_xml("uspRotationVariableId", method="list_rotation_variables"))
    values = FakeIndigoDict(uspRotationVariableId="0")
    assert hc.normalise_usp_menus(values, fields, lambda f: ["42"]) == []
    assert values["uspRotationVariableId"] == "0"


def _fatal(field):
    raise AssertionError("get_option_ids called")


def test_seed_defaults_skips_deferred_menu_but_seeds_static_and_unbound_dynamic_menus():
    fields = fields_from('<ConfigUI>'
                         '<Field id="uspA" type="menu" defaultValue="0" visibleBindingId="x" visibleBindingValue="true"><List class="self" method="opts"/></Field>'
                         '<Field id="uspB" type="menu" defaultValue="0" visibleBindingId="x" visibleBindingValue="true"><List><Option value="0">a</Option></List></Field>'
                         '<Field id="uspC" type="menu" defaultValue="0"><List class="self" method="opts"/></Field>'
                         '</ConfigUI>')
    values = FakeIndigoDict()
    seeded = hc.seed_defaults(values, fields)
    assert "uspA" not in values
    assert values["uspB"] == "0" and values["uspC"] == "0"
    assert seeded == ["uspB", "uspC"]


def test_hidden_unset_dynamic_menu_becomes_empty_without_asking():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2=False)
    changes = hc.normalise_usp_menus(values, fields, _fatal)
    assert "uspStateL2Indigo" in values and values["uspStateL2Indigo"] == ""
    assert changes == [{"key": "uspStateL2Indigo", "from": "", "to": ""}]


def test_hidden_empty_string_stays_empty_without_asking_or_change():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2Indigo="", uspStateL2=False)
    assert hc.normalise_usp_menus(values, fields, _fatal) == []
    assert values["uspStateL2Indigo"] == ""


def test_hidden_menu_the_plugin_set_to_an_offered_value_is_untouched():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2Indigo="1", uspStateL2=False)
    assert hc.normalise_usp_menus(values, fields, lambda f: ["1", "2"]) == []
    assert values["uspStateL2Indigo"] == "1"


def test_visible_unset_menu_gets_xml_default_when_offered():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2=True)
    changes = hc.normalise_usp_menus(values, fields, lambda f: ["2", "0"])
    assert values["uspStateL2Indigo"] == "0"
    assert changes == [{"key": "uspStateL2Indigo", "from": "", "to": "0"}]


def test_visible_unset_indigo_menu_with_default_not_offered_gets_first_option():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2=True, uspStateL2Indigo="")
    hc.normalise_usp_menus(values, fields, lambda f: ["2", "3"])
    assert values["uspStateL2Indigo"] == "2"


def test_visible_unset_non_indigo_menu_default_offered_as_int_ids_gets_string_default():
    fields = fields_from(_binding_xml("uspRotationVariableId", "uspRotation", method="list_rotation_variables"))
    values = FakeIndigoDict(uspRotation=True)
    hc.normalise_usp_menus(values, fields, lambda f: [0, 42])
    assert values["uspRotationVariableId"] == "0"


def test_visible_unset_non_indigo_menu_default_not_offered_becomes_empty():
    fields = fields_from(_binding_xml("uspRotationVariableId", "uspRotation", method="list_rotation_variables"))
    values = FakeIndigoDict(uspRotation=True)
    hc.normalise_usp_menus(values, fields, lambda f: ["42"])
    assert values["uspRotationVariableId"] == ""


def test_hidden_set_but_overridden_unoffered_value_raises():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2Indigo="1", uspStateL2=False)
    with pytest.raises(hc.HeadlessCreateError):
        hc.normalise_usp_menus(values, fields, lambda f: ["2"], override_keys={"uspStateL2Indigo"})


def test_static_option_menu_with_binding_is_untouched_and_never_asked():
    xml = ('<ConfigUI><Field id="uspEnergyDecimalPlaces" type="menu" defaultValue="0" visibleBindingId="x" '
           'visibleBindingValue="true"><List><Option value="0">a</Option></List></Field></ConfigUI>')
    values = FakeIndigoDict(uspEnergyDecimalPlaces="0", x=False)
    assert hc.normalise_usp_menus(values, fields_from(xml), _fatal) == []
    assert values["uspEnergyDecimalPlaces"] == "0"


def test_hidden_rotation_variable_with_unoffered_value_becomes_empty_string():
    fields = fields_from(_binding_xml("uspRotationVariableId", "uspRotation", method="list_rotation_variables"))
    values = FakeIndigoDict(uspRotationVariableId="0", uspRotation=False)
    hc.normalise_usp_menus(values, fields, lambda f: ["42"])
    assert values["uspRotationVariableId"] == ""


@pytest.mark.parametrize("binding", [None, "uspStateL2"])
def test_conflicting_override_raises_whether_visible_or_hidden(binding):
    fields = fields_from(_binding_xml("uspStateL2Indigo", binding))
    values = FakeIndigoDict(uspStateL2Indigo="1", uspStateL2=False)
    with pytest.raises(hc.HeadlessCreateError) as err:
        hc.normalise_usp_menus(values, fields, lambda f: ["2"], override_keys={"uspStateL2Indigo"})
    assert "['2']" in str(err.value)
    assert values["uspStateL2Indigo"] == "1"  # not silently changed


@pytest.mark.parametrize("bound", [True, "true", "True"])
def test_binding_value_true_in_any_spelling_counts_as_visible(bound):
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2Indigo="0", uspStateL2=bound)
    hc.normalise_usp_menus(values, fields, lambda f: ["2"])
    assert values["uspStateL2Indigo"] == "2"


def test_missing_binding_key_counts_as_hidden():
    fields = fields_from(_binding_xml("uspStateL2Indigo", "uspStateL2"))
    values = FakeIndigoDict(uspStateL2Indigo="0")
    hc.normalise_usp_menus(values, fields, lambda f: ["2"])
    assert values["uspStateL2Indigo"] == ""


def test_normalise_with_no_offered_options_is_an_error_not_a_skip():
    fields = fields_from(MENU_XML)
    with pytest.raises(hc.HeadlessCreateError):
        hc.normalise_usp_menus(FakeIndigoDict(uspStateL2Indigo="0"), fields, lambda f: [])


def test_normalise_missing_value_on_visible_indigo_menu_gets_first_option():
    fields = fields_from(_binding_xml("uspStateL2Indigo"))
    values = FakeIndigoDict()
    hc.normalise_usp_menus(values, fields, lambda f: ["1", "2"])
    assert values["uspStateL2Indigo"] == "1"


# ---------------------------------------------------------------- overrides

def test_override_key_that_is_not_a_usp_field_is_refused():
    with pytest.raises(hc.HeadlessCreateError):
        hc.validate_overrides({"zigbee_device_ieee": "x"}, device_fields("dimmer"))
    with pytest.raises(hc.HeadlessCreateError):
        hc.validate_overrides({"zigbeePropertyOnOff": True}, device_fields("dimmer"))


def test_override_checkbox_must_be_a_real_bool():
    fields = device_fields("dimmer")
    assert hc.validate_overrides({"uspColorRGB": True}, fields) == {"uspColorRGB": True}
    with pytest.raises(hc.HeadlessCreateError):
        hc.validate_overrides({"uspColorRGB": "yes"}, fields)


def test_override_indigo_menu_must_be_0_to_3():
    fields = device_fields("dimmer")
    assert hc.validate_overrides({"uspOnOffIndigo": 1}, fields) == {"uspOnOffIndigo": "1"}
    with pytest.raises(hc.HeadlessCreateError):
        hc.validate_overrides({"uspOnOffIndigo": "7"}, fields)


def test_overrides_param_malformed_json_and_non_object_raise():
    with pytest.raises(hc.HeadlessCreateError):
        hc.parse_overrides_param("{not json")
    with pytest.raises(hc.HeadlessCreateError):
        hc.parse_overrides_param("[1, 2]")
    assert hc.parse_overrides_param(json.dumps({"uspOnOff": True})) == {"uspOnOff": True}
    assert hc.parse_overrides_param(None) == {}


# ---------------------------------------------------------------- creatable types

def test_real_devices_xml_excludes_secondaries_and_commented_out_thermostat():
    xml_creatable = hc.parse_devices_xml_creatable(read("devices.xml"))
    assert "dimmer" in xml_creatable
    assert "voltageSensorSecondary" not in xml_creatable
    assert "thermostat" not in xml_creatable  # commented out in devices.xml


def test_creatable_requires_all_four_conditions():
    primary = {"dimmer": ["state"], "outlet": ["onoff"], "thermostat": ["temperature"], "zigbeeGroupDimmer": ["x"]}
    result = hc.compute_creatable_types(primary, {"dimmer", "outlet", "zigbeeGroupDimmer"},
                                        {"dimmer", "zigbeeGroupDimmer"})
    assert result == ["dimmer"]  # outlet: not in devices.xml; thermostat: no type; group: excluded type


def test_every_real_primary_type_but_thermostat_is_creatable():
    from constants import ZD_PRIMARY_INDIGO_DEVICE_TYPES_AND_ZIGBEE_PROPERTIES as primary
    xml_creatable = hc.parse_devices_xml_creatable(read("devices.xml"))
    result = hc.compute_creatable_types(primary, set(xml_creatable), xml_creatable)
    assert set(primary) - set(result) == {"thermostat"}


def test_suggested_types_only_from_offered_properties():
    primary = {"dimmer": ["state"], "outlet": ["onoff"], "contactSensor": ["contact"]}
    assert hc.suggest_types(["onoff"], primary, ["dimmer", "outlet", "contactSensor"]) == ["outlet"]
    assert hc.suggest_types([], primary, ["dimmer"]) == []
    assert hc.suggest_types(["contact"], primary, ["dimmer"]) == []  # not creatable -> not suggested


# ---------------------------------------------------------------- coordinator

def _globals(connected, with_coord=True):
    g = {ZC_TO_INDIGO_ID: {}, ZC: {}}
    if with_coord:
        g[ZC_TO_INDIGO_ID]["0xCOORD"] = 11
        g[ZC][11] = {MQTT_CONNECTED: connected}
    return g


def test_no_coordinator_is_an_error_not_an_empty_list():
    ieee, err = hc.resolve_coordinator(_globals(True, with_coord=False), None)
    assert ieee is None and "No Zigbee Coordinator" in err


def test_disconnected_coordinator_is_an_error():
    ieee, err = hc.resolve_coordinator(_globals(False), None)
    assert ieee is None and "not connected" in err


def test_coordinator_state_missing_key_counts_as_disconnected():
    g = _globals(True)
    g[ZC][11] = {}
    assert hc.resolve_coordinator(g, "0xCOORD")[0] is None


def test_single_coordinator_is_defaulted_several_need_a_choice():
    assert hc.resolve_coordinator(_globals(True), None) == ("0xCOORD", None)
    g = _globals(True)
    g[ZC_TO_INDIGO_ID]["0xTWO"] = 12
    g[ZC][12] = {MQTT_CONNECTED: True}
    ieee, err = hc.resolve_coordinator(g, None)
    assert ieee is None and "coordinator_ieee" in err
    assert hc.resolve_coordinator(g, "0xTWO") == ("0xTWO", None)
    assert hc.resolve_coordinator(g, "0xNOPE")[0] is None


# ---------------------------------------------------------------- postconditions

def good_values():
    return FakeIndigoDict(zigbeePropertiesInitialised=True, address="0x1", zigbee_device_ieee="0x1",
                          zigbee_coordinator_ieee="0xC", primaryIndigoDevice=True)


def test_postconditions_pass_for_good_values():
    assert hc.check_postconditions(good_values(), "0x1", "0xC") == []


@pytest.mark.parametrize("key,bad", [("zigbeePropertiesInitialised", False), ("address", ""), ("address", "0x9"),
                                     ("zigbee_device_ieee", "-SELECT-"), ("zigbee_coordinator_ieee", "-SELECT-"),
                                     ("primaryIndigoDevice", "")])
def test_postconditions_catch_each_problem(key, bad):
    values = good_values()
    values[key] = bad
    assert hc.check_postconditions(values, "0x1", "0xC")


# ---------------------------------------------------------------- failure recorder

class FakePlugin:
    def __init__(self):
        self.logger = logging.getLogger(hc.LOGGER_NAME)
        self.original_calls = []

    def exception_handler(self, message, log_failing_statement):
        self.original_calls.append(message)
        self.logger.error(f"'{message}' in module x")  # the real one logs through the logger too

    def swallowing_function(self):
        try:
            raise RuntimeError("boom")
        except Exception as err:
            self.exception_handler(err, True)
        return "looked fine"


def test_recorder_catches_swallowed_exception_handler_call_and_restores_original():
    plugin = FakePlugin()
    handler_count = len(logging.getLogger(hc.LOGGER_NAME).handlers)
    with hc.FailureRecorder(plugin) as rec:
        assert plugin.swallowing_function() == "looked fine"
    assert rec.failed
    assert any("boom" in m for m in rec.messages)
    assert [str(c) for c in plugin.original_calls] == ["boom"]  # original still ran
    assert "exception_handler" not in vars(plugin)  # instance patch removed, class method back
    assert len(logging.getLogger(hc.LOGGER_NAME).handlers) == handler_count


def test_recorder_catches_a_plain_logger_error_without_exception_handler():
    plugin = FakePlugin()
    with hc.FailureRecorder(plugin) as rec:
        plugin.logger.error("validation exploded quietly")
    assert any("validation exploded quietly" in m for m in rec.messages)


def test_recorder_ignores_warnings_and_other_threads():
    import threading
    plugin = FakePlugin()
    with hc.FailureRecorder(plugin) as rec:
        plugin.logger.warning("just a warning")
        t = threading.Thread(target=lambda: plugin.logger.error("from the mqtt thread"))
        t.start()
        t.join()
    assert not rec.failed


def test_recorder_restores_even_when_the_body_raises_and_keeps_an_instance_override():
    plugin = FakePlugin()
    sentinel = lambda m, f: None  # noqa
    plugin.exception_handler = sentinel
    with pytest.raises(KeyError):
        with hc.FailureRecorder(plugin):
            raise KeyError("x")
    assert plugin.exception_handler is sentinel


# ---------------------------------------------------------------- diff

def test_diff_buckets_keys_correctly():
    result = hc.classify_diff({"a": "1", "b": "x", "gen": 1}, {"a": "1", "b": "y", "real": 2})
    assert result["different"] == [{"key": "b", "generated": "x", "real": "y"}]
    assert result["only_generated"] == ["gen"]
    assert result["only_real"] == ["real"]


def test_diff_treats_boolish_values_as_equal():
    result = hc.classify_diff({"k": True, "j": False, "n": 1}, {"k": "true", "j": "False", "n": "1"})
    assert result["different"] == []


def test_diff_true_is_not_equal_to_false_string():
    assert hc.classify_diff({"k": True}, {"k": "false"})["different"]


def test_diff_never_includes_secret_values():
    result = hc.classify_diff({"mqtt_password": "s3cret", "mqtt_username": "bob", "mqtt_password_encryption_key": "kkk"},
                              {"mqtt_password": "other", "mqtt_username": "alice", "mqtt_password_encryption_key": "zzz"})
    dumped = json.dumps(result)
    for secret in ("s3cret", "bob", "kkk", "other", "alice", "zzz"):
        assert secret not in dumped
    assert len(result["different"]) == 3


def test_gated_different_subset():
    generated = {"address": "a", "primaryIndigoDevice": True, "SupportsColor": True, "uspOnOff": True,
                 "zigbee_device_ieee": "x", "zigbee_coordinator_ieee": "c", "refreshCallbackMethod": "m", "indigo_derived_device_name": "n"}
    real = {k: ("different" if not isinstance(v, bool) else (not v)) for k, v in generated.items()}
    result = hc.classify_diff(generated, real)
    gated = {d["key"] for d in result["gated_different"]}
    assert gated == {"address", "primaryIndigoDevice", "SupportsColor", "uspOnOff", "zigbee_device_ieee", "zigbee_coordinator_ieee"}
    assert {d["key"] for d in result["different"]} - gated == {"refreshCallbackMethod", "indigo_derived_device_name"}


# ---------------------------------------------------------------- param parsing

def test_bool_and_int_params_reject_junk_instead_of_defaulting():
    assert hc.parse_bool_param("true", "dry_run") is True
    assert hc.parse_bool_param(None, "dry_run") is False
    with pytest.raises(hc.HeadlessCreateError):
        hc.parse_bool_param("maybe", "dry_run")
    assert hc.parse_int_param("12", "x") == 12
    assert hc.parse_int_param("", "x") is None
    with pytest.raises(hc.HeadlessCreateError):
        hc.parse_int_param("abc", "x")


# ---------------------------------------------------------------- mixin glue (no live Indigo)

def test_mixin_registered_hidden_action_callbacks_exist_and_actions_are_hidden():
    import xml.etree.ElementTree as ET
    root = ET.fromstring(read("Actions.xml"))
    wanted = {"listUnallocatedZigbeeDevices": "list_unallocated_zigbee_devices", "createIndigoDevice": "create_indigo_device",
              "reconfigureIndigoDevice": "reconfigure_indigo_device"}
    found = {a.get("id"): a for a in root.iter("Action")}
    for action_id, callback in wanted.items():
        assert found[action_id].get("uiPath") == "hidden"
        assert found[action_id].find("CallbackMethod").text == callback
        assert callable(getattr(hc.HeadlessCreateMixin, callback))


def test_plugin_py_imports_and_lists_the_mixin():
    text = read("plugin.py")
    assert "from plugin_headless_create import HeadlessCreateMixin" in text
    assert "             HeadlessCreateMixin,\n" in text


# ---------------------------------------------------------------- reconfigure: diff

def test_diff_reports_a_real_change_and_ignores_boolish_noise():
    current = {"uspHumidity": True, "uspHumidityIndigo": "1", "a": 1}
    new = {"uspHumidity": "True", "uspHumidityIndigo": "2", "a": "1"}
    changed, added, removed = hc.diff_props(current, new)
    assert changed == [{"key": "uspHumidityIndigo", "from": "1", "to": "2"}]
    assert added == [] and removed == []


def test_diff_true_to_false_is_a_change_not_noise():
    changed, _, _ = hc.diff_props({"uspPower": True}, {"uspPower": False})
    assert changed == [{"key": "uspPower", "from": "True", "to": "False"}]


def test_diff_added_and_removed_keys_are_sorted_lists_and_not_in_changed():
    changed, added, removed = hc.diff_props({"x": "1", "gone_b": 1, "gone_a": 2}, {"x": "1", "new_b": 1, "new_a": 2})
    assert changed == [] and added == ["new_a", "new_b"] and removed == ["gone_a", "gone_b"]


def test_diff_secret_change_is_reported_but_masked():
    changed, _, _ = hc.diff_props({"mqtt_password": "old-secret"}, {"mqtt_password": "new-secret"})
    assert changed == [{"key": "mqtt_password", "from": "<masked>", "to": "<masked>"}]
    assert "secret" not in str(changed)


def test_diff_no_changes_means_identical_after_normalisation_only():
    same = {"a": "x", "b": False}
    assert hc.diff_props(dict(same), dict(same)) == ([], [], [])
    assert hc.diff_props({"a": "x"}, {"a": "y"})[0]  # a different value must never report "no changes"


def test_diff_result_is_xml_safe():
    changed, added, removed = hc.diff_props({"a": 1}, {"a": 2, "properties_0x1_hidden": True})
    hc.validate_xml_safe({"changed": changed, "added_keys": added, "removed_keys": removed})  # key names are values only


# ---------------------------------------------------------------- reconfigure: override ticks an unoffered property

USP_MAP = {"uspPower": "zigbeePropertyPower", "uspEnergy": "zigbeePropertyEnergy"}


def test_ticking_a_property_the_type_does_not_offer_is_refused_naming_it():
    with pytest.raises(hc.HeadlessCreateError, match="zigbeePropertyPower"):
        hc.check_overrides_offered({"uspPower": True}, USP_MAP, {"zigbeePropertyPower": False})


def test_missing_or_non_true_flag_counts_as_not_offered():
    for values in ({}, {"zigbeePropertyPower": "True"}, {"zigbeePropertyPower": None}):
        with pytest.raises(hc.HeadlessCreateError):
            hc.check_overrides_offered({"uspPower": True}, USP_MAP, values)


def test_offered_property_unticking_and_unpaired_overrides_pass():
    hc.check_overrides_offered({"uspPower": True}, USP_MAP, {"zigbeePropertyPower": True})
    hc.check_overrides_offered({"uspPower": False, "uspEnergy": False}, USP_MAP, {})  # unticking is always allowed
    hc.check_overrides_offered({"uspHumidityIndigo": "2", "uspNoPairing": True}, USP_MAP, {})


def test_override_check_uses_pairing_from_real_dimmer_dialog():
    usp_map = hc.build_usp_property_map(device_fields("dimmer"))
    assert usp_map.get("uspPower") == "zigbeePropertyPower"
    with pytest.raises(hc.HeadlessCreateError, match="zigbeePropertyPower"):
        hc.check_overrides_offered({"uspPower": True}, usp_map, {"zigbeePropertyPower": False})


# ---------------------------------------------------------------- reconfigure: target checks

def test_target_ieees_returned_for_a_saved_primary_device():
    props = {"zigbee_coordinator_ieee": "0xC", "zigbee_device_ieee": "0x1", "zigbeePropertiesInitialised": True}
    assert hc.reconfigure_target_ieees(props) == ("0xC", "0x1")


@pytest.mark.parametrize("props", [
    {}, {"zigbee_coordinator_ieee": "0xC"}, {"zigbee_device_ieee": "0x1"},
    {"zigbee_coordinator_ieee": "-SELECT-", "zigbee_device_ieee": "0x1", "zigbeePropertiesInitialised": True},
    {"zigbee_coordinator_ieee": "0xC", "zigbee_device_ieee": "-NONE-", "zigbeePropertiesInitialised": True},
    {"zigbee_coordinator_ieee": "0xC", "zigbee_device_ieee": "0x1"},
    {"zigbee_coordinator_ieee": "0xC", "zigbee_device_ieee": "0x1", "zigbeePropertiesInitialised": False},
])
def test_target_ieees_refuses_unlinked_or_never_saved_devices(props):
    with pytest.raises(hc.HeadlessCreateError):
        hc.reconfigure_target_ieees(props)


def test_zd_entry_ready_needs_all_three_keys():
    from constants import ZD_DEFINITION, ZD_FRIENDLY_NAME, ZD_PROPERTIES
    full = {ZD_PROPERTIES: [], ZD_FRIENDLY_NAME: "n", ZD_DEFINITION: {}}
    assert hc.zd_entry_is_ready(full)
    assert not hc.zd_entry_is_ready(None)
    for missing in (ZD_PROPERTIES, ZD_FRIENDLY_NAME, ZD_DEFINITION):
        assert not hc.zd_entry_is_ready({k: v for k, v in full.items() if k != missing})


# ---------------------------------------------------------------- reconfigure: flow with fakes

DIALOG_XML = """<ConfigUI>
  <Field id="uspPower" type="checkbox" defaultValue="false" visibleBindingId="zigbeePropertyPower" visibleBindingValue="true"/>
  <Field id="UpdateDeviceName" type="checkbox" defaultValue="false"/>
</ConfigUI>"""


class FakeDev:
    def __init__(self, props, plugin_id="p", type_id="dimmer", dev_id=5):
        self.id, self.name, self.pluginId, self.deviceTypeId = dev_id, "Lamp", plugin_id, type_id
        self.pluginProps = FakeIndigoDict(props)
        self.writes = []

    def replacePluginPropsOnServer(self, values):
        self.writes.append(dict(values))
        raise AssertionError("must not write")


class FakeReconfigPlugin(hc.HeadlessCreateMixin):
    pluginId = "p"
    pluginFolderPath = "/nonexistent"

    def __init__(self, flags, zd_link=5):
        from constants import ZD, ZD_DEFINITION, ZD_FRIENDLY_NAME, ZD_INDIGO_DEVICE_ID, ZD_PROPERTIES
        self.logger = logging.getLogger(hc.LOGGER_NAME)
        self.globals = {ZC_TO_INDIGO_ID: {"0xC": 11}, ZC: {11: {MQTT_CONNECTED: True}},
                        ZD: {"0xC": {"0x1": {ZD_PROPERTIES: ["power"], ZD_FRIENDLY_NAME: "n", ZD_DEFINITION: {},
                                             ZD_INDIGO_DEVICE_ID: zd_link}}}}
        self.devicesTypeDict = {"dimmer": {"ConfigUIRawXml": DIALOG_XML}}
        self._hl_creatable_cache = ["dimmer", "outlet"]
        self.flags = flags
        self.closed_calls = []

    def exception_handler(self, message, log_failing_statement=False):
        self.logger.error(str(message))

    def get_device_config_ui_values(self, props, type_id, dev_id):
        return props, FakeIndigoDict()

    def refresh_ui_callback_device(self, values, type_id="", dev_id=None):
        values.update(self.flags)
        values["UpdateDeviceName"] = True  # the real refresh does this for a "new device ..." name
        return values, FakeIndigoDict()

    def validate_device_config_ui(self, values, type_id, dev_id):
        values["zigbeePropertiesInitialised"] = True
        return True, values

    def closed_device_config_ui(self, values, cancelled, type_id, dev_id):
        self.closed_calls.append(dev_id)


GOOD_PROPS = {"zigbee_coordinator_ieee": "0xC", "zigbee_device_ieee": "0x1", "zigbeePropertiesInitialised": True,
              "address": "0x1", "primaryIndigoDevice": True, "uspPower": False, "UpdateDeviceName": False}


@pytest.fixture
def fake_server(monkeypatch):
    devices = {}
    monkeypatch.setattr(indigo, "devices", devices, raising=False)
    monkeypatch.setattr(indigo, "device", type("D", (), {"getGroupList": staticmethod(lambda i: [i])}), raising=False)
    return devices


def test_dry_run_reports_change_never_renames_and_never_writes(fake_server):
    dev = FakeDev(GOOD_PROPS)  # replacePluginPropsOnServer raises if touched
    fake_server[5] = dev
    plugin = FakeReconfigPlugin({"zigbeePropertyPower": True})
    result = plugin._hl_reconfigure({"device_id": "5", "overrides": '{"uspPower": true}', "dry_run": "true"})
    assert result["ok"] and result["dry_run"] is True and result["device_id"] == 5
    assert {"key": "uspPower", "from": "False", "to": "True"} in result["changed"]
    assert not any(c["key"] == "UpdateDeviceName" for c in result["changed"])  # forced False: a reconfigure never renames
    assert dev.writes == [] and plugin.closed_calls == []


def test_ticking_unoffered_property_is_refused_before_anything_is_written(fake_server):
    fake_server[5] = FakeDev(GOOD_PROPS)
    plugin = FakeReconfigPlugin({"zigbeePropertyPower": False})
    with pytest.raises(hc.HeadlessCreateError, match="zigbeePropertyPower"):
        plugin._hl_reconfigure({"device_id": "5", "overrides": '{"uspPower": true}'})
    assert plugin.closed_calls == []


def test_empty_overrides_only_allowed_for_dry_run(fake_server):
    fake_server[5] = FakeDev(GOOD_PROPS)
    plugin = FakeReconfigPlugin({"zigbeePropertyPower": True})
    with pytest.raises(hc.HeadlessCreateError, match="non-empty"):
        plugin._hl_reconfigure({"device_id": "5", "overrides": "{}"})
    assert plugin._hl_reconfigure({"device_id": "5", "dry_run": "true"})["changed"] == []


def test_real_write_saves_then_closes_and_reports_groups(fake_server):
    dev = FakeDev(GOOD_PROPS)
    saved = []
    dev.replacePluginPropsOnServer = lambda values: saved.append(dict(values))
    fake_server[5] = dev
    plugin = FakeReconfigPlugin({"zigbeePropertyPower": True})
    result = plugin._hl_reconfigure({"device_id": "5", "overrides": '{"uspPower": true}'})
    assert result["ok"] and result["dry_run"] is False and result["group_before"] == [5] and result["group_after"] == [5]
    assert saved and saved[0]["uspPower"] is True and saved[0]["UpdateDeviceName"] is False
    assert plugin.closed_calls == [5] and "note" in result


def test_failure_after_write_says_props_were_already_written(fake_server):
    dev = FakeDev(GOOD_PROPS)
    dev.replacePluginPropsOnServer = lambda values: None
    fake_server[5] = dev
    plugin = FakeReconfigPlugin({"zigbeePropertyPower": True})

    def boom(*args):
        raise RuntimeError("close exploded")
    plugin.closed_device_config_ui = boom
    result = plugin._hl_reconfigure({"device_id": "5", "overrides": '{"uspPower": true}'})
    assert result["ok"] is False and "ALREADY WRITTEN" in result["error"]


@pytest.mark.parametrize("dev_kwargs,props_patch,link,match", [
    ({"plugin_id": "other"}, {}, 5, "does not belong"),
    ({"type_id": "zigbeeCoordinator"}, {}, 5, "cannot be reconfigured"),
    ({}, {"zigbee_device_ieee": "0xMISSING"}, 5, "unknown to the plugin"),
    ({}, {}, 99, "linked to Indigo device id 99"),
    ({}, {}, 0, "linked to Indigo device id 0"),
])
def test_refusals_never_touch_the_dialog_or_the_device(fake_server, dev_kwargs, props_patch, link, match):
    fake_server[5] = FakeDev({**GOOD_PROPS, **props_patch}, **dev_kwargs)
    plugin = FakeReconfigPlugin({}, zd_link=link)

    def fatal(*args, **kwargs):
        raise AssertionError("dialog function touched on a refused device")
    plugin.get_device_config_ui_values = fatal
    plugin.refresh_ui_callback_device = fatal
    plugin.closed_device_config_ui = fatal
    with pytest.raises(hc.HeadlessCreateError, match=match):
        plugin._hl_reconfigure({"device_id": "5", "overrides": '{"uspPower": false}'})


def test_missing_device_and_failed_lookup_are_different_errors(fake_server, monkeypatch):
    plugin = FakeReconfigPlugin({})
    with pytest.raises(hc.HeadlessCreateError, match="does not exist"):
        plugin._hl_reconfigure({"device_id": "77", "dry_run": "true"})

    class Broken(dict):
        def __getitem__(self, key):
            raise OSError("server busy")
    monkeypatch.setattr(indigo, "devices", Broken())
    with pytest.raises(hc.HeadlessCreateError, match="Could not look up"):
        plugin._hl_reconfigure({"device_id": "77", "dry_run": "true"})


def test_disconnected_coordinator_refuses_reconfigure(fake_server):
    fake_server[5] = FakeDev(GOOD_PROPS)
    plugin = FakeReconfigPlugin({})
    plugin.globals[ZC][11][MQTT_CONNECTED] = False
    with pytest.raises(hc.HeadlessCreateError, match="not connected"):
        plugin._hl_reconfigure({"device_id": "5", "dry_run": "true"})


# ---------------------------------------------------------------- list: what each type would use

def test_type_properties_splits_used_and_not_used_from_the_real_table():
    result = hc.type_properties(["onoff", "power", "energy", "linkquality"], ["dimmer", "outlet"])
    assert result[0] == {"type": "dimmer", "used": ["onoff", "linkquality"], "not_used": ["power", "energy"]}
    assert result[1] == {"type": "outlet", "used": ["onoff", "power", "energy", "linkquality"], "not_used": []}


def test_type_properties_dedupes_keeps_order_one_item_per_type():
    table = {"a": ["t1"], "b": ["t2"]}
    result = hc.type_properties(["b", "a", "b", "a"], ["t1", "t2"], table)
    assert result == [{"type": "t1", "used": ["a"], "not_used": ["b"]}, {"type": "t2", "used": ["b"], "not_used": ["a"]}]


def test_type_properties_uses_plugin_aliases_like_the_plugin_does():
    table = {"rotations": ["sceneRotary"], "illuminance": ["motionSensor"], "temperature": ["motionSensor"]}
    result = hc.type_properties(["angle_x", "illuminance_lux", "device_temperature"], ["sceneRotary", "motionSensor"], table)
    assert result[0]["used"] == ["angle_x"] and result[0]["not_used"] == ["illuminance_lux", "device_temperature"]
    assert result[1]["used"] == ["illuminance_lux", "device_temperature"] and result[1]["not_used"] == ["angle_x"]


def test_type_properties_ignores_properties_the_table_does_not_know():
    # when could this say "not used" and be wrong? for a property the plugin has no choice for at all
    result = hc.type_properties(["last_seen", "update", "power"], ["dimmer"])
    assert result == [{"type": "dimmer", "used": [], "not_used": ["power"]}]


def test_type_properties_empty_inputs_and_xml_safe():
    assert hc.type_properties([], ["dimmer"]) == [{"type": "dimmer", "used": [], "not_used": []}]
    assert hc.type_properties(None, []) == []
    hc.validate_xml_safe({"type_properties": hc.type_properties(["power"], ["dimmer"])})


def test_actions_xml_reconfigure_fields_match_the_code_and_are_well_formed():
    import xml.etree.ElementTree as ET
    action = {a.get("id"): a for a in ET.fromstring(read("Actions.xml")).iter("Action")}["reconfigureIndigoDevice"]
    fields = {f.get("id"): f for f in action.iter("Field")}
    assert set(fields) == {"device_id", "overrides", "dry_run"}
    assert all((f.find("Description").text or "").strip() for f in fields.values())
    create = {a.get("id"): a for a in ET.fromstring(read("Actions.xml")).iter("Action")}["createIndigoDevice"]
    assert "reconfigureIndigoDevice" in create.find("ConfigUI/Field").find("Description").text
