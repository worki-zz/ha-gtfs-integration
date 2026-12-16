"""Actions: fast refresh, and the departures of a route in a time window."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
import probatio as vol

from .const import (
    ATTR_AFTER,
    ATTR_BEFORE,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DURATION,
    ATTR_EXTEND,
    ATTR_PERSON,
    DEFAULT_FOLLOW_DURATION,
    DOMAIN,
    SERVICE_FAST_REFRESH,
    SERVICE_FOLLOW_ROUTE,
    SERVICE_GET_DEPARTURES,
)
from .coordinator import GtfsCommuteCoordinator
from .departures import Departure

FAST_REFRESH_SCHEMA = vol.Schema(
    {
        vol.Exclusive(ATTR_CONFIG_ENTRY_ID, "feed"): cv.string,
        vol.Exclusive("entity_id", "feed"): cv.entity_id,
        vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.Range(0, 720)),
        vol.Optional(ATTR_EXTEND, default=False): cv.boolean,
    }
)

GET_DEPARTURES_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_id,
        vol.Optional(ATTR_BEFORE, default=0): vol.All(
            vol.Coerce(int), vol.Range(0, 720)
        ),
        vol.Optional(ATTR_AFTER, default=1440): vol.All(
            vol.Coerce(int), vol.Range(0, 2880)
        ),
    }
)

FOLLOW_ROUTE_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_id,
        vol.Optional(ATTR_PERSON): cv.entity_domain("person"),
        vol.Optional(ATTR_DURATION, default=DEFAULT_FOLLOW_DURATION): vol.All(
            vol.Coerce(int), vol.Range(0, 720)
        ),
    }
)


def _coordinators(hass: HomeAssistant) -> dict[str, GtfsCommuteCoordinator]:
    return {
        entry.entry_id: entry.runtime_data
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    }


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions of the integration."""

    def route_of(entity_id: str) -> tuple[GtfsCommuteCoordinator, str]:
        """Return the coordinator and subentry of a route's sensor."""
        registry_entry = er.async_get(hass).async_get(entity_id)
        coordinator = (
            _coordinators(hass).get(registry_entry.config_entry_id or "")
            if registry_entry is not None and registry_entry.platform == DOMAIN
            else None
        )
        if (
            registry_entry is None
            or coordinator is None
            or registry_entry.config_subentry_id is None
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="route_not_found",
                translation_placeholders={"entity_id": entity_id},
            )
        return coordinator, registry_entry.config_subentry_id

    async def fast_refresh(call: ServiceCall) -> None:
        coordinators = _coordinators(hass)
        entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
        if "entity_id" in call.data:
            coordinator, _subentry = route_of(call.data["entity_id"])
            coordinators = {coordinator.config_entry.entry_id: coordinator}
        elif entry_id is not None:
            if entry_id not in coordinators:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="feed_not_found",
                    translation_placeholders={"entry_id": entry_id},
                )
            coordinators = {entry_id: coordinators[entry_id]}
        minutes = call.data.get(ATTR_DURATION)
        for coordinator in coordinators.values():
            if minutes == 0:
                coordinator.async_stop_fast()
            else:
                await coordinator.async_start_fast(
                    timedelta(minutes=minutes) if minutes else None,
                    extend=call.data[ATTR_EXTEND],
                )

    async def get_departures(call: ServiceCall) -> ServiceResponse:
        coordinator, subentry_id = route_of(call.data["entity_id"])
        departures: list[Departure] = coordinator.departures_window(
            subentry_id,
            timedelta(minutes=call.data[ATTR_BEFORE]),
            timedelta(minutes=call.data[ATTR_AFTER]),
        )
        return {"departures": [departure.as_attribute() for departure in departures]}

    def person_of(call: ServiceCall) -> str:
        """Return the person of the call: given, or the calling user's."""
        if ATTR_PERSON in call.data:
            return str(call.data[ATTR_PERSON])
        user_id = call.context.user_id
        for state in hass.states.async_all("person"):
            if user_id and state.attributes.get("user_id") == user_id:
                return state.entity_id
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="person_not_found"
        )

    async def follow_route(call: ServiceCall) -> None:
        coordinator, subentry_id = route_of(call.data["entity_id"])
        person = person_of(call)
        minutes: int = call.data[ATTR_DURATION]
        if coordinator.notifier is not None:
            coordinator.notifier.async_follow(person, subentry_id, minutes)
        if minutes:
            await coordinator.async_start_fast(timedelta(minutes=minutes), extend=True)

    hass.services.async_register(
        DOMAIN, SERVICE_FOLLOW_ROUTE, follow_route, schema=FOLLOW_ROUTE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_FAST_REFRESH, fast_refresh, schema=FAST_REFRESH_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_DEPARTURES,
        get_departures,
        schema=GET_DEPARTURES_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
