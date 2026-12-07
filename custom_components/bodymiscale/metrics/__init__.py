"""Metrics handler for bodymiscale."""

import logging
import time
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfMass,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import MassConverter

from ..const import (
    CONF_BIRTHDAY,
    CONF_GENDER,
    CONF_HEIGHT,
    CONF_IMPEDANCE_MODE,
    CONF_INITIAL_WEIGHT,
    CONF_PROFILE_METHOD,
    CONF_SCALE,
    CONF_SENSOR_IMPEDANCE,
    CONF_SENSOR_IMPEDANCE_HIGH,
    CONF_SENSOR_IMPEDANCE_LOW,
    CONF_SENSOR_STABILIZED,
    CONF_SENSOR_WEIGHT,
    CONSTRAINT_IMPEDANCE_MAX,
    CONSTRAINT_IMPEDANCE_MIN,
    CONSTRAINT_WEIGHT_MAX,
    CONSTRAINT_WEIGHT_MIN,
    DUAL_IMPEDANCE_WINDOW,
    IMPEDANCE_MODE_DUAL,
    IMPEDANCE_MODE_NONE,
    IMPEDANCE_MODE_STANDARD,
    PENDING_MEASUREMENT_TIMEOUT,
    PROBLEM_NONE,
    PROFILE_METHOD_NEAREST,
    STABILIZED_MEASUREMENT_WINDOW,
    STABILIZED_NOTIFY_DELAY,
)
from ..models import Gender, Metric
from ..profile import (
    NotificationCoordinator,
    NotificationFilter,
    ProfileFilter,
    build_profile_filter,
)
from ..util import get_age
from .body_score import get_body_score
from .impedance import (
    get_bcm,
    get_body_type,
    get_bone_mass,
    get_ecw,
    get_ecw_tbw_ratio,
    get_fat_mass_to_ideal_weight,
    get_fat_percentage,
    get_icw,
    get_lbm,
    get_metabolic_age,
    get_muscle_mass,
    get_protein_percentage,
    get_skeletal_muscle_mass,
    get_water_percentage,
    is_xiaomi_home,
)
from .scale import Scale
from .weight import get_bmi, get_bmr, get_visceral_fat

_LOGGER = logging.getLogger(__name__)

# Mass units accepted for the weight sensor, keyed by lower-cased spelling.
# Includes Home Assistant's own units plus common variants found in template
# sensors ("lbs", "Kg", "pounds"…), which HA itself would not convert.
_MASS_UNITS: dict[str, str] = {
    **{str(unit).lower(): unit for unit in MassConverter.VALID_UNITS if unit},
    "kgs": UnitOfMass.KILOGRAMS,
    "kilo": UnitOfMass.KILOGRAMS,
    "kilos": UnitOfMass.KILOGRAMS,
    "kilogram": UnitOfMass.KILOGRAMS,
    "kilograms": UnitOfMass.KILOGRAMS,
    "lbs": UnitOfMass.POUNDS,
    "pound": UnitOfMass.POUNDS,
    "pounds": UnitOfMass.POUNDS,
    "stone": UnitOfMass.STONES,
    "stones": UnitOfMass.STONES,
}


@dataclass
class MetricInfo:
    """Metric info."""

    depends_on: list[Metric]
    calculate: Callable[
        [Mapping[str, Any], Mapping[Metric, StateType | datetime]], StateType
    ]
    depended_by: list[Metric] = field(default_factory=list, init=False)


# Dependency graph.
# Note: LBM and METABOLIC_AGE do not list IMPEDANCE in their dependencies because
# impedance availability verification is done in _recalculate_metric.
_METRIC_DEPS: dict[Metric, MetricInfo] = {
    Metric.STATUS: MetricInfo([], lambda c, s: None),
    Metric.AGE: MetricInfo([], lambda c, s: None),
    Metric.WEIGHT: MetricInfo([], lambda c, s: None),
    Metric.IMPEDANCE: MetricInfo([], lambda c, s: None),
    Metric.IMPEDANCE_LOW: MetricInfo([], lambda c, s: None),
    Metric.IMPEDANCE_HIGH: MetricInfo([], lambda c, s: None),
    Metric.LAST_MEASUREMENT_TIME: MetricInfo([], lambda c, s: None),
    # Weight only
    Metric.BMI: MetricInfo([Metric.WEIGHT], get_bmi),
    Metric.BMR: MetricInfo([Metric.AGE, Metric.WEIGHT], get_bmr),
    Metric.VISCERAL_FAT: MetricInfo([Metric.AGE, Metric.WEIGHT], get_visceral_fat),
    # Impedance required (verification in _recalculate_metric)
    Metric.LBM: MetricInfo([Metric.AGE, Metric.WEIGHT], get_lbm),
    Metric.FAT_PERCENTAGE: MetricInfo(
        [Metric.AGE, Metric.WEIGHT, Metric.LBM], get_fat_percentage
    ),
    Metric.WATER_PERCENTAGE: MetricInfo([Metric.FAT_PERCENTAGE], get_water_percentage),
    Metric.BONE_MASS: MetricInfo([Metric.LBM], get_bone_mass),
    Metric.MUSCLE_MASS: MetricInfo(
        [Metric.WEIGHT, Metric.FAT_PERCENTAGE, Metric.BONE_MASS], get_muscle_mass
    ),
    Metric.METABOLIC_AGE: MetricInfo([Metric.WEIGHT, Metric.AGE], get_metabolic_age),
    Metric.PROTEIN_PERCENTAGE: MetricInfo(
        [Metric.WEIGHT, Metric.MUSCLE_MASS, Metric.WATER_PERCENTAGE],
        get_protein_percentage,
    ),
    Metric.FAT_MASS_2_IDEAL_WEIGHT: MetricInfo(
        [Metric.WEIGHT, Metric.FAT_PERCENTAGE, Metric.AGE],
        get_fat_mass_to_ideal_weight,
    ),
    Metric.BODY_TYPE: MetricInfo(
        [Metric.MUSCLE_MASS, Metric.FAT_PERCENTAGE, Metric.AGE],
        get_body_type,
    ),
    # dual-frequency metrics
    # These require dual-frequency mode (IMPEDANCE_LOW + IMPEDANCE_HIGH)
    # Metric.ECW, Metric.ICW and ECW_TBW_RATIO depend on WEIGHT and FAT_PERCENTAGE
    # because they use TBW for compartments instead of WATER_PERCENTAGE (Standard TBW).
    Metric.ECW: MetricInfo(
        [
            Metric.WEIGHT,
            Metric.FAT_PERCENTAGE,
            Metric.IMPEDANCE_LOW,
            Metric.IMPEDANCE_HIGH,
        ],
        get_ecw,
    ),
    Metric.ICW: MetricInfo([Metric.WEIGHT, Metric.FAT_PERCENTAGE, Metric.ECW], get_icw),
    Metric.ECW_TBW_RATIO: MetricInfo(
        [Metric.WEIGHT, Metric.FAT_PERCENTAGE, Metric.ECW], get_ecw_tbw_ratio
    ),
    Metric.BCM: MetricInfo([Metric.ICW], get_bcm),
    Metric.SKELETAL_MUSCLE_MASS: MetricInfo(
        [Metric.AGE, Metric.IMPEDANCE_LOW, Metric.IMPEDANCE_HIGH],
        get_skeletal_muscle_mass,
    ),
    # ── Body score ───────────────────────────────────────────────────────────
    Metric.BODY_SCORE: MetricInfo(
        [
            Metric.BMI,
            Metric.FAT_PERCENTAGE,
            Metric.AGE,
            Metric.MUSCLE_MASS,
            Metric.WATER_PERCENTAGE,
            Metric.WEIGHT,
            Metric.BONE_MASS,
            Metric.BMR,
            Metric.VISCERAL_FAT,
            Metric.PROTEIN_PERCENTAGE,
        ],
        get_body_score,
    ),
}


