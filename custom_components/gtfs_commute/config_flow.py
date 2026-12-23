"""Config flow: a feed (provider and key) and its routes as subentries."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio as vol

from .client import FeedAuthError, FeedClient, FeedHttpError, Pacer
from .const import (
    CONF_API_KEY,
    CONF_APPROACH_RADIUS,
    CONF_DELAY_THRESHOLD,
    CONF_DEPARTURES,
    CONF_DESTINATION,
    CONF_FAST_DURATION,
    CONF_FAST_INTERVAL,
    CONF_LIVE_NOTIFICATIONS,
    CONF_MISSED_BUFFER,
    CONF_NORMAL_INTERVAL,
    CONF_NOTIFY_PATH,
    CONF_NOTIFY_PERSONS,
    CONF_ORIGIN,
    CONF_PAUSE_ENTITIES,
    CONF_PAUSE_ZONES,
    CONF_PERSON_SETTINGS,
    CONF_PERSONS,
    CONF_PROVIDER,
    CONF_STATION_RADIUS,
    DEFAULT_APPROACH_RADIUS,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_DEPARTURES,
    DEFAULT_FAST_DURATION,
    DEFAULT_FAST_INTERVAL,
    DEFAULT_MISSED_BUFFER,
    DEFAULT_NORMAL_INTERVAL,
    DEFAULT_STATION_RADIUS,
    DOMAIN,
    MAX_DEPARTURES,
    MIN_FAST_INTERVAL,
    ROUTE_FIELDS,
    SUBENTRY_ROUTE,
)
from .providers import PROVIDERS, Provider
from .static import normalize_name


async def _validate_key(
    hass: HomeAssistant, provider: Provider, api_key: str
) -> str | None:
    """Try the key with the provider's smallest file; return an error key."""
    url = provider.last_modified_url or provider.trip_updates_url
    pacers: dict[str, Pacer] = hass.data.setdefault(DOMAIN, {})
    pacer = pacers.setdefault(f"{provider.key}:{api_key}", Pacer())
    client = FeedClient(async_get_clientsession(hass), provider, api_key, pacer)
    try:
        await client.fetch(url)
    except FeedAuthError:
        return "invalid_auth"
    except FeedHttpError:
        return "cannot_connect"
    return None


def _key_schema(provider: str | None = None) -> vol.Schema:
    password = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
    fields: dict[Any, Any] = {}
    if provider is None:
        fields[vol.Required(CONF_PROVIDER, default="mav")] = SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=p.key, label=p.name)
                    for p in PROVIDERS.values()
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
    fields[vol.Required(CONF_API_KEY)] = password
    return vol.Schema(fields)


class GtfsCommuteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a feed."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Refresh intervals and fast mode."""
        return GtfsCommuteOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Routes are subentries of the feed."""
        return {SUBENTRY_ROUTE: RouteSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the provider and the key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            provider = PROVIDERS[user_input[CONF_PROVIDER]]
            api_key = user_input[CONF_API_KEY].strip()
            await self.async_set_unique_id(provider.key)
            self._abort_if_unique_id_configured()
            error = await _validate_key(self.hass, provider, api_key)
            if error is None:
                return self.async_create_entry(
                    title=provider.name.split(" (")[0],
                    data={CONF_PROVIDER: provider.key, CONF_API_KEY: api_key},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user", data_schema=_key_schema(), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the key."""
        entry = self._get_reconfigure_entry()
        provider = PROVIDERS[entry.data[CONF_PROVIDER]]
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            error = await _validate_key(self.hass, provider, api_key)
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: api_key}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_key_schema(provider.key),
            errors=errors,
            description_placeholders={"provider": provider.name},
        )


def _number(
    minimum: int, maximum: int, unit: str | None = None, step: int = 1
) -> NumberSelector:
    config = NumberSelectorConfig(
        min=minimum, max=maximum, step=step, mode=NumberSelectorMode.BOX
    )
    if unit is not None:
        config["unit_of_measurement"] = unit
    return NumberSelector(config)


