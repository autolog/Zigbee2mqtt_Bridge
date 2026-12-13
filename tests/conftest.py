"""Offline test harness: a strict stand-in for the `indigo` module, and the plugin on sys.path."""
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

SERVER_PLUGIN_DIR = Path(__file__).parent.parent / "zigbee2mqtt.indigoPlugin" / "Contents" / "Server Plugin"


class FakeIndigoDict(dict):
    """indigo.Dict lacks pop/popitem/setdefault/copy; fail here as Indigo does."""
    _ABSENT = frozenset({"pop", "popitem", "setdefault", "copy"})

    def __getattribute__(self, name):
        if name in FakeIndigoDict._ABSENT:
            raise AttributeError(f"'Dict' object has no attribute '{name}'")
        return super().__getattribute__(name)


class FakeIndigoList(list):
    pass


class _StubIndigo(types.ModuleType):
    Dict = FakeIndigoDict
    List = FakeIndigoList

    def __getattr__(self, name):  # constants.py reads e.g. indigo.kSensorDeviceSubType.Tamper at import
        if name.startswith("__"):
            raise AttributeError(name)
        value = MagicMock(name=f"indigo.{name}")
        setattr(self, name, value)
        return value


stub = _StubIndigo("indigo")
sys.modules.setdefault("indigo", stub)
sys.path.insert(0, str(SERVER_PLUGIN_DIR))
