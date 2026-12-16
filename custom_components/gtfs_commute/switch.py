"""Fast refresh switch of a feed."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME
from .coordinator import GtfsCommuteConfigEntry, GtfsCommuteCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GtfsCommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the fast refresh switch."""
    async_add_entities([FastRefreshSwitch(entry.runtime_data)])


class FastRefreshSwitch(CoordinatorEntity[GtfsCommuteCoordinator], SwitchEntity):
    """On: realtime every few seconds; turns off after the set time.

    Turning it on while it is on starts the time again.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "fast_refresh"

    def __init__(self, coordinator: GtfsCommuteCoordinator) -> None:
        """Set up the switch."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_fast_refresh"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=NAME,
            model=coordinator.client.provider.name,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """Always available; a failed refresh does not stop fast mode."""
        return True

    @property
    def is_on(self) -> bool:
        """Return whether fast mode is on."""
        return self.coordinator.fast_until is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return when fast mode ends and the intervals."""
        coordinator = self.coordinator
        until = coordinator.fast_until
        return {
            "until": until.isoformat() if until else None,
            "fast_interval": int(coordinator.fast_interval.total_seconds()),
            "normal_interval": int(coordinator.normal_interval.total_seconds()),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start fast mode (again) for the set time."""
        await self.coordinator.async_start_fast()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop fast mode."""
        self.coordinator.async_stop_fast()
