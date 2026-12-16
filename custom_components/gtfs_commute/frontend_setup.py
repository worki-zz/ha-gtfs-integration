"""Serve the dashboard card and load it on every dashboard."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import CARD_FILENAME, CARD_URL_BASE, DOMAIN

FRONTEND_DIR = Path(__file__).parent / "frontend"


async def async_register_card(hass: HomeAssistant) -> None:
    """Serve the card module and add it to every dashboard.

    Loading the card as an extra module makes it available without adding a
    dashboard resource by hand. The version in the address makes browsers
    load a new card after an update.
    """
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL_BASE, str(FRONTEND_DIR), cache_headers=False)]
    )
    frontend.add_extra_js_url(
        hass, f"{CARD_URL_BASE}/{CARD_FILENAME}?v={integration.version}"
    )
