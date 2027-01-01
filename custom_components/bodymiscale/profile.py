"""Profile identification strategies for bodymiscale.

Five strategies:

  NONE    (method 0 — manual / no filter)
  ID      (method 1 — numeric profile ID from scale)
  WEIGHT  (method 2 — weight range [min, max[)
  NEAREST (method 3 — nearest current weight)
  NOTIFY  (method 4 — interactive push notification to mobile device)

For NOTIFY: when a weight change occurs the integration's
NotificationCoordinator sends an interactive push notification to the
configured mobile device(s).  The user taps their name; HA fires the standard
``mobile_app_notification_action`` event.  The coordinator routes the
confirmation to the matching NotificationFilter, discards the measurement for
the other profiles and clears the notification on the other phones.
"""

from __future__ import annotations

import json
import logging
import os
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, cast

from homeassistant.const import (
    CONF_NAME,
    STATE_HOME,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.util import slugify

from .const import (
    CONF_NEAREST_TOLERANCE,
    CONF_NOTIFY_PERSON,
    CONF_NOTIFY_WEIGHT_MAX,
    CONF_NOTIFY_WEIGHT_MIN,
    CONF_PROFILE_ID,
    CONF_PROFILE_METHOD,
    CONF_SENSOR_PROFILE_ID,
    CONF_WEIGHT_MAX,
    CONF_WEIGHT_MIN,
    DOMAIN,
    HANDLERS,
    NOTIFICATION_TAG,
    NOTIFY_DEDUP_WINDOW,
    PROFILE_METHOD_ID,
    PROFILE_METHOD_NEAREST,
    PROFILE_METHOD_NONE,
    PROFILE_METHOD_NOTIFY,
    PROFILE_METHOD_WEIGHT,
)
from .util import as_device_list

_LOGGER = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------


class ProfileFilter(ABC):
    """Decides if a weight measurement belongs to the configured user.

    Called synchronously inside an HA @callback — no I/O, no awaits.
    ``hass.states`` look-ups are fine.
    """

    @abstractmethod
    def accepts(
        self, hass: HomeAssistant, config: dict[str, Any], weight: float
    ) -> bool:
        """Return True if the measurement belongs to this user."""


# ---------------------------------------------------------------------------
# Method 0: no filter (default)
# ---------------------------------------------------------------------------


class NoFilterProfile(ProfileFilter):
    """Accept all measurements regardless of sensor data."""

    def accepts(
        self, hass: HomeAssistant, config: dict[str, Any], weight: float
    ) -> bool:
        """Return True unconditionally."""
        return True


# ---------------------------------------------------------------------------
# Method 1: numeric profile ID
# ---------------------------------------------------------------------------


class ProfileIdFilter(ProfileFilter):
    """Filter measurements by profile ID from the scale sensor."""

    def accepts(
        self, hass: HomeAssistant, config: dict[str, Any], weight: float
    ) -> bool:
        """Return True if the sensor profile ID matches the configured ID."""
        sensor_entity_id: str | None = config.get(CONF_SENSOR_PROFILE_ID)
        expected_id: int | None = config.get(CONF_PROFILE_ID)

        if not sensor_entity_id or expected_id is None:
            _LOGGER.warning(
                "Profile-ID filter: missing config (sensor=%s, id=%s) — rejected",
                sensor_entity_id,
                expected_id,
            )
            return False

        state = hass.states.get(sensor_entity_id)
        if state is None:
            _LOGGER.debug(
                "Profile-ID filter: %s not found — rejected", sensor_entity_id
            )
            return False

        try:
            current_id = int(float(state.state))
        except ValueError, TypeError:
            _LOGGER.debug(
                "Profile-ID filter: state '%s' not numeric — rejected", state.state
            )
            return False

        if current_id != int(expected_id):
            _LOGGER.debug(
                "Profile-ID filter: %s=%d ≠ expected %d — rejected",
                sensor_entity_id,
                current_id,
                int(expected_id),
            )
            return False
        return True


# ---------------------------------------------------------------------------
# Method 2: weight range [min, max[
# ---------------------------------------------------------------------------


class WeightRangeFilter(ProfileFilter):
    """Filter measurements by weight range."""

    def accepts(
        self, hass: HomeAssistant, config: dict[str, Any], weight: float
    ) -> bool:
        """Return True if weight falls within the configured range."""
        w_min: float | None = config.get(CONF_WEIGHT_MIN)
        w_max: float | None = config.get(CONF_WEIGHT_MAX)

        if w_min is None or w_max is None:
            _LOGGER.warning(
                "Weight-range filter: incomplete config (min=%s, max=%s) — rejected",
                w_min,
                w_max,
            )
            return False

        if not (float(w_min) <= weight < float(w_max)):
            _LOGGER.debug(
                "Weight-range filter: %.2f kg not in [%.2f, %.2f[ — rejected",
                weight,
                w_min,
                w_max,
            )
            return False
        return True


# ---------------------------------------------------------------------------
# Method 3: nearest current weight
# ---------------------------------------------------------------------------


class NearestWeightFilter(ProfileFilter):
    """Assign the measurement to the user whose current weight is closest."""

    def accepts(
        self, hass: HomeAssistant, config: dict[str, Any], weight: float
    ) -> bool:
        """Return True if this user's current weight is nearest to the measurement."""
        current_name = config.get(CONF_NAME)
        current_name_cf = str(current_name).casefold() if current_name else ""
        if not current_name:
            _LOGGER.warning("Nearest-weight filter: missing user name — rejected")
            return False

        domain_data = hass.data.get(DOMAIN, {})
        handlers = domain_data.get(HANDLERS, {})

        candidates: list[tuple[float, str]] = []
        current_distance: float | None = None

        for handler in handlers.values():
            handler_config = handler.config

            handler_name = handler_config.get(CONF_NAME)
            current_weight = handler.current_weight
            # Only consider handlers that have a known current weight
            if handler_name is None or current_weight is None:
                continue

            distance = abs(float(current_weight) - float(weight))
            candidates.append((distance, str(handler_name).casefold()))

            if str(handler_name).casefold() == current_name_cf:
                current_distance = distance

        if current_distance is None or not candidates:
            _LOGGER.debug(
                "Nearest-weight filter: no current weight available for %s — rejected",
                current_name,
            )
            return False

        best_distance = min(distance for distance, _name in candidates)
        tolerance = float(config.get(CONF_NEAREST_TOLERANCE, 5))
        if best_distance > tolerance:
            _LOGGER.debug(
                "Nearest-weight filter: %.2f kg outside tolerance %.2f for %s — rejected",
                weight,
                tolerance,
                current_name,
            )
            return False

        tied_names = sorted(
            name for distance, name in candidates if distance == best_distance
        )

        if current_distance != best_distance:
            _LOGGER.debug(
                "Nearest-weight filter: %.2f kg not nearest for %s (best %.2f) — rejected",
                weight,
                current_name,
                best_distance,
            )
            return False

        if current_name_cf != tied_names[0]:
            _LOGGER.debug(
                "Nearest-weight filter: tie broken in favor of %s — rejected for %s",
                tied_names[0],
                current_name,
            )
            return False

        return True


# ---------------------------------------------------------------------------
# Method 4: interactive mobile notification
# ---------------------------------------------------------------------------


class NotificationFilter(ProfileFilter):
    """Accept a measurement once the user has tapped the notification.

    The flag is set by NotificationCoordinator.confirm() and consumed (reset)
    here on the first accepts() call that returns True.
    One tap = one accepted measurement.
    """

    def __init__(self) -> None:
        self._confirmed: bool = False

    def confirm(self) -> None:
        """Mark this filter as confirmed when the user taps their name."""
        self._confirmed = True

    def is_confirmed(self) -> bool:
        """Return True if confirmation is pending without consuming it."""
        return self._confirmed

    def reset(self) -> None:
        """Drop a confirmation that will not be used (measurement discarded)."""
        self._confirmed = False

    def accepts(
        self, hass: HomeAssistant, config: dict[str, Any], weight: float
    ) -> bool:
        """Return True if the user has confirmed via notification."""
        if self._confirmed:
            self._confirmed = False  # consume — one tap, one measurement
            return True
        _LOGGER.debug("Notification filter: no pending confirmation — rejected")
        return False


# ---------------------------------------------------------------------------
# NotificationCoordinator — domain-level singleton
# ---------------------------------------------------------------------------


class NotificationCoordinator:
    """Sends interactive push notifications and routes action events.

    Lifecycle
    ---------
    One instance is created in async_setup_entry when the first NOTIFY entry
    is set up, and stored in hass.data[DOMAIN]["notification_coordinator"].
    It is unloaded when the last NOTIFY entry is removed.

    Flow
    ----
    1. BodyScaleMetricsHandler detects a weight change and calls
       coordinator.async_notify(weight).
    2. The coordinator sends a notification to each configured mobile device
       with one action button per user registered on that device.  Every
       notification profile requests it for the same measurement, so
       identical requests are sent only once (NOTIFY_DEDUP_WINDOW).
    3. The user taps their name → HA fires mobile_app_notification_action.
    4. _on_notification_action() confirms the matching profile and replays
       its pending measurement.  The measurement is discarded for every other
       profile (one measurement = one user) and the notification is cleared
       on the other phones.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        # entry_id → (user_name, NotificationFilter, device_ids, handler)
        self._entries: dict[str, tuple[str, NotificationFilter, list[str], Any]] = {}
        # (weight, monotonic time) of the last notification request.
        self._last_request: tuple[float, float] | None = None
        # Notify services that received the current notification.
        self._notified_services: set[str] = set()
        self._remove_listener = hass.bus.async_listen(
            "mobile_app_notification_action",
            self._on_notification_action,
        )

    def register(
        self,
        entry_id: str,
        user_name: str,
        notify_filter: NotificationFilter,
        device_ids: str | Sequence[str],
        handler: Any,
    ) -> None:
        """Register a config entry with its metrics handler.

        ``device_ids`` is the list of mobile devices that receive the
        notification for this user (a single id is still accepted).

        The handler reference is needed so the coordinator can call
        ``handler.accept_pending_measurement()`` after the user confirms
        their identity via the interactive notification.
        """
        devices = as_device_list(device_ids)
        self._entries[entry_id] = (user_name, notify_filter, devices, handler)
        _LOGGER.debug(
            "NotificationCoordinator: registered entry '%s' (devices=%s)",
            user_name,
            devices,
        )

    def unregister(self, entry_id: str) -> None:
        """Remove a config entry."""
        self._entries.pop(entry_id, None)

    def has_entries(self) -> bool:
        """Return True if at least one entry is still registered."""
        return bool(self._entries)

    def unload(self) -> None:
        """Remove the global event listener and clear entries."""
        self._remove_listener()
        self._entries.clear()

    async def _get_notify_translations(self, language: str) -> dict[str, Any]:
        """Load notify translations from the translation file."""
        translations_dir = os.path.join(os.path.dirname(__file__), "translations")

        for lang in (language, "en"):
            path = os.path.join(translations_dir, f"{lang}.json")
            if os.path.exists(path):
                try:

                    def _load(p: str = path) -> dict[str, Any]:
                        with open(p, encoding="utf-8") as f:
                            return cast(dict[str, Any], json.load(f))

                    data: dict[str, Any] = cast(
                        dict[str, Any], await self._hass.async_add_executor_job(_load)
                    )
                    notify: dict[str, Any] = data.get("common", {})
                    if notify:
                        return dict(notify)
                except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
                    _LOGGER.debug("Failed to load translations for lang=%s", lang)
        return {}

    async def async_notify(self, weight: float) -> None:
        """Send an interactive notification to all registered devices.

        Each device receives a single notification listing the names of all
        users registered on it.  A user registered on several devices
        appears on each of them.
        """
        if not self._entries:
            return

        # Each notification profile calls this for the same measurement.
        # Checked before any await so concurrent calls are deduplicated too.
        now = time.monotonic()
        if (
            self._last_request is not None
            and self._last_request[0] == weight
            and now - self._last_request[1] < NOTIFY_DEDUP_WINDOW
        ):
            _LOGGER.debug(
                "NotificationCoordinator: %.2f kg already notified — skipped",
                weight,
            )
            return
        self._last_request = (weight, now)

        # Group by device so users on the same phone share one notification.
        by_device: dict[str, list[tuple[str, str]]] = defaultdict(list)
        candidates: list[tuple[str, str, list[str], Mapping[str, Any]]] = []
        for entry_id, (name, _, device_ids, _handler) in self._entries.items():
            # Weight pre-filter — if configured, only include if within the range.
            entry_config = _handler.config
            w_min = entry_config.get(CONF_NOTIFY_WEIGHT_MIN)
            w_max = entry_config.get(CONF_NOTIFY_WEIGHT_MAX)
            if (
                w_min is not None
                and w_max is not None
                and not (float(w_min) <= weight < float(w_max))
            ):
                _LOGGER.debug(
                    "NotificationCoordinator: '%s' excluded by weight pre-filter "
                    "(%.2f not in [%.2f, %.2f[)",
                    name,
                    weight,
                    w_min,
                    w_max,
                )
                continue
            candidates.append((entry_id, name, device_ids, entry_config))

        # Presence filter — only offer the profiles of people who are home.
        present = [c for c in candidates if self._is_home(c[0], c[1], c[3])]
        if candidates and not present:
            # Nobody linked is home (e.g. a tracking delay): notify everyone
            # rather than lose the measurement.
            _LOGGER.debug(
                "NotificationCoordinator: nobody is home — notifying all users"
            )
            present = candidates
        for entry_id, name, device_ids, _ in present:
            for device_id in device_ids:
                by_device[device_id].append((entry_id, name))

        if not by_device:
            _LOGGER.debug(
                "NotificationCoordinator: no users match weight %.2f — "
                "no notification sent",
                weight,
            )
            return

        notify_t = await self._get_notify_translations(self._hass.config.language)
        title = notify_t.get("weighing_title", "Bodymiscale — Who is weighing?")
        message_tpl = notify_t.get(
            "weighing_message", "New measurement: {weight:.1f} kg"
        )

        try:
            message = message_tpl.format(weight=weight)
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            _LOGGER.debug("Failed to format notification message: %s", message_tpl)
            message = f"New measurement: {weight:.1f} kg"

        self._notified_services = set()
        for device_id, entry_names in by_device.items():
            service_name = await self._resolve_notify_service(device_id)
            if service_name is None:
                _LOGGER.warning(
                    "NotificationCoordinator: cannot resolve notify service for "
                    "device_id=%s — skipping",
                    device_id,
                )
                continue

            actions = [
                {"action": name.upper(), "title": name} for _, name in entry_names
            ]

            await self._hass.services.async_call(
                "notify",
                service_name,
                {
                    "title": title,
                    "message": message,
                    "data": {
                        "tag": NOTIFICATION_TAG,
                        "actions": actions,
                        # On iOS the actions appear as buttons; on Android as
                        # inline reply options.  Both use the same format.
                    },
                },
            )
            self._notified_services.add(service_name)
            _LOGGER.debug(
                "NotificationCoordinator: sent to %s — actions: %s",
                service_name,
                [a["title"] for a in actions],
            )

    def _is_home(self, entry_id: str, name: str, config: Mapping[str, Any]) -> bool:
        """Return False only if the profile's linked person is known to be away.

        No linked person, an entity that does not exist, and an unknown or
        unavailable state all count as home, so a measurement is never lost
        because of tracking.
        """
        entity_id = config.get(CONF_NOTIFY_PERSON)
        if not entity_id:
            return True
        state = self._hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return True
        if state.state == STATE_HOME:
            return True
        _LOGGER.debug(
            "NotificationCoordinator: '%s' (%s) excluded — %s is %s",
            name,
            entry_id,
            entity_id,
            state.state,
        )
        return False

    async def _resolve_notify_service(self, device_id: str) -> str | None:
        """Return the notify service name for a mobile_app device_id.

        mobile_app registers one notify target per Companion App, named after
        the device name the app registered (``device_name`` in its config
        entry), and the notify integration turns it into the service
        ``slugify("mobile_app_" + device_name)``. iOS names a phone
        "Alice’s iPhone" by default: the service is then
        ``mobile_app_alices_iphone``.

        Candidates, in order: the name registered by the Companion App, the
        device name in Home Assistant (same value unless the app re-registered
        under another name), then the raw ``mobile_app`` identifier. Only an
        exact service name is accepted, so a phone can never be matched to
        another user's notify service.
        """
        # A device belongs to a single config entry since Home Assistant
        # 2026.9: this helper returns the Companion App's entry and also
        # resolves device ids stored before that change.
        device, entry = dr.async_get_device_and_config_entry_for_domain(
            self._hass, device_id, domain="mobile_app"
        )
        if device is None:
            _LOGGER.warning(
                "NotificationCoordinator: device_id=%s not found in registry",
                device_id,
            )
            return None

        names: list[str] = []
        if entry is not None and (registered := entry.data.get("device_name")):
            names.append(registered)
        if device.name:
            names.append(device.name)

        candidates: list[str] = []
        for name in names:
            candidate = slugify(f"mobile_app_{name}")
            if candidate not in candidates:
                candidates.append(candidate)
        for domain, identifier in device.identifiers:
            if domain == "mobile_app":
                candidate = f"mobile_app_{identifier}"
                if candidate not in candidates:
                    candidates.append(candidate)

        for candidate in candidates:
            if self._hass.services.has_service("notify", candidate):
                _LOGGER.debug(
                    "NotificationCoordinator: resolved notify.%s for device '%s'",
                    candidate,
                    device.name,
                )
                return candidate

        _LOGGER.warning(
            "NotificationCoordinator: no notify service found for device '%s' "
            "(id=%s). Expected %s. Ensure the Home Assistant Companion App is "
            "installed and the device is registered, and check Developer Tools "
            "> Actions > notify.* for the service name.",
            device.name,
            device_id,
            " or ".join(f"notify.{c}" for c in candidates) or "a mobile_app service",
        )
        return None

    @callback
    def _on_notification_action(self, event: Event) -> None:
        """Route mobile_app_notification_action to the matching handler.

        This method is a @callback — it runs in the HA event loop thread,
        making it safe to call other @callback methods and schedule coroutines
        via hass.async_create_task().

        Flow:
        1. confirm() arms the NotificationFilter flag.
        2. accept_pending_measurement() replays the stored weight — it is a
           plain method (not a coroutine) so it can be called directly here.
        3. The measurement is discarded for the other profiles, so a second
           tap on another phone cannot assign it to a second user.
        4. The notification is cleared on the other phones.
        """
        action: str = event.data.get("action", "")

        for entry_id, (name, notify_filter, _, handler) in self._entries.items():
            if action.upper() != name.upper():
                continue
            if not handler.has_pending_measurement:
                # Already claimed by another user (tapped on another phone)
                # or expired. Do not arm the filter: a leftover confirmation
                # would accept the next measurement's impedance unprompted.
                _LOGGER.debug(
                    "NotificationCoordinator: action '%s' ignored — no pending "
                    "measurement (already confirmed by another user or expired)",
                    action,
                )
                return
            _LOGGER.debug(
                "NotificationCoordinator: action '%s' → entry '%s' confirmed",
                action,
                name,
            )
            notify_filter.confirm()
            handler.accept_pending_measurement()
            for other_id, (_, _, _, other_handler) in self._entries.items():
                if other_id != entry_id:
                    other_handler.discard_pending_measurement()
            self._clear_notifications()
            return

        _LOGGER.debug(
            "NotificationCoordinator: action '%s' did not match any user", action
        )

    @callback
    def _clear_notifications(self) -> None:
        """Remove the "who is weighing?" notification from every phone."""
        services, self._notified_services = self._notified_services, set()
        for service_name in services:
            self._hass.async_create_task(
                self._hass.services.async_call(
                    "notify",
                    service_name,
                    {
                        "message": "clear_notification",
                        "data": {"tag": NOTIFICATION_TAG},
                    },
                )
            )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_FILTERS: dict[str, type[ProfileFilter]] = {
    PROFILE_METHOD_NONE: NoFilterProfile,
    PROFILE_METHOD_ID: ProfileIdFilter,
    PROFILE_METHOD_WEIGHT: WeightRangeFilter,
    PROFILE_METHOD_NEAREST: NearestWeightFilter,
    PROFILE_METHOD_NOTIFY: NotificationFilter,
}


def build_profile_filter(config: dict[str, Any]) -> ProfileFilter:
    """Instantiate the appropriate ProfileFilter for the given config."""
    method: str = config.get(CONF_PROFILE_METHOD, PROFILE_METHOD_NONE)
    filter_cls = _FILTERS.get(method, NoFilterProfile)
    return filter_cls()