# Raw sensor readings — stored without TTL so they remain available until the
# next valid measurement. This is required by the notification flow: the user
# may confirm their identity several minutes after the scale fires, and both
# weight and impedance must still be present for BIA metrics to be calculated.
_SOURCE_METRICS: frozenset[Metric] = frozenset(
    {
        Metric.AGE,
        Metric.STATUS,
        Metric.WEIGHT,
        Metric.IMPEDANCE,
        Metric.IMPEDANCE_LOW,
        Metric.IMPEDANCE_HIGH,
        Metric.LAST_MEASUREMENT_TIME,
    }
)


class _MetricsStore(MutableMapping):
    """Unified metric store with two retention policies.

    Source metrics (weight, impedance, age, timestamp, status) are kept
    indefinitely — they are only replaced by a newer valid reading.

    Derived metrics (BMI, fat%, muscle mass, score…) expire after ``ttl``
    seconds so that stale calculated values are not served if the sensors
    go silent.
    """

    def __init__(self, ttl: float) -> None:
        self._ttl = ttl
        self._sources: dict[Metric, StateType | datetime] = {}
        # Derived metrics stored as (value, monotonic insertion timestamp).
        self._derived: dict[Metric, tuple[StateType | datetime, float]] = {}

    # ── MutableMapping interface ──────────────────────────────────────────

    def __setitem__(self, key: Metric, value: StateType | datetime) -> None:
        if key in _SOURCE_METRICS:
            self._sources[key] = value
        else:
            self._derived[key] = (value, time.monotonic())

    def __getitem__(self, key: Metric) -> StateType | datetime:
        if key in _SOURCE_METRICS:
            return self._sources[key]
        entry = self._derived.get(key)
        if entry is None:
            raise KeyError(key)
        value, ts = entry
        if time.monotonic() - ts > self._ttl:
            del self._derived[key]
            raise KeyError(key)
        return value

    def __delitem__(self, key: Metric) -> None:
        if key in _SOURCE_METRICS:
            del self._sources[key]
        else:
            del self._derived[key]

    def __iter__(self) -> Iterator[Metric]:
        self._evict_expired()
        return iter(set(self._sources) | set(self._derived))

    def __len__(self) -> int:
        self._evict_expired()
        return len(self._sources) + len(self._derived)

    def __contains__(self, key: object) -> bool:
        if key in _SOURCE_METRICS:
            return key in self._sources
        if not isinstance(key, Metric):
            return False
        entry = self._derived.get(key)
        if entry is None:
            return False
        _, ts = entry
        if time.monotonic() - ts > self._ttl:
            del self._derived[key]
            return False
        return True

    # ── Helpers ──────────────────────────────────────────────────────────

    def _evict_expired(self) -> None:
        """Remove expired derived entries (called on iteration)."""
        now = time.monotonic()
        expired = [k for k, (_, ts) in self._derived.items() if now - ts > self._ttl]
        for k in expired:
            del self._derived[k]


