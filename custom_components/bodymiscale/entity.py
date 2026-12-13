"""Bodymiscale entity module."""

from typing import Any

from homeassistant.const import CONF_NAME
from homeassistant.helpers import typing as ha_typing
from homeassistant.helpers.device_registry import (
    ChildDeviceInfo,
    DeviceEntryType,
    DeviceInfo,
)
from homeassistant.helpers.entity import Entity, EntityDescription

from .const import DOMAIN, VERSION
from .metrics import BodyScaleMetricsHandler


def _undefined_sentinel() -> Any:
    """Return Home Assistant's "not set" sentinel.

    It is Undefined since Home Assistant 2026.12 and UNDEFINED before. The
    old alias still works but logs a deprecation warning until it is removed
    in 2027.12, so it is only read on HA < 2026.12, where Undefined does not
    exist yet.
    """
    sentinel = getattr(ha_typing, "Undefined", None)
    return sentinel if sentinel is not None else ha_typing.UNDEFINED


_UNDEFINED = _undefined_sentinel()


class BodyScaleBaseEntity(Entity):
    """Body scale base entity."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(
        self,
        handler: BodyScaleMetricsHandler,
        entity_description: EntityDescription | None = None,
    ):
        """Initialize the entity."""
        super().__init__()
        self._handler = handler
        if entity_description:
            self.entity_description = entity_description
        elif not hasattr(self, "entity_description"):
            raise ValueError(
                '"entity_description" must be either set as class variable or passed on init!'
            )

        if not self.entity_description.key:
            raise ValueError('"entity_description.key" must be either set!')

        name = handler.config[CONF_NAME]
        self._attr_unique_id = "_".join([DOMAIN, name, self.entity_description.key])

        if self.entity_description.name is _UNDEFINED:
            # Normal sensor — let HA resolve the name via translation_key
            pass
        else:
            # Main umbrella entity — use the profile name directly
            self._attr_name = (
                self._handler.config[CONF_NAME].replace("_", " ").capitalize()
            )
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            name=self._handler.config[CONF_NAME],
            sw_version=VERSION,
            identifiers={(DOMAIN, self._handler.config_entry_id)},
        )

    @property
    def device_info(self) -> DeviceInfo | ChildDeviceInfo | None:
        """Return device info only when bound to a config entry platform."""
        if self.platform is None or self.platform.config_entry is None:
            return None
        return self._attr_device_info
