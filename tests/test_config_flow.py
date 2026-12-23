"""Config flow: feed and routes."""

from __future__ import annotations

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.gtfs_commute.const import DOMAIN
from custom_components.gtfs_commute.providers import MAV

from .conftest import FEED_TIME


async def test_add_feed(hass: HomeAssistant, feed_mock: AiohttpClientMocker) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"provider": "mav", "api_key": " key_abc "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "MÁV"
    assert result["data"] == {"provider": "mav", "api_key": "key_abc"}
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"text": "<html>Access was denied</html>"}, "invalid_auth"),
        ({"status": 401}, "invalid_auth"),
        ({"status": 502}, "cannot_connect"),
    ],
)
async def test_add_feed_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    answer: dict[str, object],
    error: str,
) -> None:
    aioclient_mock.get(MAV.last_modified_url, **answer)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"provider": "mav", "api_key": "bad"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_one_entry_per_provider(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"provider": "mav", "api_key": "x"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_change_key(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "key_new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data["api_key"] == "key_new"
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_add_route_checks_station_names(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(FEED_TIME)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, "route"), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    # The stations of the timetable are offered as a searchable list.
    schema = result["data_schema"]
    assert schema is not None
    origin_field = next(
        value for key, value in schema.schema.items() if key == "origin"
    )
    options = origin_field.config["options"]
    assert "Biatorbágy" in options
    assert "Budapest-Kelenföld" in options
    assert origin_field.config["custom_value"] is True
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"origin": "Kelenföld", "destination": "biatorbágy"}
    )
    assert result["errors"] == {"origin": "station_not_found"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"origin": "Biatorbágy", "destination": "biatorbágy"}
    )
    assert result["errors"] == {"base": "same_station"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"origin": "budapest-déli", "destination": "Biatorbágy"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The name is stored as the timetable writes it.
    assert result["data"] == {
        "origin": "Budapest-Déli",
        "destination": "Biatorbágy",
        "departures": 5,
        "station_radius": 500,
        "approach_radius": 3000,
        "delay_threshold": 2,
        "missed_buffer": 2,
    }
    assert result["title"] == "Budapest-Déli → Biatorbágy"
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_add_route_before_timetable(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, "route"), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"origin": "Somewhere", "destination": "Elsewhere"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_change_route(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    subentry = next(iter(config_entry.subentries.values()))
    result = await config_entry.start_subentry_reconfigure_flow(
        hass, subentry.subentry_id
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"origin": "Biatorbágy", "destination": "Budapest-Déli"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    changed = config_entry.subentries[subentry.subentry_id]
    assert changed.title == "Biatorbágy → Budapest-Déli"


async def test_route_departures_count(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, "route"), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"origin": "Biatorbágy", "destination": "Budapest-Déli", "departures": 8},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["departures"] == 8


async def test_options(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"normal_interval": 10, "fast_interval": 30.0, "fast_duration": 45},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {
        "normal_interval": 10,
        "fast_interval": 30,
        "fast_duration": 45,
        "persons": [],
        "notify_persons": [],
    }


async def test_options_fast_interval_minimum(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {"normal_interval": 5, "fast_interval": 10, "fast_duration": 60},
        )


async def test_route_radii(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, "route"), context={"source": SOURCE_USER}
    )
    route = {"origin": "Biatorbágy", "destination": "Budapest-Déli"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**route, "station_radius": 800, "approach_radius": 600}
    )
    assert result["errors"] == {"approach_radius": "approach_too_small"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**route, "station_radius": 300, "approach_radius": 2000}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["station_radius"] == 300
    assert result["data"]["approach_radius"] == 2000
    assert "skip_nearest" not in result["data"]


async def test_route_skip_nearest(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    hass.states.async_set("person.kristof", "home")
    hass.states.async_set("person.anna", "home")
    hass.config_entries.async_update_entry(
        config_entry, options={"persons": ["person.kristof", "person.anna"]}
    )
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, "route"), context={"source": SOURCE_USER}
    )
    # Every followed person prefers a new route.
    schema = result["data_schema"]
    assert schema is not None
    preferred = next(key for key in schema.schema if key == "preferred")
    assert preferred.default() == ["person.kristof", "person.anna"]
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "origin": "Budapest-Déli",
            "destination": "Biatorbágy",
            "preferred": ["person.anna"],
            "station_notify": ["person.anna"],
            "ride_notify": ["person.kristof", "person.anna"],
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The people left out are stored.
    assert result["data"]["skip_nearest"] == ["person.kristof"]
    assert result["data"]["skip_station"] == ["person.kristof"]
    assert "skip_ride" not in result["data"]
    assert "preferred" not in result["data"]
    assert "station_notify" not in result["data"]
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_options_persons(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    hass.states.async_set("person.kristof", "home")
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "normal_interval": 5,
            "fast_interval": 15,
            "fast_duration": 60,
            "persons": ["person.kristof"],
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options["persons"] == ["person.kristof"]


async def test_person_settings(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    hass.states.async_set("person.kristof", "home", {"friendly_name": "Kristóf"})
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, "person"), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "person": "person.kristof",
            "pause_entities": ["binary_sensor.car"],
            "pause_zones": ["zone.home"],
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Kristóf"
    assert result["data"] == {
        "person": "person.kristof",
        "pause_entities": ["binary_sensor.car"],
        "pause_zones": ["zone.home"],
    }
    await hass.async_block_till_done(wait_background_tasks=True)
    # One settings entry per person.
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, "person"), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"person": "person.kristof"}
    )
    assert result["errors"] == {"person": "person_exists"}
