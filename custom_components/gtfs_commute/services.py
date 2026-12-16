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
from homeassistant.util import dt as dt_util
import probatio as vol

from .const import (
    ATTR_AFTER,
    ATTR_BEFORE,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DURATION,
    ATTR_EXTEND,
    ATTR_PERSON,
    ATTR_SERVICE_DATE,
    ATTR_TRIP_ID,
    DEFAULT_FOLLOW_DURATION,
    DOMAIN,
    SERVICE_FAST_REFRESH,
    SERVICE_FOLLOW_ROUTE,
    SERVICE_GET_DEPARTURES,
    SERVICE_GET_TRAIN,
)
from .coordinator import GtfsCommuteCoordinator
from .departures import Departure

# A followed train is looked for this far around now ...
TRAIN_WINDOW = timedelta(hours=12)
# ... and followed until this long after its expected arrival.
FOLLOW_TRAIN_GRACE = timedelta(minutes=10)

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
            vol.Coerce(int), vol.Range(0, 1440)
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
        vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.Range(0, 720)),
        vol.Inclusive(ATTR_TRIP_ID, "train"): cv.string,
        vol.Inclusive(ATTR_SERVICE_DATE, "train"): cv.string,
    }
)

GET_TRAIN_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_id,
        vol.Required(ATTR_TRIP_ID): cv.string,
        vol.Required(ATTR_SERVICE_DATE): cv.string,
        vol.Optional(ATTR_PERSON): cv.entity_domain("person"),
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

    def person_of(call: ServiceCall, required: bool = True) -> str | None:
        """Return the person of the call: given, or the calling user's."""
        if ATTR_PERSON in call.data:
            return str(call.data[ATTR_PERSON])
        user_id = call.context.user_id
        for state in hass.states.async_all("person"):
            if user_id and state.attributes.get("user_id") == user_id:
                return state.entity_id
        if not required:
            return None
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="person_not_found"
        )

    def train_of(
        coordinator: GtfsCommuteCoordinator, subentry_id: str, key: str
    ) -> Departure:
        """Return a departure of a route by its trip|date key."""
        departure = next(
            (
                d
                for d in coordinator.departures_window(
                    subentry_id, TRAIN_WINDOW, TRAIN_WINDOW
                )
                if f"{d.trip_id}|{d.service_date}" == key
            ),
            None,
        )
        if departure is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="train_not_found"
            )
        return departure

    async def follow_route(call: ServiceCall) -> None:
        coordinator, subentry_id = route_of(call.data["entity_id"])
        person = person_of(call)
        assert person is not None
        now = dt_util.utcnow()
        minutes: int | None = call.data.get(ATTR_DURATION)
        train: str | None = None
        if ATTR_TRIP_ID in call.data:
            train = f"{call.data[ATTR_TRIP_ID]}|{call.data[ATTR_SERVICE_DATE]}"
            departure = train_of(coordinator, subentry_id, train)
        if minutes is not None:
            until = now + timedelta(minutes=minutes) if minutes else None
        elif train is not None:
            # Until the train should have arrived.
            until = departure.expected_arrival + FOLLOW_TRAIN_GRACE
        else:
            until = now + timedelta(minutes=DEFAULT_FOLLOW_DURATION)
        if coordinator.notifier is not None:
            coordinator.notifier.async_follow(person, subentry_id, until, train)
        if until is not None and until > now:
            await coordinator.async_start_fast(until - now, extend=True)

    async def get_train(call: ServiceCall) -> ServiceResponse:
        coordinator, subentry_id = route_of(call.data["entity_id"])
        key = f"{call.data[ATTR_TRIP_ID]}|{call.data[ATTR_SERVICE_DATE]}"
        departure = train_of(coordinator, subentry_id, key)
        assert coordinator.index is not None
        calls = coordinator.index.train_calls(
            departure.trip_id, departure.service_date, coordinator.data
        )
        board = next(
            (i for i, c in enumerate(calls) if c.sequence == departure.origin_sequence),
            0,
        )
        alight = next(
            (
                i
                for i, c in enumerate(calls)
                if c.sequence == departure.destination_sequence
            ),
            len(calls) - 1,
        )
        person = person_of(call, required=False)
        follow = (
            coordinator.notifier.following(person)
            if coordinator.notifier is not None and person
            else None
        )
        following: str | None = None
        if follow is not None and follow[0] == subentry_id:
            following = "train" if follow[1] == key else "route"
        return {
            "departure": departure.as_attribute(),
            "board": board,
            "alight": alight,
            "stops": [c.as_attribute() for c in calls],
            "person": person,
            "following": following,
        }

    hass.services.async_register(
        DOMAIN, SERVICE_FOLLOW_ROUTE, follow_route, schema=FOLLOW_ROUTE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_TRAIN,
        get_train,
        schema=GET_TRAIN_SCHEMA,
        supports_response=SupportsResponse.ONLY,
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
