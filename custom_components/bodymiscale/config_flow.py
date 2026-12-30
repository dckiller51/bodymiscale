"""Config flow to configure the bodymiscale integration."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, cast

import homeassistant.helpers.config_validation as cv
import probatio
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_last_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .const import (
    ALGO_S800,
    ALGO_XIAOMI,
    ALGO_XIAOMI_HOME,
    CALCULATION_MODE_OPTIONS,
    CONF_BINDKEY,
    CONF_BIRTHDAY,
    CONF_CALCULATION_MODE,
    CONF_ENTRY_TYPE,
    CONF_GENDER,
    CONF_HEIGHT,
    CONF_IMPEDANCE_MODE,
    CONF_INITIAL_WEIGHT,
    CONF_NEAREST_TOLERANCE,
    CONF_NOTIFY_DEVICE_ID,
    CONF_NOTIFY_WEIGHT_MAX,
    CONF_NOTIFY_WEIGHT_MIN,
    CONF_PROFILE_ID,
    CONF_PROFILE_METHOD,
    CONF_SENSOR_IMPEDANCE,
    CONF_SENSOR_IMPEDANCE_HIGH,
    CONF_SENSOR_IMPEDANCE_LOW,
    CONF_SENSOR_PROFILE_ID,
    CONF_SENSOR_STABILIZED,
    CONF_SENSOR_WEIGHT,
    CONF_WEIGHT_MAX,
    CONF_WEIGHT_MIN,
    CONSTRAINT_HEIGHT_MAX,
    CONSTRAINT_HEIGHT_MIN,
    CONSTRAINT_PROFILE_ID_MAX,
    CONSTRAINT_PROFILE_ID_MIN,
    CONSTRAINT_WEIGHT_MAX,
    CONSTRAINT_WEIGHT_MIN,
    DOMAIN,
    ENTRY_TYPE_SCALE,
    IMPEDANCE_MODE_DUAL,
    IMPEDANCE_MODE_NONE,
    IMPEDANCE_MODE_OPTIONS,
    IMPEDANCE_MODE_STANDARD,
    PROFILE_METHOD_ID,
    PROFILE_METHOD_NEAREST,
    PROFILE_METHOD_NONE,
    PROFILE_METHOD_NOTIFY,
    PROFILE_METHOD_OPTIONS,
    PROFILE_METHOD_WEIGHT,
)
from .models import Gender
from .s800 import (
    SERVICE_DATA_UUID,
    DecryptionError,
    decrypt,
    has_encrypted_object,
    is_s800,
    parse_bindkey,
)
from .util import as_device_list

# ---------------------------------------------------------------------------
# Schema helpers
# ---------------------------------------------------------------------------


@callback
def _get_user_schema(
    defaults: dict[str, Any] | MappingProxyType[str, Any],
) -> probatio.Schema:
    """Step 1 (config only): identity — name, birthday, gender."""
    return probatio.Schema(
        {
            probatio.Required(CONF_NAME, default=defaults.get(CONF_NAME)): str,
            probatio.Required(
                CONF_BIRTHDAY,
                description={"suggested_value": defaults.get(CONF_BIRTHDAY)},
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.DATE)
            ),
            probatio.Required(
                CONF_GENDER,
                default=defaults.get(CONF_GENDER),
            ): probatio.In({gender: gender.value for gender in Gender}),
        }
    )


@callback
def _get_modes_schema(
    defaults: dict[str, Any] | MappingProxyType[str, Any],
) -> probatio.Schema:
    """Step 2: height, calculation mode, impedance mode, profile method."""
    return probatio.Schema(
        {
            probatio.Required(
                CONF_HEIGHT,
                description={"suggested_value": defaults.get(CONF_HEIGHT)},
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    mode=selector.NumberSelectorMode.BOX,
                    min=0,
                    max=500,
                    unit_of_measurement="cm",
                )
            ),
            probatio.Required(
                CONF_CALCULATION_MODE,
                default=defaults.get(CONF_CALCULATION_MODE, "xiaomi"),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=CALCULATION_MODE_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="calculation_mode",
                )
            ),
            probatio.Required(
                CONF_IMPEDANCE_MODE,
                default=defaults.get(CONF_IMPEDANCE_MODE, IMPEDANCE_MODE_NONE),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=IMPEDANCE_MODE_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="impedance_mode",
                )
            ),
            probatio.Required(
                CONF_PROFILE_METHOD,
                default=defaults.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=PROFILE_METHOD_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="profile_method",
                )
            ),
        }
    )


def _get_sensors_schema(
    impedance_mode: str,
    profile_method: str,
    defaults: dict[str, Any],
) -> probatio.Schema:
    """Step 3: sensor selectors — dynamic based on impedance & profile modes."""
    fields: dict = {
        probatio.Required(
            CONF_SENSOR_WEIGHT,
            description={"suggested_value": defaults.get(CONF_SENSOR_WEIGHT)},
        ): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor", "input_number", "number"])
        ),
    }

    if impedance_mode == IMPEDANCE_MODE_STANDARD:
        fields[
            probatio.Required(
                CONF_SENSOR_IMPEDANCE,
                description={"suggested_value": defaults.get(CONF_SENSOR_IMPEDANCE)},
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor", "input_number", "number"])
        )

    elif impedance_mode == IMPEDANCE_MODE_DUAL:
        fields[
            probatio.Required(
                CONF_SENSOR_IMPEDANCE_LOW,
                description={
                    "suggested_value": defaults.get(CONF_SENSOR_IMPEDANCE_LOW)
                },
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor", "input_number", "number"])
        )
        fields[
            probatio.Required(
                CONF_SENSOR_IMPEDANCE_HIGH,
                description={
                    "suggested_value": defaults.get(CONF_SENSOR_IMPEDANCE_HIGH)
                },
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor", "input_number", "number"])
        )

    if profile_method == PROFILE_METHOD_ID:
        fields[
            probatio.Required(
                CONF_SENSOR_PROFILE_ID,
                description={"suggested_value": defaults.get(CONF_SENSOR_PROFILE_ID)},
            )
        ] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor", "input_number", "number"])
        )

    fields[
        probatio.Optional(
            CONF_SENSOR_STABILIZED,
            description={"suggested_value": defaults.get(CONF_SENSOR_STABILIZED)},
        )
    ] = selector.EntitySelector(selector.EntitySelectorConfig(domain=["binary_sensor"]))

    return probatio.Schema(fields)


def _get_profile_schema(
    method: str, defaults: dict[str, Any]
) -> probatio.Schema | None:
    """Step 4 (conditional): profile-specific configuration."""
    if method == PROFILE_METHOD_NONE:
        return None

    if method == PROFILE_METHOD_ID:
        return probatio.Schema(
            {
                probatio.Required(
                    CONF_PROFILE_ID,
                    description={"suggested_value": defaults.get(CONF_PROFILE_ID)},
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        mode=selector.NumberSelectorMode.BOX,
                        min=CONSTRAINT_PROFILE_ID_MIN,
                        max=CONSTRAINT_PROFILE_ID_MAX,
                        step=1,
                    )
                ),
            }
        )

    if method == PROFILE_METHOD_WEIGHT:
        return probatio.Schema(
            {
                probatio.Required(
                    CONF_WEIGHT_MIN,
                    description={"suggested_value": defaults.get(CONF_WEIGHT_MIN)},
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        mode=selector.NumberSelectorMode.BOX,
                        min=0,
                        max=999,
                        step=0.01,
                        unit_of_measurement="kg",
                    )
                ),
                probatio.Required(
                    CONF_WEIGHT_MAX,
                    description={"suggested_value": defaults.get(CONF_WEIGHT_MAX)},
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        mode=selector.NumberSelectorMode.BOX,
                        min=0,
                        max=999,
                        step=0.01,
                        unit_of_measurement="kg",
                    )
                ),
            }
        )

    if method == PROFILE_METHOD_NEAREST:
        initial_weight = defaults.get(CONF_INITIAL_WEIGHT)
        return probatio.Schema(
            {
                (
                    probatio.Required(
                        CONF_INITIAL_WEIGHT, default=float(initial_weight)
                    )
                    if initial_weight is not None
                    else probatio.Required(CONF_INITIAL_WEIGHT)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        mode=selector.NumberSelectorMode.BOX,
                        min=0,
                        max=999,
                        step=0.1,
                        unit_of_measurement="kg",
                    )
                ),
                probatio.Required(
                    CONF_NEAREST_TOLERANCE,
                    default=defaults.get(CONF_NEAREST_TOLERANCE, 5),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        mode=selector.NumberSelectorMode.BOX,
                        min=0,
                        max=99,
                        step=1,
                        unit_of_measurement="kg",
                    )
                ),
            }
        )

    if method == PROFILE_METHOD_NOTIFY:
        return probatio.Schema(
            {
                probatio.Required(
                    CONF_NOTIFY_DEVICE_ID,
                    description={
                        "suggested_value": as_device_list(
                            defaults.get(CONF_NOTIFY_DEVICE_ID)
                        )
                    },
                ): selector.DeviceSelector(
                    selector.DeviceSelectorConfig(
                        integration="mobile_app", multiple=True
                    )
                ),
                probatio.Optional(
                    CONF_NOTIFY_WEIGHT_MIN,
                    description={
                        "suggested_value": defaults.get(CONF_NOTIFY_WEIGHT_MIN)
                    },
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        mode=selector.NumberSelectorMode.BOX,
                        min=0,
                        max=999,
                        step=0.1,
                        unit_of_measurement="kg",
                    )
                ),
                probatio.Optional(
                    CONF_NOTIFY_WEIGHT_MAX,
                    description={
                        "suggested_value": defaults.get(CONF_NOTIFY_WEIGHT_MAX)
                    },
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        mode=selector.NumberSelectorMode.BOX,
                        min=0,
                        max=999,
                        step=0.1,
                        unit_of_measurement="kg",
                    )
                ),
            }
        )

    return None


def _validate_weight_range(
    weight_min: float,
    weight_max: float,
    existing_ranges: list[tuple[float, float]],
) -> str | None:
    """Validate the weight range and detect overlaps with existing entries."""
    if weight_min >= weight_max:
        return "weight_range_invalid"

    for r_min, r_max in existing_ranges:
        if weight_min < r_max and r_min < weight_max:
            return "weight_range_overlap"

    return None


def _validate_nearest(user_input: dict[str, Any], errors: dict[str, str]) -> None:
    """Validate NEAREST method fields."""
    w = user_input.get(CONF_INITIAL_WEIGHT)
    tolerance = user_input.get(CONF_NEAREST_TOLERANCE)

    if w is None:
        errors[CONF_INITIAL_WEIGHT] = "weight_range_invalid"
    else:
        try:
            value = float(w)
            if value < CONSTRAINT_WEIGHT_MIN:
                errors[CONF_INITIAL_WEIGHT] = "weight_low"
            elif value > CONSTRAINT_WEIGHT_MAX:
                errors[CONF_INITIAL_WEIGHT] = "weight_limit"
        except TypeError, ValueError:
            errors[CONF_INITIAL_WEIGHT] = "weight_range_invalid"

    if tolerance is None:
        errors[CONF_NEAREST_TOLERANCE] = "weight_range_invalid"
    else:
        try:
            tol_value = float(tolerance)
            if tol_value < 0:
                errors[CONF_NEAREST_TOLERANCE] = "weight_low"
            elif tol_value > 99:
                errors[CONF_NEAREST_TOLERANCE] = "weight_limit"
        except TypeError, ValueError:
            errors[CONF_NEAREST_TOLERANCE] = "weight_range_invalid"


def _validate_weight(
    user_input: dict, errors: dict, existing: list[tuple[float, float]]
) -> None:
    """Validate WEIGHT method fields."""
    w_min = user_input.get(CONF_WEIGHT_MIN)
    w_max = user_input.get(CONF_WEIGHT_MAX)
    if w_min is None or w_max is None:
        errors["base"] = "weight_range_invalid"
        return
    if float(w_min) < CONSTRAINT_WEIGHT_MIN:
        errors[CONF_WEIGHT_MIN] = "weight_low"
    elif float(w_min) > CONSTRAINT_WEIGHT_MAX:
        errors[CONF_WEIGHT_MIN] = "weight_limit"
    if float(w_max) < CONSTRAINT_WEIGHT_MIN:
        errors[CONF_WEIGHT_MAX] = "weight_low"
    elif float(w_max) > CONSTRAINT_WEIGHT_MAX:
        errors[CONF_WEIGHT_MAX] = "weight_limit"
    if not errors:
        err = _validate_weight_range(float(w_min), float(w_max), existing)
        if err:
            errors["base"] = err


def _validate_calculation_mode(user_input: dict, errors: dict) -> None:
    """Match the calculation mode with the scale.

    Xiaomi Home (S400 firmware) needs dual frequency; Zepp Life (Mi Scale)
    is single frequency only; S800 needs its single impedance sensor.
    Scientific works with both.
    """
    mode = user_input.get(CONF_CALCULATION_MODE)
    dual = user_input.get(CONF_IMPEDANCE_MODE) == IMPEDANCE_MODE_DUAL
    if mode == ALGO_XIAOMI_HOME and not dual:
        errors[CONF_CALCULATION_MODE] = "xiaomi_home_requires_dual"
    elif mode == ALGO_XIAOMI and dual:
        errors[CONF_CALCULATION_MODE] = "zepp_life_not_dual"
    elif mode == ALGO_S800 and (
        user_input.get(CONF_IMPEDANCE_MODE) != IMPEDANCE_MODE_STANDARD
    ):
        errors[CONF_CALCULATION_MODE] = "s800_requires_standard"


def _validate_notify(user_input: dict, errors: dict) -> None:
    """Validate NOTIFY method fields."""
    devices = as_device_list(user_input.get(CONF_NOTIFY_DEVICE_ID))
    if not devices:
        errors[CONF_NOTIFY_DEVICE_ID] = "notify_device_required"
    else:
        user_input[CONF_NOTIFY_DEVICE_ID] = devices
    w_min = user_input.get(CONF_NOTIFY_WEIGHT_MIN)
    w_max = user_input.get(CONF_NOTIFY_WEIGHT_MAX)
    if w_min is not None:
        if float(w_min) < CONSTRAINT_WEIGHT_MIN:
            errors[CONF_NOTIFY_WEIGHT_MIN] = "weight_low"
        elif float(w_min) > CONSTRAINT_WEIGHT_MAX:
            errors[CONF_NOTIFY_WEIGHT_MIN] = "weight_limit"
    if w_max is not None:
        if float(w_max) < CONSTRAINT_WEIGHT_MIN:
            errors[CONF_NOTIFY_WEIGHT_MAX] = "weight_low"
        elif float(w_max) > CONSTRAINT_WEIGHT_MAX:
            errors[CONF_NOTIFY_WEIGHT_MAX] = "weight_limit"
    if (
        not errors
        and w_min is not None
        and w_max is not None
        and float(w_min) >= float(w_max)
    ):
        errors["base"] = "weight_range_invalid"


# Keys that belong exclusively to each profile method.
_METHOD_KEYS: dict[str, list[str]] = {
    PROFILE_METHOD_ID: [CONF_SENSOR_PROFILE_ID, CONF_PROFILE_ID],
    PROFILE_METHOD_WEIGHT: [CONF_WEIGHT_MIN, CONF_WEIGHT_MAX],
    PROFILE_METHOD_NEAREST: [CONF_INITIAL_WEIGHT, CONF_NEAREST_TOLERANCE],
    PROFILE_METHOD_NOTIFY: [
        CONF_NOTIFY_DEVICE_ID,
        CONF_NOTIFY_WEIGHT_MIN,
        CONF_NOTIFY_WEIGHT_MAX,
    ],
    PROFILE_METHOD_NONE: [],
}

_IMPEDANCE_KEYS: dict[str, list[str]] = {
    IMPEDANCE_MODE_STANDARD: [CONF_SENSOR_IMPEDANCE],
    IMPEDANCE_MODE_DUAL: [CONF_SENSOR_IMPEDANCE_LOW, CONF_SENSOR_IMPEDANCE_HIGH],
    IMPEDANCE_MODE_NONE: [],
}


def _purge_other_method_keys(data: dict, keep_method: str) -> None:
    """Remove config keys that belong to profile methods other than *keep_method*."""
    for method, keys in _METHOD_KEYS.items():
        if method != keep_method:
            for key in keys:
                data.pop(key, None)


def _purge_impedance_keys(data: dict, keep_mode: str) -> None:
    """Remove config keys that belong to impedance modes other than *keep_mode*."""
    for mode, keys in _IMPEDANCE_KEYS.items():
        if mode != keep_mode:
            for key in keys:
                data.pop(key, None)


# ---------------------------------------------------------------------------
# Config flow
# ---------------------------------------------------------------------------


class BodyMiScaleFlowHandler(ConfigFlow, domain=DOMAIN):
    """Config flow for bodymiscale."""

    VERSION = 5

    def __init__(self) -> None:
        """Initialize BodyMiScaleFlowHandler."""
        super().__init__()
        self._data: dict[str, Any] = {}
        self._address = ""
        self._scale_title = ""

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        """Only user profiles have options."""
        return config_entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_SCALE

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> BodyMiScaleOptionsFlowHandler:
        """Get the options flow for this handler."""
        return BodyMiScaleOptionsFlowHandler(config_entry)

    # ── Bluetooth scale (Mijia S800) ──────────────────────────────────────

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a discovered Xiaomi device; only the S800 is supported."""
        if not is_s800(discovery_info.service_data.get(SERVICE_DATA_UUID)):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()

        self._address = discovery_info.address
        self._scale_title = f"Mijia S800 {self._address.replace(':', '')[-4:]}"
        self.context["title_placeholders"] = {"name": self._scale_title}
        return await self.async_step_scale()

    async def async_step_scale(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the bindkey and create the scale entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            bindkey, error = self._check_bindkey(user_input[CONF_BINDKEY])
            if error is None:
                return self.async_create_entry(
                    title=self._scale_title,
                    data={
                        CONF_ENTRY_TYPE: ENTRY_TYPE_SCALE,
                        CONF_ADDRESS: self._address,
                        CONF_BINDKEY: bindkey,
                    },
                )
            errors[CONF_BINDKEY] = error
        return self._show_bindkey_form("scale", self._scale_title, errors)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a changed bindkey, e.g. after pairing the scale again."""
        self._address = entry_data[CONF_ADDRESS]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new bindkey."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            bindkey, error = self._check_bindkey(user_input[CONF_BINDKEY])
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_BINDKEY: bindkey}
                )
            errors[CONF_BINDKEY] = error
        return self._show_bindkey_form("reauth_confirm", entry.title, errors)

    def _show_bindkey_form(
        self, step_id: str, name: str, errors: dict[str, str]
    ) -> ConfigFlowResult:
        return self.async_show_form(
            step_id=step_id,
            errors=errors,
            description_placeholders={"name": name},
            data_schema=cast(
                Any, probatio.Schema({probatio.Required(CONF_BINDKEY): str})
            ),
        )

    def _check_bindkey(self, value: str) -> tuple[str, str | None]:
        """Return the normalized bindkey and an error key, if any.

        The key is tested on the last frame received. Between weigh-ins the
        scale sends no encrypted data; the key is then accepted untested.
        """
        key = parse_bindkey(value)
        if key is None:
            return "", "invalid_bindkey"
        info = async_last_service_info(self.hass, self._address, connectable=False)
        data = info.service_data.get(SERVICE_DATA_UUID) if info else None
        if data is not None and has_encrypted_object(data):
            try:
                decrypt(data, key, self._address)
            except DecryptionError:
                return "", "decryption_failed"
            except ValueError:
                pass  # truncated frame: cannot test the key
        return key.hex(), None

    # ── Step 1: identity (name, birthday, gender) ─────────────────────────

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a flow initialized by the user."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                cv.date(user_input[CONF_BIRTHDAY])
            except probatio.Invalid:
                errors[CONF_BIRTHDAY] = "invalid_date"

            if not errors:
                name_input = user_input[CONF_NAME].strip()
                name_slug = slugify(name_input)

                existing_slugs = [
                    slugify(entry.data.get(CONF_NAME, ""))
                    for entry in self._async_current_entries(include_ignore=False)
                ]

                if name_slug in existing_slugs:
                    errors[CONF_NAME] = "name_already_used"

            if not errors:
                await self.async_set_unique_id(name_slug)
                self._abort_if_unique_id_configured()

                self._data = {**user_input, CONF_NAME: name_input}
                return await self.async_step_modes()

        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=cast(Any, _get_user_schema(self._data)),
        )

    # ── Step 2: modes (height, calc, impedance, profile) ──────────────────

    async def async_step_modes(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the async_step_modes step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            h = user_input[CONF_HEIGHT]
            if h > CONSTRAINT_HEIGHT_MAX:
                errors[CONF_HEIGHT] = "height_limit"
            elif h < CONSTRAINT_HEIGHT_MIN:
                errors[CONF_HEIGHT] = "height_low"
            _validate_calculation_mode(user_input, errors)

            if not errors:
                self._data.update(user_input)
                profile_method = user_input.get(
                    CONF_PROFILE_METHOD, PROFILE_METHOD_NONE
                )
                _purge_other_method_keys(self._data, profile_method)
                impedance_mode = user_input.get(
                    CONF_IMPEDANCE_MODE, IMPEDANCE_MODE_NONE
                )
                _purge_impedance_keys(self._data, impedance_mode)
                return await self.async_step_sensors()

        return self.async_show_form(
            step_id="modes",
            errors=errors,
            data_schema=cast(Any, _get_modes_schema(self._data)),
        )

    # ── Step 3: sensors (weight, impedance, profile sensor) ───────────────

    async def async_step_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle sensors selection step."""
        if user_input is not None:
            self._data.update(user_input)
            if CONF_SENSOR_STABILIZED not in user_input:
                self._data.pop(CONF_SENSOR_STABILIZED, None)

            profile_method = self._data.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE)
            if profile_method != PROFILE_METHOD_NONE:
                return await self.async_step_profile()
            return self._create_entry()

        impedance_mode = self._data.get(CONF_IMPEDANCE_MODE, IMPEDANCE_MODE_NONE)
        profile_method = self._data.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE)
        return self.async_show_form(
            step_id="sensors",
            data_schema=cast(
                Any, _get_sensors_schema(impedance_mode, profile_method, self._data)
            ),
        )

    # ── Step 4: profile-specific configuration ────────────────────────────

    async def async_step_profile(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle profile configuration step."""
        errors: dict[str, str] = {}
        method = self._data.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE)
        schema = _get_profile_schema(method, self._data)

        if schema is None:
            return self._create_entry()

        if user_input is not None:
            if method == PROFILE_METHOD_WEIGHT:
                _validate_weight(user_input, errors, self._get_existing_weight_ranges())
            elif method == PROFILE_METHOD_NEAREST:
                _validate_nearest(user_input, errors)
            elif method == PROFILE_METHOD_NOTIFY:
                _validate_notify(user_input, errors)

            if not errors:
                self._data.update(user_input)
                if method == PROFILE_METHOD_NOTIFY:
                    if CONF_NOTIFY_WEIGHT_MIN not in user_input:
                        self._data.pop(CONF_NOTIFY_WEIGHT_MIN, None)
                    if CONF_NOTIFY_WEIGHT_MAX not in user_input:
                        self._data.pop(CONF_NOTIFY_WEIGHT_MAX, None)

                return self._create_entry()

        return self.async_show_form(
            step_id="profile",
            errors=errors,
            data_schema=cast(Any, schema),
        )

    # ── Helpers ───────────────────────────────────────────────────────────

    def _create_entry(self) -> ConfigFlowResult:
        """Create the config entry."""
        return self.async_create_entry(
            title=self._data[CONF_NAME],
            data=self._data,
            options=self._data,
        )

    def _get_existing_weight_ranges(self) -> list[tuple[float, float]]:
        """Return weight ranges already configured in other entries."""
        ranges = []
        for entry in self._async_current_entries():
            opts = dict(entry.data) | dict(entry.options)
            if opts.get(CONF_PROFILE_METHOD) == PROFILE_METHOD_WEIGHT:
                w_min = opts.get(CONF_WEIGHT_MIN)
                w_max = opts.get(CONF_WEIGHT_MAX)
                if w_min is not None and w_max is not None:
                    ranges.append((float(w_min), float(w_max)))
        return ranges


# ---------------------------------------------------------------------------
# Options flow (reconfiguration — no name/birthday/gender)
# ---------------------------------------------------------------------------


class BodyMiScaleOptionsFlowHandler(OptionsFlow):
    """Options flow for bodymiscale."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry
        self._data = dict(config_entry.data) | dict(config_entry.options)
        # Silently purge last_measurement_time — managed internally since 2026.5.0
        self._data.pop("last_measurement_time", None)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle options flow init step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            h = user_input[CONF_HEIGHT]
            if h > CONSTRAINT_HEIGHT_MAX:
                errors[CONF_HEIGHT] = "height_limit"
            elif h < CONSTRAINT_HEIGHT_MIN:
                errors[CONF_HEIGHT] = "height_low"
            _validate_calculation_mode(user_input, errors)

            if not errors:
                self._data.update(user_input)
                profile_method = user_input.get(
                    CONF_PROFILE_METHOD, PROFILE_METHOD_NONE
                )
                _purge_other_method_keys(self._data, profile_method)
                impedance_mode = user_input.get(
                    CONF_IMPEDANCE_MODE, IMPEDANCE_MODE_NONE
                )
                _purge_impedance_keys(self._data, impedance_mode)
                return await self.async_step_sensors()

        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=cast(Any, _get_modes_schema(self._data)),
        )

    async def async_step_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle sensors selection step."""
        if user_input is not None:
            self._data.update(user_input)
            if CONF_SENSOR_STABILIZED not in user_input:
                self._data.pop(CONF_SENSOR_STABILIZED, None)

            profile_method = self._data.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE)
            if profile_method != PROFILE_METHOD_NONE:
                return await self.async_step_profile()
            self.hass.config_entries.async_update_entry(
                self._config_entry, data=self._data
            )
            return self.async_create_entry(data=self._data)

        impedance_mode = self._data.get(CONF_IMPEDANCE_MODE, IMPEDANCE_MODE_NONE)
        profile_method = self._data.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE)
        return self.async_show_form(
            step_id="sensors",
            data_schema=cast(
                Any, _get_sensors_schema(impedance_mode, profile_method, self._data)
            ),
        )

    async def async_step_profile(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle profile configuration step."""
        errors: dict[str, str] = {}
        method = self._data.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE)
        schema = _get_profile_schema(method, self._data)

        if schema is None:
            return self.async_create_entry(data=self._data)

        if user_input is not None:
            if method == PROFILE_METHOD_WEIGHT:
                _validate_weight(user_input, errors, self._get_other_weight_ranges())
            elif method == PROFILE_METHOD_NEAREST:
                _validate_nearest(user_input, errors)
            elif method == PROFILE_METHOD_NOTIFY:
                _validate_notify(user_input, errors)

            if not errors:
                self._data.update(user_input)
                if method == PROFILE_METHOD_NOTIFY:
                    if CONF_NOTIFY_WEIGHT_MIN not in user_input:
                        self._data.pop(CONF_NOTIFY_WEIGHT_MIN, None)
                    if CONF_NOTIFY_WEIGHT_MAX not in user_input:
                        self._data.pop(CONF_NOTIFY_WEIGHT_MAX, None)

                self.hass.config_entries.async_update_entry(
                    self._config_entry, data=self._data
                )
                return self.async_create_entry(data=self._data)

        return self.async_show_form(
            step_id="profile",
            errors=errors,
            data_schema=cast(Any, schema),
        )

    def _get_other_weight_ranges(self) -> list[tuple[float, float]]:
        """Return weight ranges from other entries."""
        current_id = self._config_entry.entry_id
        ranges = []
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.entry_id == current_id:
                continue
            opts = dict(entry.data) | dict(entry.options)
            if opts.get(CONF_PROFILE_METHOD) == PROFILE_METHOD_WEIGHT:
                w_min = opts.get(CONF_WEIGHT_MIN)
                w_max = opts.get(CONF_WEIGHT_MAX)
                if w_min is not None and w_max is not None:
                    ranges.append((float(w_min), float(w_max)))
        return ranges
