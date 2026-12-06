"""Tests for setup, device registry and entity naming (Home Assistant 2026.12+)."""

from __future__ import annotations

import asyncio
from types import MappingProxyType

import pytest

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.samsungmdc.const import DOMAIN

from .conftest import MODEL_NAME, SW_VERSION, FakeDisplay

ENTRY_NAME = "Lobby Display"


async def _setup_via_config_flow(hass: HomeAssistant, display: FakeDisplay) -> ConfigEntry:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"ip_address": display.host, "display_id": 1, "name": ENTRY_NAME},
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    return entry


async def _setup_legacy_entry(hass: HomeAssistant, display: FakeDisplay) -> ConfigEntry:
    """Add an entry as created by v1.3.3 and older: model stored as a list."""
    entry = ConfigEntry(
        domain=DOMAIN,
        title=ENTRY_NAME,
        version=1,
        minor_version=1,
        source="user",
        data={
            "ip_address": display.host,
            "display_id": 1,
            "name": ENTRY_NAME,
            # python-samsung-mdc returns ('QM55B',); JSON storage turns it into a list
            "model": [MODEL_NAME],
            "type": "MDC",
            "unique_id": f"{display.host}_1",
        },
        options={},
        unique_id=f"{display.host}_1",
        discovery_keys=MappingProxyType({}),
        subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    return entry


@pytest.mark.parametrize("setup", [_setup_via_config_flow, _setup_legacy_entry])
async def test_setup_loads_entry(
    hass: HomeAssistant, fake_display: FakeDisplay, deprecation_reports, setup
) -> None:
    """The entry loads; 2026.12 rejects non-string device registry fields."""
    entry = await setup(hass, fake_display)

    assert entry.state is ConfigEntryState.LOADED
    assert deprecation_reports() == []


@pytest.mark.parametrize("setup", [_setup_via_config_flow, _setup_legacy_entry])
async def test_model_stored_as_string(
    hass: HomeAssistant, fake_display: FakeDisplay, setup
) -> None:
    """New entries store, and legacy entries are migrated to, a string model."""
    entry = await setup(hass, fake_display)

    assert entry.data["model"] == MODEL_NAME


async def test_device_registry_fields(hass: HomeAssistant, fake_display: FakeDisplay) -> None:
    """Device fields are plain strings and the device keeps its configured name."""
    entry = await _setup_via_config_flow(hass, fake_display)

    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.name == ENTRY_NAME
    assert device.manufacturer == "Samsung"
    assert device.model == MODEL_NAME
    assert device.sw_version == SW_VERSION


async def test_entity_naming(hass: HomeAssistant, fake_display: FakeDisplay) -> None:
    """Entities only provide their own name part; HA composes it with the device name."""
    entry = await _setup_via_config_flow(hass, fake_display)
    ent_reg = er.async_get(hass)
    entities = {
        e.domain: e for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    }
    assert set(entities) == {"media_player", "number"}

    media_player = entities["media_player"]
    assert media_player.has_entity_name
    assert media_player.original_name is None  # main feature: device name only
    assert media_player.entity_id == "media_player.lobby_display"
    assert hass.states.get(media_player.entity_id).name == ENTRY_NAME

    brightness = entities["number"]
    assert brightness.has_entity_name
    assert brightness.translation_key == "brightness"
    assert brightness.original_name == "Brightness"
    assert brightness.entity_id == "number.lobby_display_brightness"
    assert hass.states.get(brightness.entity_id).name == f"{ENTRY_NAME} Brightness"

    # Both entities belong to the one display device
    assert media_player.device_id == brightness.device_id is not None


async def test_entity_state_and_commands(
    hass: HomeAssistant, fake_display: FakeDisplay
) -> None:
    """Entities reflect the display and send commands to it."""
    await _setup_via_config_flow(hass, fake_display)

    state = hass.states.get("media_player.lobby_display")
    assert state.state == "on"
    assert state.attributes["volume_level"] == 0.3
    assert state.attributes["source"] == "HDMI 1"
    assert hass.states.get("number.lobby_display_brightness").state == "70.0"

    await hass.services.async_call(
        "media_player",
        "volume_set",
        {"entity_id": "media_player.lobby_display", "volume_level": 0.55},
        blocking=True,
    )
    await hass.services.async_call(
        "media_player",
        "select_source",
        {"entity_id": "media_player.lobby_display", "source": "HDMI 2"},
        blocking=True,
    )
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.lobby_display_brightness", "value": 42},
        blocking=True,
    )
    assert fake_display.volume == 55
    assert fake_display.input_source == 0x23  # HDMI 2
    assert fake_display.lamp == 42


async def test_reload(hass: HomeAssistant, fake_display: FakeDisplay, deprecation_reports) -> None:
    """The entry can be reloaded without errors, name changes or leaked connections."""
    entry = await _setup_via_config_flow(hass, fake_display)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await asyncio.sleep(0.1)  # let the fake display notice closed sockets

    assert entry.state is ConfigEntryState.LOADED
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.name == ENTRY_NAME
    assert hass.states.get("media_player.lobby_display") is not None
    assert len(fake_display.connections) == 1
    assert deprecation_reports() == []


async def test_unload_closes_connection(
    hass: HomeAssistant, fake_display: FakeDisplay
) -> None:
    """Unloading releases the TCP connection to the display."""
    entry = await _setup_via_config_flow(hass, fake_display)
    assert len(fake_display.connections) == 1
    # Keep a reference so garbage collection can't close the socket for us
    api = hass.data[DOMAIN][entry.entry_id]["api"]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.sleep(0.1)

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert fake_display.connections == set()
    del api