class BodyScaleMetricsHandler:
    """Handles metric propagation for a single body scale profile."""

    # last_measurement_time tracking, see _init_measurement_tracking
    _stabilized_stamp_cancel: CALLBACK_TYPE | None
    _weight_accepted_at: float | None
    _known_weight: float | None
    _held_weight: tuple[State, float] | None
    _fresh_impedance_at: float | None
    _stabilized_on_at: float | None
    _stabilized_from_off: bool
    _last_impedance_raw: dict[str, str]

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        config_entry_id: str,
    ) -> None:
        self._hass = hass
        self._config_entry_id = config_entry_id
        self._config: dict[str, Any] = {
            **config,
            CONF_GENDER: Gender(config[CONF_GENDER]),
        }
        self._config[CONF_SCALE] = Scale(
            self._config[CONF_HEIGHT], self._config[CONF_GENDER]
        )

        self._name: str = config.get("name", config_entry_id)
        self._profile_filter: ProfileFilter = build_profile_filter(self._config)
        self._notification_coordinator: NotificationCoordinator | None = None

        self._pending_weight: float | None = None
        self._pending_state: State | None = None
        # Impedance read while no user has confirmed yet: value and the
        # monotonic time it was received, replayed after confirmation.
        self._pending_impedance: dict[Metric, tuple[float, float]] = {}
        self._replaying: bool = False
        self._pending_timeout_cancel: CALLBACK_TYPE | None = None
        # Notification mode + stabilized sensor: the notification is sent on
        # the stabilized OFF→ON transition instead of on every weight write.
        self._stabilized_trigger: bool = False
        self._stabilized_notify_cancel: CALLBACK_TYPE | None = None
        self._init_measurement_tracking()
        # Unknown weight units already reported, so the warning is logged once.
        self._warned_units: set[str] = set()
        # filled after HA starts
        self._sensors_set: frozenset[str] = frozenset()

        # _last_accepted_weight tracks the weight accepted in the current
        # measurement cycle. Used to validate impedance for weight-based
        # filters without relying on the stored metric (which could be from
        # a previous session and belong to a different user).
        self._last_accepted_weight: float | None = None

        # Monotonic time at which each impedance reading was accepted, used to
        # pair the two dual-frequency readings of the same measurement.
        self._impedance_received_at: dict[Metric, float] = {}

        # True only while the initial sensor-state replay runs in
        # _setup_listeners (HA restart / entry reload). Suppresses side
        # effects meant only for a genuinely new measurement (see NOTIFY
        # branch in _process_weight).
        self._bootstrapping: bool = False

        self._available_metrics: MutableMapping[Metric, StateType | datetime] = (
            _MetricsStore(ttl=60)
        )

        # Sensor problems: { "weight": "high", "impedance": "unavailable", ... }
        self._sensor_problems: dict[str, str] = {}

        self._subscribers: dict[
            Metric, list[Callable[[StateType | datetime], None]]
        ] = {}

        # Build the dependency graph
        self._dependencies: dict[Metric, MetricInfo] = {
            key: MetricInfo(
                depends_on=list(value.depends_on),
                calculate=value.calculate,
            )
            for key, value in _METRIC_DEPS.items()
        }
        # Depending on impedance mode PROTEIN_PERCENTAGE, BMR and METABOLIC_AGE can depend
        # additionally on LBM and BODY_SCORE can depend additionally on SKELETAL_MUSCLE_MASS
        impedance_mode = self._config.get(CONF_IMPEDANCE_MODE, "none")
        if impedance_mode in (IMPEDANCE_MODE_STANDARD, IMPEDANCE_MODE_DUAL):
            self._dependencies[Metric.PROTEIN_PERCENTAGE].depends_on.append(Metric.LBM)
        if impedance_mode == IMPEDANCE_MODE_DUAL:
            self._dependencies[Metric.BMR].depends_on.append(Metric.LBM)
            self._dependencies[Metric.METABOLIC_AGE].depends_on.append(Metric.LBM)
            self._dependencies[Metric.BODY_SCORE].depends_on.append(
                Metric.SKELETAL_MUSCLE_MASS
            )
        if is_xiaomi_home(self._config):
            # The firmware visceral fat regression reads both impedances, and
            # its skeletal muscle regression reads the weight.
            self._dependencies[Metric.VISCERAL_FAT].depends_on.extend(
                [Metric.IMPEDANCE_LOW, Metric.IMPEDANCE_HIGH]
            )
            self._dependencies[Metric.SKELETAL_MUSCLE_MASS].depends_on.append(
                Metric.WEIGHT
            )
        for key, value in self._dependencies.items():
            for dep in value.depends_on:
                self._dependencies[dep].depended_by.append(key)
        # Metrics computed as soon as the weight arrives. A metric that needs
        # impedance in this configuration (e.g. BMR from LBM in dual mode)
        # must wait for the impedance pass; otherwise it would be computed
        # from the previous measurement's values and never refreshed.
        self._weight_only_metrics: frozenset[Metric] = frozenset(
            metric
            for metric in self._WEIGHT_ONLY_METRICS
            if set(self._dependencies[metric].depends_on) <= {Metric.WEIGHT, Metric.AGE}
        )

        if self._config.get(CONF_PROFILE_METHOD) == PROFILE_METHOD_NEAREST:
            initial_weight = self._config.get(CONF_INITIAL_WEIGHT)
            if initial_weight is not None:
                bootstrap_weight = float(initial_weight)
                self._last_accepted_weight = bootstrap_weight
                self._update_available_metric(Metric.WEIGHT, bootstrap_weight)

        sensors, stabilized_id = self._collect_sensors(impedance_mode)
        self._sensors_set = frozenset(sensors)
        self._last_reported_ts: dict[str, float] = {}
        self._remove_listener: CALLBACK_TYPE | None = None
        self._setup_listeners(sensors, stabilized_id)

    def _collect_sensors(self, impedance_mode: str) -> tuple[list[str], str | None]:
        """Return the source sensors to track and the stabilized sensor id."""
        sensors = [self._config[CONF_SENSOR_WEIGHT]]

        # Subscribe to sensors based on impedance mode
        if (
            impedance_mode == IMPEDANCE_MODE_STANDARD
            and CONF_SENSOR_IMPEDANCE in self._config
        ):
            sensors.append(self._config[CONF_SENSOR_IMPEDANCE])
        elif impedance_mode == IMPEDANCE_MODE_DUAL:
            if CONF_SENSOR_IMPEDANCE_LOW in self._config:
                sensors.append(self._config[CONF_SENSOR_IMPEDANCE_LOW])
            if CONF_SENSOR_IMPEDANCE_HIGH in self._config:
                sensors.append(self._config[CONF_SENSOR_IMPEDANCE_HIGH])

        # Stabilized binary sensor: only needs state_changed, not state_reported
        stabilized_id: str | None = self._config.get(CONF_SENSOR_STABILIZED)
        if stabilized_id:
            sensors.append(stabilized_id)

        return sensors, stabilized_id

    def _setup_listeners(self, sensors: list[str], stabilized_id: str | None) -> None:
        """Subscribe to state_changed and state_reported for measurement sensors."""
        measurement_sensors = [s for s in sensors if s != stabilized_id]
        impedance_sensors = {
            self._config[key]
            for key in (
                CONF_SENSOR_IMPEDANCE,
                CONF_SENSOR_IMPEDANCE_LOW,
                CONF_SENSOR_IMPEDANCE_HIGH,
            )
            if self._config.get(key)
        }
        _LOGGER.debug(
            "[%s] subscribing to state_changed+state_reported for %s",
            self._name,
            measurement_sensors,
        )

        @callback
        def _on_state_change(event: Event[EventStateChangedData]) -> None:
            """Handle state_changed — fires when value actually changes."""
            new_state = event.data.get("new_state")
            entity_id = event.data.get("entity_id")
            _LOGGER.debug("[%s][state_changed] received: %s", self._name, entity_id)
            if entity_id is None or new_state is None:
                return
            ts = new_state.last_reported.timestamp()
            if self._last_reported_ts.get(entity_id) == ts:
                return
            self._last_reported_ts[entity_id] = ts
            if entity_id in impedance_sensors:
                if self._is_impedance_restore(
                    entity_id, event.data.get("old_state"), new_state
                ):
                    return
                self._check_fresh_impedance(entity_id, new_state)
            if self._hold_restored_weight(
                entity_id, event.data.get("old_state"), new_state
            ):
                return
            self._state_changed(entity_id, new_state)

        @callback
        def _on_state_report(event: Event[EventStateReportedData]) -> None:
            """Handle state_reported — fires on every write, even if value unchanged."""
            entity_id: str = event.data["entity_id"]
            _LOGGER.debug("[%s][state_reported] received: %s", self._name, entity_id)
            new_state = self._hass.states.get(entity_id)
            if new_state is None:
                return
            self._last_reported_ts[entity_id] = new_state.last_reported.timestamp()
            if entity_id in impedance_sensors:
                # state_reported means the value did not change. Scale
                # integrations such as xiaomi_ble re-publish every known value
                # on each advertisement, so an unchanged impedance is the
                # previous measurement (possibly another user's), not a new
                # reading — e.g. a weight-only weigh-in after a full one.
                _LOGGER.debug(
                    "[%s][state_reported] %s unchanged — stale impedance ignored",
                    self._name,
                    entity_id,
                )
                return
            self._state_changed(entity_id, new_state)

        removers: list[CALLBACK_TYPE] = [
            async_track_state_change_event(
                self._hass, measurement_sensors, _on_state_change
            ),
            async_track_state_report_event(
                self._hass, measurement_sensors, _on_state_report
            ),
        ]

        if stabilized_id:
            _LOGGER.debug(
                "[%s] subscribing to state_changed for stabilized: %s",
                self._name,
                stabilized_id,
            )

            @callback
            def _on_stabilized_change(event: Event[EventStateChangedData]) -> None:
                new_state = event.data.get("new_state")
                entity_id = event.data.get("entity_id")
                if entity_id is None or new_state is None:
                    return
                old_state = event.data.get("old_state")
                if (
                    new_state.state == "on"
                    and old_state is not None
                    and old_state.state != "on"
                ):
                    self._stabilized_on_at = time.monotonic()
                    # Only a real OFF→ON is a new weigh-in that can revalidate
                    # an unchanged weight (not unavailable/unknown → ON).
                    self._stabilized_from_off = old_state.state == "off"
                    self._replay_held_weight("stabilized")
                    self._schedule_stabilized_notification()
                    self._schedule_stabilized_stamp()
                self._state_changed(entity_id, new_state)

            removers.append(
                async_track_state_change_event(
                    self._hass, [stabilized_id], _on_stabilized_change
                )
            )

        def _remove_all() -> None:
            for r in removers:
                r()

        self._remove_listener = _remove_all
        # Prime problem status / derived metrics from whatever value each
        # source sensor currently holds (e.g. after a HA restart). This is
        # NOT a real new measurement: many scale sensors never reset after
        # a weighing and simply keep exposing the last reading, so replaying
        # it must not re-trigger side effects meant only for fresh
        # measurements (in particular: sending an interactive NOTIFY push).
        self._bootstrapping = True
        try:
            for sensor_id in sensors:
                state = self._hass.states.get(sensor_id)
                if state is not None:
                    if sensor_id in impedance_sensors:
                        # Only remember the value: the impedances held by the
                        # sensors at startup may come from two different
                        # weigh-ins (e.g. the 250 kHz packet of the last one
                        # was lost), and the composition is already restored
                        # by the sensor entities.
                        self._is_fresh_impedance(sensor_id, state)
                        continue
                    self._state_changed(sensor_id, state)
        finally:
            self._bootstrapping = False

    # ── Properties ───────────────────────────────────────────────────────────

    @property
    def config(self) -> Mapping[str, Any]:
        """Return config."""
        return self._config

    @property
    def config_entry_id(self) -> str:
        """Return config entry id."""
        return self._config_entry_id

    @property
    def profile_filter(self) -> ProfileFilter:
        """Return the profile filter instance."""
        return self._profile_filter

    @property
    def current_weight(self) -> float | None:
        """Return the latest known weight for this profile."""
        current = self._available_metrics.get(Metric.WEIGHT)
        if not isinstance(current, (int, float)):
            return None
        return float(current)

    def set_notification_coordinator(
        self, coordinator: NotificationCoordinator
    ) -> None:
        """Inject the notification coordinator."""
        self._notification_coordinator = coordinator

    @property
    def has_pending_measurement(self) -> bool:
        """Return True if a measurement is awaiting notification confirmation."""
        return self._pending_weight is not None

    # ── Pending measurement ───────────────────────────────────────────────────

    def _cancel_pending_timeout(self) -> None:
        """Cancel the pending measurement expiry timer if armed."""
        if self._pending_timeout_cancel is not None:
            self._pending_timeout_cancel()
            self._pending_timeout_cancel = None

    @callback
    def _expire_pending_measurement(self, _now: datetime) -> None:
        """Discard the pending measurement after PENDING_MEASUREMENT_TIMEOUT seconds."""
        self._pending_timeout_cancel = None

        if self._pending_weight is None:
            return

        _LOGGER.warning(
            "Pending measurement %.2f kg expired after %ds without confirmation — discarded.",
            self._pending_weight,
            PENDING_MEASUREMENT_TIMEOUT,
        )
        self._pending_weight = None
        self._pending_state = None
        self._pending_impedance.clear()
        self._last_accepted_weight = None

    @callback
    def discard_pending_measurement(self) -> None:
        """Drop the pending measurement because another user confirmed it."""
        self._cancel_pending_timeout()
        if isinstance(self._profile_filter, NotificationFilter):
            self._profile_filter.reset()
        if self._pending_weight is None:
            return
        _LOGGER.debug(
            "[%s] Pending measurement %.2f kg confirmed by another user — discarded",
            self._name,
            self._pending_weight,
        )
        self._pending_weight = None
        self._pending_state = None
        self._pending_impedance.clear()
        self._last_accepted_weight = None

    def _start_pending_notification(self, val: float, state: State) -> None:
        """Store the measurement as pending and ask users who is weighing."""
        self._cancel_pending_timeout()
        self._pending_weight = val
        self._pending_state = state
        # Keep the impedance of this weigh-in: with a stabilized sensor the
        # notification is sent after both impedances arrived, and without one
        # an impedance can be written just before the weight. Only readings
        # older than the measurement window belong to a previous weigh-in.
        self._pending_impedance = {
            metric: (imp, received_at)
            for metric, (imp, received_at) in self._pending_impedance.items()
            if self._recent(received_at)
        }
        self._last_accepted_weight = None

        self._pending_timeout_cancel = async_call_later(
            self._hass,
            PENDING_MEASUREMENT_TIMEOUT,
            self._expire_pending_measurement,
        )
        if self._notification_coordinator is not None:
            self._hass.async_create_task(
                self._notification_coordinator.async_notify(val)
            )

    def _schedule_stabilized_notification(self) -> None:
        """Send the notification shortly after the stabilized sensor turns ON.

        The stabilized and weight entities are written by different platforms
        from the same advertisement, in no guaranteed order. Waiting a moment
        ensures the weight sensor already holds the stabilized value.
        """
        if self._notification_coordinator is None or self._bootstrapping:
            return
        if self._stabilized_notify_cancel is not None:
            self._stabilized_notify_cancel()
        self._stabilized_notify_cancel = async_call_later(
            self._hass, STABILIZED_NOTIFY_DELAY, self._notify_on_stabilized
        )

    @callback
    def _notify_on_stabilized(self, _now: datetime) -> None:
        """Notify with the current weight once the measurement is stabilized."""
        self._stabilized_notify_cancel = None
        state = self._hass.states.get(self._config[CONF_SENSOR_WEIGHT])
        if state is None:
            return
        _LOGGER.debug(
            "[%s][stabilized] ON — sending notification for %s",
            self._name,
            state.state,
        )
        self._stabilized_trigger = True
        try:
            self._process_weight(state)
        finally:
            self._stabilized_trigger = False

    def _is_weight_restore(
        self, entity_id: str, old_state: State | None, new_state: State
    ) -> bool:
        """Return True if the weight sensor only came back with its last value.

        Scale entities often become unavailable (or are recreated at startup)
        and then reappear with the same last reading. That is not a new
        measurement and must not trigger a notification or move
        last_measurement_time.
        """
        if entity_id != self._config[CONF_SENSOR_WEIGHT] or self._known_weight is None:
            return False
        if old_state is not None and old_state.state not in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            return False
        val = self._weight_kg(new_state)
        if val is None or val != self._known_weight:
            return False
        _LOGGER.debug(
            "[%s] Weight sensor back with its last value %.2f kg — ignored",
            self._name,
            val,
        )
        return True

    def _init_measurement_tracking(self) -> None:
        """Set up the state used for last_measurement_time.

        - _weight_accepted_at: monotonic time of the last accepted weight
        - _known_weight: last valid weight exposed by the scale sensor, used
          to ignore a sensor coming back from unavailable with the same value
        - _held_weight: such a weight is held instead of dropped: a fresh
          impedance or a stabilized OFF→ON within STABILIZED_MEASUREMENT_WINDOW
          confirms that it is a new weigh-in with the same weight
          (lovelace-body-miscale-card#250)
        - _stabilized_from_off: the last stabilized ON came from OFF, so the
          current weight can be revalidated if it was not re-written
        - _last_impedance_raw: last numeric value seen for each impedance
          sensor, to tell a fresh reading from the previous one coming back
          after unavailable
        """
        self._stabilized_stamp_cancel = None
        self._weight_accepted_at = None
        self._known_weight = None
        self._held_weight = None
        self._fresh_impedance_at = None
        self._stabilized_on_at = None
        self._stabilized_from_off = False
        self._last_impedance_raw = {}

    def _is_impedance_restore(
        self, entity_id: str, old_state: State | None, new_state: State
    ) -> bool:
        """Return True if an impedance sensor only came back with its last value.

        Template entities become unavailable on a reload or a restart and come
        back with their previous value. That value is not a reading of the
        current weigh-in and may even belong to another user, so it must not
        be stored nor trigger the impedance pass. A sensor coming back with a
        new value (e.g. ESPHome resetting to unknown between weigh-ins) is a
        real reading.
        """
        if old_state is not None and old_state.state not in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            return False
        previous = self._last_impedance_raw.get(entity_id)
        if previous is None:
            return False
        try:
            if float(previous) != float(new_state.state):
                return False
        except ValueError:
            return False
        _LOGGER.debug(
            "[%s] Impedance %s back with its last value %s — ignored",
            self._name,
            entity_id,
            new_state.state,
        )
        return True

    def _check_fresh_impedance(self, entity_id: str, state: State) -> None:
        """Note a fresh impedance reading and confirm a held weight."""
        if not self._is_fresh_impedance(entity_id, state):
            return
        self._fresh_impedance_at = time.monotonic()
        # The held weight is processed first, so that the impedance is
        # validated against this measurement's weight.
        self._replay_held_weight("fresh impedance")

    def _hold_restored_weight(
        self, entity_id: str, old_state: State | None, new_state: State
    ) -> bool:
        """Return True if the weight is held (back with its last value)."""
        if not self._is_weight_restore(entity_id, old_state, new_state):
            return False
        if self._recent(self._fresh_impedance_at) or self._recent(
            self._stabilized_on_at
        ):
            _LOGGER.debug(
                "[%s] Same weight after a fresh reading — new measurement",
                self._name,
            )
            return False
        self._held_weight = (new_state, time.monotonic())
        return True

    @staticmethod
    def _recent(timestamp: float | None) -> bool:
        """Return True if timestamp is within the measurement window."""
        return (
            timestamp is not None
            and time.monotonic() - timestamp <= STABILIZED_MEASUREMENT_WINDOW
        )

    def _is_fresh_impedance(self, entity_id: str, state: State) -> bool:
        """Return True for a new impedance reading, and remember its value.

        A value equal to the last one seen (e.g. the sensor coming back from
        unavailable with its previous reading) is not fresh.
        """
        raw = state.state
        if raw in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return False
        try:
            if float(raw) <= 0:
                return False
        except ValueError:
            return False
        previous = self._last_impedance_raw.get(entity_id)
        self._last_impedance_raw[entity_id] = raw
        return previous is not None and previous != raw

    def _replay_held_weight(self, reason: str) -> None:
        """Process a held weight as a new measurement (same weight weigh-in)."""
        held = self._held_weight
        self._held_weight = None
        if held is None or not self._recent(held[1]):
            return
        _LOGGER.debug(
            "[%s] Same weight confirmed by %s — new measurement", self._name, reason
        )
        self._state_changed(self._config[CONF_SENSOR_WEIGHT], held[0])

    def _weight_kg(self, state: State) -> float | None:
        """Return the weight in kg from a sensor state, or None if not numeric.

        Any mass unit known to Home Assistant is converted (lb, st, g, oz…),
        as well as common spellings used in template sensors (lbs, pounds,
        Kg…). A missing or unrecognized unit is assumed to be kg, as before.
        """
        try:
            val = float(state.state)
        except ValueError:
            return None

        raw_unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if not raw_unit:
            return val

        unit = _MASS_UNITS.get(str(raw_unit).strip().lower())
        if unit is None:
            if raw_unit not in self._warned_units:
                self._warned_units.add(raw_unit)
                _LOGGER.warning(
                    "[%s] Unknown weight unit '%s' on %s — value assumed to be kg",
                    self._name,
                    raw_unit,
                    state.entity_id,
                )
            return val

        return MassConverter.convert(val, unit, UnitOfMass.KILOGRAMS)

    def _stamp_measurement_time(self) -> None:
        """Set last_measurement_time to now."""
        self._update_available_metric(Metric.LAST_MEASUREMENT_TIME, dt_util.utcnow())

    def _schedule_stabilized_stamp(self) -> None:
        """Stamp last_measurement_time shortly after stabilized turns ON.

        As for the notification, the weight sensor may be written just after
        the stabilized sensor, so the check is delayed slightly.
        """
        if self._bootstrapping:
            return
        if self._stabilized_stamp_cancel is not None:
            self._stabilized_stamp_cancel()
        self._stabilized_stamp_cancel = async_call_later(
            self._hass, STABILIZED_NOTIFY_DELAY, self._stamp_on_stabilized
        )

    @callback
    def _stamp_on_stabilized(self, _now: datetime) -> None:
        """Stamp the measurement if this profile accepted the weight just now."""
        self._stabilized_stamp_cancel = None
        if not self._recent(self._weight_accepted_at):
            self._revalidate_unchanged_weight()
        if not self._recent(self._weight_accepted_at):
            _LOGGER.debug(
                "[%s][stabilized] ON — no weight accepted for this profile, "
                "last_measurement_time unchanged",
                self._name,
            )
            return
        self._stamp_measurement_time()

    def _revalidate_unchanged_weight(self) -> None:
        """Run the current weight through the profile on a stabilized OFF→ON.

        Bluetooth integrations only write an entity whose value changed, so a
        weigh-in with exactly the same weight leaves the weight sensor
        untouched: the stabilized transition is then the only sign of the new
        measurement. The notification mode already re-processes the weight
        in _notify_on_stabilized.
        """
        if not self._stabilized_from_off or self._notification_coordinator is not None:
            return
        self._stabilized_from_off = False
        weight_id = self._config[CONF_SENSOR_WEIGHT]
        state = self._hass.states.get(weight_id)
        if state is None:
            return
        _LOGGER.debug(
            "[%s][stabilized] ON without a weight update — revalidating %s",
            self._name,
            state.state,
        )
        self._state_changed(weight_id, state)

    @callback
    def accept_pending_measurement(self) -> None:
        """Replay the pending measurement after the user confirms via notification."""
        if self._pending_weight is None or self._pending_state is None:
            _LOGGER.debug(
                "accept_pending_measurement: no pending measurement to replay"
            )
            return

        self._cancel_pending_timeout()

        _LOGGER.debug(
            "accept_pending_measurement: replaying %.2f kg after confirmation",
            self._pending_weight,
        )
        pending_state = self._pending_state
        self._pending_weight = None
        self._pending_state = None

        self._replaying = True
        try:
            valid, problem = self._process_weight(pending_state)
        finally:
            self._replaying = False

        if problem:
            self._set_sensor_problem(self._config[CONF_SENSOR_WEIGHT], problem)
        if valid:
            if self._pending_impedance:
                for metric, (val, _received_at) in self._pending_impedance.items():
                    _LOGGER.debug(
                        "accept_pending_measurement: replaying impedance %s=%.2f",
                        metric,
                        val,
                    )
                    self._update_available_metric(metric, val)
                self._pending_impedance.clear()
            self._update_available_metric(
                Metric.LAST_MEASUREMENT_TIME, dt_util.utcnow()
            )
            self._trigger_dependent_recalculation()

    # ── Lifecycle ────────────────────────────────────────────────────────────

    @callback
    def unload(self) -> None:
        """Unload the handler."""
        self._cancel_pending_timeout()
        for cancel in (self._stabilized_notify_cancel, self._stabilized_stamp_cancel):
            if cancel is not None:
                cancel()
        self._stabilized_notify_cancel = None
        self._stabilized_stamp_cancel = None

        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None
        self._subscribers.clear()

    # ── Subscribe ─────────────────────────────────────────────────────────────

    def subscribe(
        self, metric: Metric, callback_func: Callable[[StateType | datetime], None]
    ) -> CALLBACK_TYPE:
        """Subscribe for metric changes."""
        self._subscribers.setdefault(metric, []).append(callback_func)

        @callback
        def _remove_subscription() -> None:
            """Remove the subscription."""
            if callback_func in self._subscribers.get(metric, []):
                self._subscribers[metric].remove(callback_func)

        current = self._available_metrics.get(metric)
        if current is not None:
            callback_func(current)

        return _remove_subscription

    # ── Restoration ───────────────────────────────────────────────────────────

    def restore_metric(self, metric: Metric, state: StateType | datetime) -> None:
        """Seed a metric from a value restored by RestoreSensor / RestoreEntity."""
        restorable_metrics: frozenset[Metric] = frozenset(
            {
                Metric.WEIGHT,
                Metric.IMPEDANCE,
                Metric.IMPEDANCE_LOW,
                Metric.IMPEDANCE_HIGH,
                Metric.LAST_MEASUREMENT_TIME,
            }
        )

        if metric not in restorable_metrics:
            return

        if metric is Metric.LAST_MEASUREMENT_TIME:
            if isinstance(state, datetime):
                self._update_available_metric(metric, state)
            elif isinstance(state, str):
                try:
                    self._update_available_metric(metric, datetime.fromisoformat(state))
                except ValueError:
                    _LOGGER.debug(
                        "restore_metric: cannot parse datetime '%s' for %s",
                        state,
                        metric,
                    )
            return

        if state is None or isinstance(state, datetime):
            _LOGGER.debug(
                "restore_metric: unexpected type %s for %s — skipped",
                type(state),
                metric,
            )
            return

        try:
            val = float(state)
        except TypeError, ValueError:
            _LOGGER.debug(
                "restore_metric: cannot coerce '%s' to float for %s — skipped",
                state,
                metric,
            )
            return

        # Restore _last_accepted_weight so impedance validation works after restart
        if metric is Metric.WEIGHT:
            self._last_accepted_weight = val
            if self._known_weight is None:
                self._known_weight = val

        self._update_available_metric(metric, val)

    # ── State change ──────────────────────────────────────────────────────────

    @callback
    def _state_changed_event(self, event: Event[EventStateChangedData]) -> None:
        self._state_changed(
            event.data.get("entity_id"),
            event.data.get("new_state"),
        )

    @callback
    def _state_changed(self, entity_id: str | None, new_state: State | None) -> None:
        if entity_id is None or new_state is None:
            return

        raw = new_state.state

        # Sensor back to unknown → clear the problem without recalculating
        if raw == STATE_UNKNOWN:
            self._clear_sensor_problem(entity_id)
            return

        valid = False
        problem: str | None = None

        if entity_id == self._config[CONF_SENSOR_WEIGHT]:
            valid, problem = self._process_weight(new_state)

        elif entity_id == self._config.get(CONF_SENSOR_IMPEDANCE):
            valid, problem = self._process_impedance(new_state, Metric.IMPEDANCE)

        elif entity_id == self._config.get(CONF_SENSOR_IMPEDANCE_LOW):
            valid, problem = self._process_impedance(new_state, Metric.IMPEDANCE_LOW)

        elif entity_id == self._config.get(CONF_SENSOR_IMPEDANCE_HIGH):
            valid, problem = self._process_impedance(new_state, Metric.IMPEDANCE_HIGH)

        elif entity_id == self._config.get(CONF_SENSOR_STABILIZED):
            self._process_stabilized(new_state)
            return  # binary sensor — no problem to report

        # Update global status
        if problem:
            self._set_sensor_problem(entity_id, problem)
        else:
            self._clear_sensor_problem(entity_id)

        if valid:
            if entity_id == self._config[CONF_SENSOR_WEIGHT]:
                # Weight received — compute weight-only metrics immediately
                self._weight_accepted_at = time.monotonic()
                self._trigger_weight_only_metrics()
                # With a stabilized sensor, the measurement time is stamped on
                # its OFF→ON transition only (see _stamp_on_stabilized): the
                # weight is re-written on every advertisement by integrations
                # such as xiaomi_ble. A replay at startup is not a measurement.
                if not self._bootstrapping and not self._config.get(
                    CONF_SENSOR_STABILIZED
                ):
                    self._stamp_measurement_time()
            elif entity_id == self._config.get(CONF_SENSOR_IMPEDANCE):
                # Standard impedance — compute impedance-dependent metrics
                self._trigger_impedance_metrics()
            elif entity_id in (
                self._config.get(CONF_SENSOR_IMPEDANCE_LOW),
                self._config.get(CONF_SENSOR_IMPEDANCE_HIGH),
            ):
                # Dual mode: both frequencies arrive in separate packets whose
                # order is not guaranteed (Bluetooth proxies, lost or delayed
                # packets). Compute as soon as both readings of the same
                # measurement are available, whichever comes last.
                if self._dual_impedance_complete():
                    self._trigger_impedance_metrics()
                else:
                    _LOGGER.debug(
                        "[%s] Dual impedance: waiting for the other frequency",
                        self._name,
                    )

    # ── Process helpers ─────────────────────────────────────────────────────

    def _process_weight(self, state: State) -> tuple[bool, str | None]:
        raw = state.state

        if raw == STATE_UNAVAILABLE:
            _LOGGER.debug("[%s] Weight sensor unavailable — ignoring", self._name)
            return False, None

        # Convert to kg *before* checking the limits, which are expressed in kg.
        # Otherwise a 202 lb reading (≈ 91.6 kg) is rejected as "weight high".
        val = self._weight_kg(state)
        if val is None:
            return False, "invalid_format"

        if val < CONSTRAINT_WEIGHT_MIN:
            # Scale reset — clear last accepted weight for this cycle. The
            # next reading is a new measurement even if it equals the previous
            # weight. ESPHome scales reset to 0, while xiaomi_ble keeps
            # advertising small residual values (e.g. 1.75 kg) after a
            # weigh-in: neither is a person, so no problem is reported. This
            # check runs before the profile filter, so a problem here would
            # hit every profile sharing the sensor.
            self._last_accepted_weight = None
            self._known_weight = None
            _LOGGER.debug(
                "[%s] Weight %.2f kg below %d kg — scale reset, ignoring silently",
                self._name,
                val,
                CONSTRAINT_WEIGHT_MIN,
            )
            return False, None
        if val > CONSTRAINT_WEIGHT_MAX:
            return False, "high"

        self._known_weight = val

        # ── Mode notification ─────────────────────────────────────────────────
        if (
            self._notification_coordinator is not None
            and not self._replaying
            and not self._bootstrapping
        ):
            if (
                self._config.get(CONF_SENSOR_STABILIZED)
                and not self._stabilized_trigger
            ):
                # Many scales (e.g. xiaomi_ble) rewrite the weight sensor on
                # every advertisement, including idle and periodic
                # rebroadcasts. With a stabilized sensor, only its OFF→ON
                # transition marks a new measurement.
                _LOGGER.debug(
                    "[%s] Weight %.2f kg — waiting for stabilized before notifying",
                    self._name,
                    val,
                )
                return False, None
            if (
                not self._stabilized_trigger
                and self._pending_timeout_cancel is not None
                and self._pending_weight == val
            ):
                # Same measurement re-reported while still awaiting
                # confirmation — do not notify again.
                _LOGGER.debug(
                    "[%s] Weight %.2f kg already pending — notification not repeated",
                    self._name,
                    val,
                )
                return False, None
            self._start_pending_notification(val, state)
            return False, None

        if not self._profile_filter.accepts(self._hass, self._config, val):
            _LOGGER.debug(
                "[%s] Profile filter rejected measurement: %.2f kg", self._name, val
            )
            # Clear any stale impedance stored from a previous session so a
            # recalculation triggered by another profile's accepted weight
            # cannot reuse this profile's old impedance values.
            self._available_metrics.pop(Metric.IMPEDANCE, None)
            self._available_metrics.pop(Metric.IMPEDANCE_LOW, None)
            self._available_metrics.pop(Metric.IMPEDANCE_HIGH, None)
            self._impedance_received_at.clear()
            # Invalidate the last accepted weight too: otherwise the next
            # impedance reading (which belongs to another user's weight)
            # would be re-validated against this profile's own stale weight
            # from a previous cycle — which still falls in this profile's
            # range — and get wrongly accepted.
            self._last_accepted_weight = None
            return False, None

        # Weight accepted for this cycle — store for impedance validation
        self._last_accepted_weight = val
        self._update_available_metric(Metric.WEIGHT, val)

        return True, None

    def _process_impedance(
        self, state: State, metric: Metric
    ) -> tuple[bool, str | None]:
        raw = state.state

        if raw == STATE_UNAVAILABLE:
            _LOGGER.debug(
                "Impedance sensor unavailable — ignoring (scale disconnected)"
            )
            return False, None

        try:
            val = float(raw)
        except ValueError:
            return False, "invalid_format"

        if val < CONSTRAINT_IMPEDANCE_MIN:
            if val == 0.0:
                _LOGGER.debug("Impedance 0.0 — scale reset, ignoring silently")
                return False, None
            _LOGGER.debug("Impedance %.2f below minimum — ignoring", val)
            return False, "low"
        if val > CONSTRAINT_IMPEDANCE_MAX:
            return False, "high"

        # ── Profile filter for impedance ──────────────────────────────────────
        if isinstance(self._profile_filter, NotificationFilter):
            if not self._profile_filter.is_confirmed():
                _LOGGER.debug(
                    "Notification filter: impedance %.2f stored as pending", val
                )
                self._pending_impedance[metric] = (val, time.monotonic())
                return False, None
        else:
            # Use the weight accepted in the current measurement cycle.
            # This prevents a user whose weight was rejected from inheriting
            # the impedance of another user whose weight was accepted.
            if self._last_accepted_weight is None:
                _LOGGER.debug(
                    "Profile filter: no weight accepted in current cycle "
                    "— impedance rejected"
                )
                return False, None
            if not self._profile_filter.accepts(
                self._hass, self._config, self._last_accepted_weight
            ):
                _LOGGER.debug("Profile filter rejected impedance: %.2f", val)
                return False, None

        self._impedance_received_at[metric] = time.monotonic()
        self._update_available_metric(metric, val)

        return True, None

    # ── Problem management ────────────────────────────────────────────────────

    def _entity_to_label(self, entity_id: str) -> str | None:
        """Map entity_id to a short problem label."""
        if entity_id == self._config[CONF_SENSOR_WEIGHT]:
            return "weight"
        if entity_id == self._config.get(CONF_SENSOR_IMPEDANCE):
            return "impedance"
        if entity_id == self._config.get(CONF_SENSOR_IMPEDANCE_LOW):
            return "impedance_low"
        if entity_id == self._config.get(CONF_SENSOR_IMPEDANCE_HIGH):
            return "impedance_high"
        return None

    def _set_sensor_problem(self, entity_id: str, error: str) -> None:
        """Record a problem for a sensor and update STATUS metric."""
        label = self._entity_to_label(entity_id)
        if label is None:
            return
        self._sensor_problems[label] = error
        self._publish_status()

    def _clear_sensor_problem(self, entity_id: str) -> None:
        """Remove any recorded problem for a sensor and update STATUS metric."""
        label = self._entity_to_label(entity_id)
        if label is None:
            return
        self._sensor_problems.pop(label, None)
        self._publish_status()

    def _publish_status(self) -> None:
        """Build the status string from current problems and publish it."""
        if not self._sensor_problems:
            status = PROBLEM_NONE
        else:
            # Deterministic order: weight → impedance → others
            order = [
                "weight",
                "impedance",
                "impedance_low",
                "impedance_high",
            ]
            parts = []
            for key in order:
                if key in self._sensor_problems:
                    parts.append(f"{key}_{self._sensor_problems[key]}")
            # Unexpected keys
            for key, val in self._sensor_problems.items():
                if key not in order:
                    parts.append(f"{key}_{val}")
            status = "_and_".join(parts)

        self._update_available_metric(Metric.STATUS, status)

    # ── Recalculation ───────────────────────────────────────────────────────

    def _has_impedance(self) -> bool:
        """Return True if a valid impedance reading is available for the current mode."""
        mode = self._config.get(CONF_IMPEDANCE_MODE, "none")
        if mode == IMPEDANCE_MODE_STANDARD:
            return Metric.IMPEDANCE in self._available_metrics
        if mode == IMPEDANCE_MODE_DUAL:
            # Both frequencies must be available
            return (
                Metric.IMPEDANCE_LOW in self._available_metrics
                and Metric.IMPEDANCE_HIGH in self._available_metrics
            )
        return False

    def _dual_impedance_complete(self) -> bool:
        """Return True if both dual-frequency readings belong to one measurement.

        Both values must be available and have been received within
        DUAL_IMPEDANCE_WINDOW seconds of each other, so a fresh reading is
        never combined with a stale one from a previous weigh-in.
        """
        if not self._has_impedance():
            return False
        t_low = self._impedance_received_at.get(Metric.IMPEDANCE_LOW)
        t_high = self._impedance_received_at.get(Metric.IMPEDANCE_HIGH)
        if t_low is None or t_high is None:
            return False
        return abs(t_low - t_high) <= DUAL_IMPEDANCE_WINDOW

    def _can_compute(self, metric: Metric) -> bool:
        """Return True if all dependencies for this metric are satisfied."""
        info = self._dependencies.get(metric)
        if info is None:
            return False
        if metric in (Metric.LBM, Metric.METABOLIC_AGE):
            if not self._has_impedance():
                return False
            if Metric.WEIGHT not in self._available_metrics:
                return False
            other_deps = [d for d in info.depends_on if d is not Metric.IMPEDANCE]
            return all(d in self._available_metrics for d in other_deps)
        return all(d in self._available_metrics for d in info.depends_on)

    def _compute_metric(self, metric: Metric) -> None:
        """Compute a single metric value if dependencies are met and store it."""
        if not self._can_compute(metric):
            return
        info = self._dependencies[metric]
        val = info.calculate(self._config, self._available_metrics)
        if val is not None:
            _LOGGER.debug("[%s][recalc] %s = %s", self._name, metric.name, val)
            self._update_available_metric(metric, val)

    def _topological_order(self) -> list[Metric]:
        """Return derived metrics in topological order (dependencies before dependents)."""
        derived = [m for m in _METRIC_DEPS if m not in _SOURCE_METRICS]

        # Kahn's algorithm
        graph_deps: dict[Metric, list[Metric]] = {}
        for metric in derived:
            info = self._dependencies.get(metric)
            graph_deps[metric] = [
                d
                for d in (info.depends_on if info else [])
                if d in _METRIC_DEPS and d not in _SOURCE_METRICS
            ]

        in_degree: dict[Metric, int] = {m: len(graph_deps[m]) for m in derived}
        queue = [m for m, deg in in_degree.items() if deg == 0]
        ordered: list[Metric] = []

        while queue:
            metric = queue.pop(0)
            ordered.append(metric)
            info = self._dependencies.get(metric)
            if info:
                for dependent in info.depended_by:
                    if dependent in in_degree:
                        in_degree[dependent] -= 1
                        if in_degree[dependent] == 0:
                            queue.append(dependent)

        return ordered

    # Metrics that can depend only on weight (no impedance required); see
    # _weight_only_metrics for the set that applies to this configuration.
    _WEIGHT_ONLY_METRICS: frozenset[Metric] = frozenset(
        {
            Metric.BMI,
            Metric.BMR,
            Metric.VISCERAL_FAT,
        }
    )

    def _process_stabilized(self, state: State) -> None:
        """Force immediate full recalculation when stabilized sensor turns ON.

        When configured, the stabilized sensor takes priority over the normal
        debounce/timing logic — as soon as the scale signals a stable reading,
        we recalculate with the latest accepted weight and impedance values.
        """
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        if state.state == "on":
            _LOGGER.debug(
                "[%s][stabilized] ON — forcing immediate full recalculation", self._name
            )
            impedance_mode = self._config.get(CONF_IMPEDANCE_MODE, IMPEDANCE_MODE_NONE)
            self._trigger_weight_only_metrics()
            if impedance_mode != IMPEDANCE_MODE_NONE:
                # Only trigger impedance metrics if a weight was accepted for
                # this profile in the current measurement cycle. This prevents
                # a profile whose weight was rejected from recalculating
                # impedance-derived metrics using stale or another user's data.
                if self._last_accepted_weight is not None and (
                    self._profile_filter.accepts(
                        self._hass, self._config, self._last_accepted_weight
                    )
                ):
                    self._trigger_impedance_metrics()
                else:
                    _LOGGER.debug(
                        "[%s][stabilized] Skipping impedance pass — "
                        "no weight accepted for this profile in current cycle",
                        self._name,
                    )

    def _trigger_weight_only_metrics(self) -> None:
        """Compute weight-only metrics."""
        _LOGGER.debug("[%s][recalc] Weight-only pass", self._name)
        for metric in self._topological_order():
            if metric in self._weight_only_metrics:
                self._compute_metric(metric)

    def _trigger_impedance_metrics(self) -> None:
        """Compute metrics that require impedance — skip weight-only metrics already computed."""
        _LOGGER.debug("[%s][recalc] Impedance pass", self._name)
        for metric in self._topological_order():
            if metric not in self._weight_only_metrics:
                self._compute_metric(metric)

    def _trigger_dependent_recalculation(self) -> None:
        """Recalculate all derived metrics in topological order — one pass, no cascades."""
        _LOGGER.debug("[recalc] Starting topological recalculation pass")
        for metric in self._topological_order():
            self._compute_metric(metric)
        _LOGGER.debug("[recalc] Topological pass complete")

    def _update_available_metric(
        self, metric: Metric, state: StateType | datetime
    ) -> None:
        """Update a metric value, notify subscribers, cascade recalculations."""

        # Inject age on first call
        self._available_metrics.setdefault(
            Metric.AGE, get_age(self._config[CONF_BIRTHDAY])
        )
        self._available_metrics[metric] = state

        # Notify subscribers
        info = self._dependencies.get(metric)
        if info:
            subscribers = self._subscribers.get(metric, [])
            if subscribers:
                for sub in subscribers:
                    sub(state)

            # Cascade recalculation is handled by _trigger_dependent_recalculation
            # in topological order — no per-update cascades needed.
