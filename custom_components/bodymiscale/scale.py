"""Bluetooth receiver and sensors for scales read directly by bodymiscale."""

import logging
from collections.abc import Callable
from typing import Any

from homeassistant.components.bluetooth import (
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_register_callback,
)
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo

from .const import (
    ATTR_LAST_MEASUREMENT_TIME,
    CONF_BINDKEY,
    CONF_ENTRY_TYPE,
    CONF_SENSOR_IMPEDANCE,
    CONF_SENSOR_WEIGHT,
    DOMAIN,
    ENTRY_TYPE_SCALE,
)
from .s800 import SERVICE_DATA_UUID, DecryptionError, S800Decoder, S800Update

_LOGGER = logging.getLogger(__name__)

# Consecutive undecryptable frames before asking for a new bindkey. A single
# one can be a corrupted advertisement.
MAX_DECRYPTION_FAILURES = 3

WEIGHT_DESCRIPTION = SensorEntityDescription(
    key=CONF_SENSOR_WEIGHT,
    translation_key="weight",
    device_class=SensorDeviceClass.WEIGHT,
    native_unit_of_measurement=UnitOfMass.KILOGRAMS,
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=2,
)
IMPEDANCE_DESCRIPTION = SensorEntityDescription(
    key=CONF_SENSOR_IMPEDANCE,
    translation_key="impedance",
    native_unit_of_measurement="Ω",
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=1,
    icon="mdi:omega",
)
HEART_RATE_DESCRIPTION = SensorEntityDescription(
    key="heart_rate",
    translation_key="heart_rate",
    native_unit_of_measurement="bpm",
    state_class=SensorStateClass.MEASUREMENT,
    icon="mdi:heart-pulse",
)
TIME_DESCRIPTION = SensorEntityDescription(
    key=ATTR_LAST_MEASUREMENT_TIME,
    translation_key="last_measurement_time",
    device_class=SensorDeviceClass.TIMESTAMP,
)


def is_scale_entry(entry: ConfigEntry) -> bool:
    """Return True if the entry is a scale, not a user profile."""
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_SCALE


class ScaleReceiver:
    """Listens to the scale and forwards its values to the sensors."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the receiver."""
        self._hass = hass
        self._entry = entry
        self.address: str = entry.data[CONF_ADDRESS]
        self._decoder = S800Decoder(
            bytes.fromhex(entry.data[CONF_BINDKEY]), self.address
        )
        self._listeners: list[Callable[[S800Update], None]] = []
        self._failures = 0
        self._registering = False

    @callback
    def async_start(self) -> None:
        """Start listening; stops when the config entry is unloaded."""
        # Bluetooth replays the last known advertisement on registration. It
        # may be a fragment of an old weigh-in, which is not a new measurement.
        self._registering = True
        try:
            self._entry.async_on_unload(
                async_register_callback(
                    self._hass,
                    self._async_on_advertisement,
                    {"address": self.address, "connectable": False},
                    BluetoothScanningMode.PASSIVE,
                )
            )
        finally:
            self._registering = False

    @callback
    def async_add_listener(self, listener: Callable[[S800Update], None]) -> None:
        """Forward new values to *listener*."""
        self._listeners.append(listener)

    @callback
    def _async_on_advertisement(
        self, service_info: BluetoothServiceInfoBleak, change: BluetoothChange
    ) -> None:
        data = service_info.service_data.get(SERVICE_DATA_UUID)
        if data is None or self._registering:
            return
        try:
            update = self._decoder.update(data, service_info.time)
        except DecryptionError:
            self._failures += 1
            _LOGGER.debug("Cannot decrypt frame from %s", self.address)
            if self._failures == MAX_DECRYPTION_FAILURES:
                _LOGGER.warning(
                    "The bindkey of the scale %s is no longer valid", self.address
                )
                self._entry.async_start_reauth(self._hass)
            return
        if update is None:
            return
        self._failures = 0
        _LOGGER.debug("Scale %s: %s", self.address, update)
        for listener in self._listeners:
            listener(update)


class ScaleSensor(RestoreSensor):
    """Base sensor for a value received from the scale."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(
        self, receiver: ScaleReceiver, title: str, description: SensorEntityDescription
    ) -> None:
        """Initialize the sensor."""
        self.entity_description = description
        self._receiver = receiver
        self._attr_unique_id = f"{receiver.address}_{description.key}"
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, receiver.address)},
            identifiers={(DOMAIN, receiver.address)},
            name=title,
            manufacturer="Xiaomi",
            model="Mijia S800",
            model_id="xiaomi.scales.ms116",
        )

    async def async_added_to_hass(self) -> None:
        """Restore the last value and start receiving."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None:
            self._attr_native_value = last.native_value
        self._receiver.async_add_listener(self._async_handle_update)

    @callback
    def _async_handle_update(self, update: S800Update) -> None:
        # Only write when the frame holds this value: bodymiscale profiles
        # count every write of the weight as a new measurement.
        if self._apply(update):
            self.async_write_ha_state()

    def _apply(self, update: S800Update) -> bool:
        """Store the new value; return True if there was one."""
        raise NotImplementedError


class ScaleWeightSensor(ScaleSensor):
    """Weight."""

    def _apply(self, update: S800Update) -> bool:
        if update.weight is None:
            return False
        self._attr_native_value = update.weight
        return True


class ScaleImpedanceSensor(ScaleSensor):
    """Estimated hand-to-foot impedance, for the S800 calculation mode."""

    def _apply(self, update: S800Update) -> bool:
        if (impedance := update.hand_to_foot_impedance) is None:
            return False
        self._attr_native_value = impedance
        return True


class ScaleHeartRateSensor(ScaleSensor):
    """Heart rate; unknown if the last weigh-in did not measure it."""

    def _apply(self, update: S800Update) -> bool:
        if not update.heart_rate_known:
            return False
        self._attr_native_value = update.heart_rate
        return True


class ScaleTimeSensor(ScaleSensor):
    """Time of the weigh-in, with the raw impedances as attributes."""

    def _apply(self, update: S800Update) -> bool:
        if update.measured_at is None:
            return False
        self._attr_native_value = update.measured_at
        attributes: dict[str, Any] = {}
        if update.impedance_low is not None:
            attributes["impedance_raw_low_frequency"] = update.impedance_low
            attributes["impedance_raw_high_frequency"] = update.impedance_high
        self._attr_extra_state_attributes = attributes
        return True


def create_scale_sensors(entry: ConfigEntry) -> list[ScaleSensor]:
    """Create the sensors of a scale entry."""
    receiver: ScaleReceiver = entry.runtime_data
    return [
        ScaleWeightSensor(receiver, entry.title, WEIGHT_DESCRIPTION),
        ScaleImpedanceSensor(receiver, entry.title, IMPEDANCE_DESCRIPTION),
        ScaleHeartRateSensor(receiver, entry.title, HEART_RATE_DESCRIPTION),
        ScaleTimeSensor(receiver, entry.title, TIME_DESCRIPTION),
    ]
