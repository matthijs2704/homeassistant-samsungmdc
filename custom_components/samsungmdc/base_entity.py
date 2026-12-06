from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MDCUpdateCoordinator
from .mdc_api import as_str


class SamsungMDCBaseEntity(CoordinatorEntity[MDCUpdateCoordinator]):
    """Base entity for a Samsung MDC display.

    Entities only provide their own name part (via translation_key, or
    _attr_name = None for the main feature); Home Assistant composes the
    displayed name with the device (and area) name.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MDCUpdateCoordinator,
        *,
        model: str | None = None,
        unique_id: str,
        device_unique_id: str,
    ) -> None:
        super().__init__(coordinator)
        self._device_model = model
        self._attr_unique_id = unique_id
        self._device_unique_id = device_unique_id

    @property
    def device_info(self) -> DeviceInfo:
        data = self.coordinator.data or {}
        # The device name is set when the device is registered in __init__.
        # Don't pass a name here: it would overwrite the device name, which
        # Home Assistant uses to build the entity names.
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            manufacturer="Samsung",
            model=as_str(self._device_model or data.get("model")) or "MDC",
            sw_version=as_str(data.get("sw_version")),
        )

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        # Entity is available if coordinator has data or is in a power transition
        return super().available and (
            self.coordinator.data is not None or self.coordinator.in_power_transition
        )
