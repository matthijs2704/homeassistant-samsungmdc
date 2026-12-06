"""Test fixtures: a real (in-process) Home Assistant and a fake MDC display.

pytest-homeassistant-custom-component lags behind Home Assistant releases, so
these fixtures boot the installed Home Assistant directly. That way the tests
run against the exact Home Assistant version that is installed.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import pytest_asyncio

from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.helpers import frame
from homeassistant.setup import async_setup_component

INTEGRATION_DIR = Path(__file__).parent.parent / "custom_components" / "samsungmdc"

MODEL_NAME = "QM55B-TEST"
SW_VERSION = "T-KTM2-1000.0"

# MDC command codes (see python-samsung-mdc commands.py)
CMD_STATUS = 0x00
CMD_SW_VERSION = 0x0E
CMD_POWER = 0x11
CMD_VOLUME = 0x12
CMD_MUTE = 0x13
CMD_INPUT_SOURCE = 0x14
CMD_MANUAL_LAMP = 0x58
CMD_MODEL_NAME = 0x8A


@dataclass
class FakeDisplay:
    """State of a fake Samsung MDC display, served over TCP."""

    power: int = 1
    volume: int = 30
    mute: int = 0
    input_source: int = 0x21  # HDMI 1
    lamp: int = 70
    host: str = ""
    received: list[tuple[int, bytes]] = field(default_factory=list)
    connections: set[asyncio.StreamWriter] = field(default_factory=set)

    @staticmethod
    def _response(cmd: int, display_id: int, data: list[int], ack: bool = True) -> bytes:
        body = bytes([0xFF, display_id, len(data) + 2, 0x41 if ack else 0x4E, cmd])
        body += bytes(data)
        return bytes([0xAA]) + body + bytes([sum(body) % 256])

    def _handle(self, cmd: int, data: bytes) -> list[int] | None:
        if cmd == CMD_STATUS:
            return [self.power, self.volume, self.mute, self.input_source, 0x10, 0, 0]
        if cmd == CMD_MODEL_NAME:
            return list(MODEL_NAME.encode())
        if cmd == CMD_SW_VERSION:
            return list(SW_VERSION.encode())
        settable = {
            CMD_POWER: "power",
            CMD_VOLUME: "volume",
            CMD_MUTE: "mute",
            CMD_INPUT_SOURCE: "input_source",
            CMD_MANUAL_LAMP: "lamp",
        }
        if cmd in settable:
            if data:
                setattr(self, settable[cmd], data[0])
            return [getattr(self, settable[cmd])]
        return None

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections.add(writer)
        try:
            while True:
                _, cmd, display_id, length = await reader.readexactly(4)
                data = (await reader.readexactly(length + 1))[:-1]
                self.received.append((cmd, data))
                out = self._handle(cmd, data)
                writer.write(
                    self._response(cmd, display_id, out or [], ack=out is not None)
                )
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.connections.discard(writer)
            writer.close()


@pytest_asyncio.fixture
async def fake_display() -> AsyncIterator[FakeDisplay]:
    """Run a fake MDC display on a random local port."""
    display = FakeDisplay()
    server = await asyncio.start_server(display.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    display.host = f"127.0.0.1:{port}"
    yield display
    server.close()
    for writer in list(display.connections):
        writer.close()
    await server.wait_closed()


@pytest_asyncio.fixture
async def hass(tmp_path: Path) -> AsyncIterator[core.HomeAssistant]:
    """Boot a minimal Home Assistant with the integration installed."""
    (tmp_path / "custom_components").mkdir()
    (tmp_path / "custom_components" / "samsungmdc").symlink_to(INTEGRATION_DIR)

    # Home Assistant reports each deprecated usage once per process; reset that so
    # every test sees the reports caused by its own setup.
    frame._REPORTED_INTEGRATIONS.clear()  # noqa: SLF001

    hass = core.HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await loader.async_get_custom_components(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await async_process_ha_core_config(hass, {})
    await hass.async_start()
    for domain in ("media_player", "number"):
        assert await async_setup_component(hass, domain, {})

    yield hass

    await hass.async_stop(force=True)


@pytest.fixture
def deprecation_reports(caplog: pytest.LogCaptureFixture):
    """Return a callable listing Home Assistant usage reports about this integration.

    Home Assistant logs "Detected that custom integration 'samsungmdc' ..." one or
    more releases before a deprecated usage stops working (as happened with the
    device registry string fields that broke in 2026.12).
    """

    def _reports() -> list[str]:
        return [
            r.getMessage()
            for r in caplog.records
            if "samsungmdc" in r.getMessage() and "Detected" in r.getMessage()
        ]

    return _reports