class GtfsCommuteOptionsFlow(OptionsFlow):
    """Refresh intervals, fast mode, tracked people and their settings."""

    _data: dict[str, Any]
    _settings: dict[str, dict[str, list[str]]]
    _queue: list[str]
    _notify: list[str]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            data: dict[str, Any] = {
                key: int(value)
                for key, value in user_input.items()
                if key not in (CONF_PERSONS, CONF_NOTIFY_PATH)
            }
            data[CONF_PERSONS] = list(user_input.get(CONF_PERSONS, []))
            path = str(user_input.get(CONF_NOTIFY_PATH) or "").strip()
            if path:
                data[CONF_NOTIFY_PATH] = path
            self._data = data
            self._settings = {}
            self._notify = []
            self._queue = list(data[CONF_PERSONS])
            return await self.async_step_person()
        options = self.config_entry.options
        persons = EntitySelector(EntitySelectorConfig(domain="person", multiple=True))
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_NORMAL_INTERVAL,
                    default=options.get(CONF_NORMAL_INTERVAL, DEFAULT_NORMAL_INTERVAL),
                ): _number(1, 60, "min"),
                vol.Required(
                    CONF_FAST_INTERVAL,
                    default=options.get(CONF_FAST_INTERVAL, DEFAULT_FAST_INTERVAL),
                ): _number(MIN_FAST_INTERVAL, 300, "s"),
                vol.Required(
                    CONF_FAST_DURATION,
                    default=options.get(CONF_FAST_DURATION, DEFAULT_FAST_DURATION),
                ): _number(5, 720, "min"),
                vol.Optional(
                    CONF_PERSONS, default=options.get(CONF_PERSONS, [])
                ): persons,
                vol.Optional(
                    CONF_NOTIFY_PATH,
                    description={"suggested_value": options.get(CONF_NOTIFY_PATH, "")},
                ): TextSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show a page for each tracked person: when their follow pauses."""
        routes = {
            subentry.subentry_id: subentry.title
            for subentry in self.config_entry.subentries.values()
            if subentry.subentry_type == SUBENTRY_ROUTE
        }
        if user_input is not None:
            person = self._queue.pop(0)
            settings: dict[str, list[str]] = {
                CONF_PAUSE_ENTITIES: list(user_input.get(CONF_PAUSE_ENTITIES, [])),
                CONF_PAUSE_ZONES: list(user_input.get(CONF_PAUSE_ZONES, [])),
            }
            for field, skip_key in ROUTE_FIELDS:
                chosen = set(user_input.get(field, routes))
                settings[skip_key] = [r for r in routes if r not in chosen]
            self._settings[person] = settings
            if user_input.get(CONF_LIVE_NOTIFICATIONS, True):
                self._notify.append(person)
        if not self._queue:
            self._data[CONF_PERSON_SETTINGS] = self._settings
            self._data[CONF_NOTIFY_PERSONS] = self._notify
            return self.async_create_entry(data=self._data)
        person = self._queue[0]
        options = self.config_entry.options
        current = options.get(CONF_PERSON_SETTINGS, {}).get(person, {})
        notified = person in options.get(
            CONF_NOTIFY_PERSONS, options.get(CONF_PERSONS, [person])
        )
        route_list = SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=route, label=title)
                    for route, title in routes.items()
                ],
                multiple=True,
                mode=SelectSelectorMode.LIST,
            )
        )
        state = self.hass.states.get(person)
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_LIVE_NOTIFICATIONS, default=notified
                ): BooleanSelector(),
                **{
                    vol.Optional(
                        field,
                        default=[
                            route
                            for route in routes
                            if route not in current.get(skip_key, [])
                        ],
                    ): route_list
                    for field, skip_key in ROUTE_FIELDS
                },
                vol.Optional(
                    CONF_PAUSE_ENTITIES,
                    default=current.get(CONF_PAUSE_ENTITIES, []),
                ): EntitySelector(EntitySelectorConfig(multiple=True)),
                vol.Optional(
                    CONF_PAUSE_ZONES, default=current.get(CONF_PAUSE_ZONES, [])
                ): EntitySelector(EntitySelectorConfig(domain="zone", multiple=True)),
            }
        )
        return self.async_show_form(
            step_id="person",
            data_schema=schema,
            description_placeholders={
                "name": state.name if state is not None else person
            },
        )


class RouteSubentryFlow(ConfigSubentryFlow):
    """Add or change a route: from one station to another."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a route."""
        return await self._async_route_form("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a route."""
        return await self._async_route_form("reconfigure", user_input)

    async def _async_route_form(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        errors: dict[str, str] = {}
        stations = _known_stations(entry)
        if user_input is not None:
            origin = " ".join(user_input[CONF_ORIGIN].split())
            destination = " ".join(user_input[CONF_DESTINATION].split())
            origin_name = stations.get(normalize_name(origin)) if stations else origin
            destination_name = (
                stations.get(normalize_name(destination)) if stations else destination
            )
            if origin_name is None:
                errors[CONF_ORIGIN] = "station_not_found"
            if destination_name is None:
                errors[CONF_DESTINATION] = "station_not_found"
            if not errors and origin_name is not None and destination_name is not None:
                if normalize_name(origin_name) == normalize_name(destination_name):
                    errors["base"] = "same_station"
                elif int(
                    user_input.get(CONF_APPROACH_RADIUS, DEFAULT_APPROACH_RADIUS)
                ) <= int(user_input.get(CONF_STATION_RADIUS, DEFAULT_STATION_RADIUS)):
                    errors[CONF_APPROACH_RADIUS] = "approach_too_small"
                else:
                    data = {
                        CONF_ORIGIN: origin_name,
                        CONF_DESTINATION: destination_name,
                        CONF_DEPARTURES: int(
                            user_input.get(CONF_DEPARTURES, DEFAULT_DEPARTURES)
                        ),
                        CONF_STATION_RADIUS: int(
                            user_input.get(CONF_STATION_RADIUS, DEFAULT_STATION_RADIUS)
                        ),
                        CONF_APPROACH_RADIUS: int(
                            user_input.get(
                                CONF_APPROACH_RADIUS, DEFAULT_APPROACH_RADIUS
                            )
                        ),
                        CONF_DELAY_THRESHOLD: int(
                            user_input.get(
                                CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD
                            )
                        ),
                        CONF_MISSED_BUFFER: int(
                            user_input.get(CONF_MISSED_BUFFER, DEFAULT_MISSED_BUFFER)
                        ),
                    }
                    title = f"{origin_name} → {destination_name}"
                    if step_id == "reconfigure":
                        return self.async_update_and_abort(
                            entry,
                            self._get_reconfigure_subentry(),
                            data=data,
                            title=title,
                        )
                    return self.async_create_entry(title=title, data=data)
        defaults: dict[str, Any] = user_input or {}
        if step_id == "reconfigure" and user_input is None:
            defaults = dict(self._get_reconfigure_subentry().data)
        station_field = _station_selector(stations)
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ORIGIN, default=defaults.get(CONF_ORIGIN, vol.UNDEFINED)
                ): station_field,
                vol.Required(
                    CONF_DESTINATION,
                    default=defaults.get(CONF_DESTINATION, vol.UNDEFINED),
                ): station_field,
                vol.Required(
                    CONF_DEPARTURES,
                    default=defaults.get(CONF_DEPARTURES, DEFAULT_DEPARTURES),
                ): _number(1, MAX_DEPARTURES),
                vol.Required(
                    CONF_STATION_RADIUS,
                    default=defaults.get(CONF_STATION_RADIUS, DEFAULT_STATION_RADIUS),
                ): _number(50, 5000, "m", 50),
                vol.Required(
                    CONF_APPROACH_RADIUS,
                    default=defaults.get(CONF_APPROACH_RADIUS, DEFAULT_APPROACH_RADIUS),
                ): _number(100, 50000, "m", 100),
                vol.Required(
                    CONF_DELAY_THRESHOLD,
                    default=defaults.get(CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD),
                ): _number(1, 30, "min"),
                vol.Required(
                    CONF_MISSED_BUFFER,
                    default=defaults.get(CONF_MISSED_BUFFER, DEFAULT_MISSED_BUFFER),
                ): _number(0, 15, "min"),
            }
        )
        return self.async_show_form(step_id=step_id, data_schema=schema, errors=errors)


def _station_selector(stations: dict[str, str]) -> SelectSelector | TextSelector:
    """Return a searchable station list, or a text field before the timetable.

    ``custom_value`` makes Home Assistant show a combo box that filters as you
    type; the typed name is still checked against the timetable.
    """
    if not stations:
        return TextSelector()
    return SelectSelector(
        SelectSelectorConfig(
            options=sorted(stations.values()),
            mode=SelectSelectorMode.DROPDOWN,
            custom_value=True,
            sort=True,
        )
    )


def _known_stations(entry: ConfigEntry) -> dict[str, str]:
    """Return the station names of the loaded timetable, by normalized name.

    Empty while the timetable is not loaded yet; the names are then taken
    as typed and checked when the timetable arrives.
    """
    if entry.state is not ConfigEntryState.LOADED:
        return {}
    coordinator = getattr(entry, "runtime_data", None)
    timetable = getattr(coordinator, "state", None)
    loaded = getattr(timetable, "timetable", None)
    if not loaded:
        return {}
    return {normalize_name(name): name for name in loaded["stations"]}
