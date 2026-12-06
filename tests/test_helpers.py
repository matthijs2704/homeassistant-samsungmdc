"""Unit tests for helpers that guard against non-string MDC values."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from homeassistant.helpers.device_registry import DeviceInfo

from custom_components.samsungmdc.base_entity import SamsungMDCBaseEntity
from custom_components.samsungmdc.mdc_api import as_str


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (("QM55B",), "QM55B"),  # as returned by python-samsung-mdc
        (["QM55B"], "QM55B"),  # as stored in config entries by v1.3.3 and older
        ("QM55B", "QM55B"),
        ((), None),
        ([], None),
        (None, None),
        ((1234,), "1234"),
    ],
)
def test_as_str(value, expected) -> None:
    assert as_str(value) == expected


@pytest.mark.parametrize("model", [None, "QM55B"])
def test_device_info_is_dataclass_with_string_fields(model) -> None:
    """device_info returns the DeviceInfo dataclass (dict-style use is deprecated)."""
    coordinator = MagicMock()
    coordinator.data = {"model": ("QM55B",), "sw_version": ("T-1000.0",)}
    entity = SamsungMDCBaseEntity(
        coordinator, model=model, unique_id="u", device_unique_id="dev"
    )

    info = entity.device_info

    assert isinstance(info, DeviceInfo)
    assert info.model == "QM55B"
    assert info.sw_version == "T-1000.0"
    # The entity must not overwrite the device name
    # The entity must not set the device name (it would overwrite it)
    assert not isinstance(info.name, str)
