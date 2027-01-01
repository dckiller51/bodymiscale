"""Tests for bodymiscale profile.py."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant.common import MockConfigEntry

from custom_components.bodymiscale.const import (
    CONF_NEAREST_TOLERANCE,
    CONF_NOTIFY_PERSON,
    CONF_NOTIFY_WEIGHT_MAX,
    CONF_NOTIFY_WEIGHT_MIN,
    DOMAIN,
    EVENT_MOBILE_APP_NOTIFICATION_ACTION,
    HANDLERS,
    NOTIFICATION_TAG,
    PROFILE_METHOD_NEAREST,
)
from custom_components.bodymiscale.profile import (
    NearestWeightFilter,
    NotificationCoordinator,
    NotificationFilter,
    build_profile_filter,
)

# ===========================================================================
# NearestWeightFilter
# ===========================================================================


def _make_handler_with_weight(name: str, current_weight: float | None) -> MagicMock:
    h = MagicMock()
    h.config = {CONF_NAME: name}
    h.current_weight = current_weight
    return h


def _setup_hass_handlers(hass: HomeAssistant, handlers: dict) -> None:
    hass.data[DOMAIN] = {HANDLERS: handlers}


async def test_nearest_accepts_when_closest(hass: HomeAssistant) -> None:
    """NearestWeightFilter accepts the user whose stored weight is nearest."""
    handlers = {
        "alice": _make_handler_with_weight("Alice", 65.0),
        "bob": _make_handler_with_weight("Bob", 80.0),
    }
    _setup_hass_handlers(hass, handlers)

    f = NearestWeightFilter()
    config = {CONF_NAME: "Alice", CONF_NEAREST_TOLERANCE: 10.0}
    assert f.accepts(hass, config, 66.0) is True


async def test_nearest_rejects_when_not_closest(hass: HomeAssistant) -> None:
    """NearestWeightFilter rejects if another user is closer."""
    handlers = {
        "alice": _make_handler_with_weight("Alice", 65.0),
        "bob": _make_handler_with_weight("Bob", 80.0),
    }
    _setup_hass_handlers(hass, handlers)

    f = NearestWeightFilter()
    config = {CONF_NAME: "Alice", CONF_NEAREST_TOLERANCE: 20.0}
    assert f.accepts(hass, config, 78.0) is False


async def test_nearest_rejects_outside_tolerance(hass: HomeAssistant) -> None:
    """NearestWeightFilter rejects when best distance exceeds tolerance."""
    handlers = {
        "alice": _make_handler_with_weight("Alice", 65.0),
    }
    _setup_hass_handlers(hass, handlers)

    f = NearestWeightFilter()
    config = {CONF_NAME: "Alice", CONF_NEAREST_TOLERANCE: 3.0}
    assert f.accepts(hass, config, 70.0) is False


async def test_nearest_rejects_missing_name(hass: HomeAssistant) -> None:
    """NearestWeightFilter rejects when CONF_NAME is absent."""
    _setup_hass_handlers(hass, {})
    f = NearestWeightFilter()
    assert f.accepts(hass, {}, 65.0) is False


async def test_nearest_rejects_no_current_weight(hass: HomeAssistant) -> None:
    """NearestWeightFilter rejects when no handler has a current weight."""
    handlers = {
        "alice": _make_handler_with_weight("Alice", None),
    }
    _setup_hass_handlers(hass, handlers)

    f = NearestWeightFilter()
    config = {CONF_NAME: "Alice"}
    assert f.accepts(hass, config, 65.0) is False


async def test_nearest_rejects_user_not_in_handlers(hass: HomeAssistant) -> None:
    """NearestWeightFilter rejects when user is not found in any handler."""
    handlers = {
        "bob": _make_handler_with_weight("Bob", 80.0),
    }
    _setup_hass_handlers(hass, handlers)

    f = NearestWeightFilter()
    config = {CONF_NAME: "Alice", CONF_NEAREST_TOLERANCE: 10.0}
    assert f.accepts(hass, config, 65.0) is False


async def test_nearest_tie_broken_alphabetically(hass: HomeAssistant) -> None:
    """On equal distance, NearestWeightFilter accepts the alphabetically first user."""
    handlers = {
        "alice": _make_handler_with_weight("Alice", 70.0),
        "bob": _make_handler_with_weight("Bob", 70.0),
    }
    _setup_hass_handlers(hass, handlers)

    f_alice = NearestWeightFilter()
    f_bob = NearestWeightFilter()

    assert (
        f_alice.accepts(hass, {CONF_NAME: "Alice", CONF_NEAREST_TOLERANCE: 5.0}, 70.0)
        is True
    )
    assert (
        f_bob.accepts(hass, {CONF_NAME: "Bob", CONF_NEAREST_TOLERANCE: 5.0}, 70.0)
        is False
    )


async def test_nearest_default_tolerance_is_5(hass: HomeAssistant) -> None:
    """NearestWeightFilter uses 5 kg as default tolerance when not configured."""
    handlers = {
        "alice": _make_handler_with_weight("Alice", 65.0),
    }
    _setup_hass_handlers(hass, handlers)

    f = NearestWeightFilter()
    config = {CONF_NAME: "Alice"}

    assert f.accepts(hass, config, 69.0) is True
    assert f.accepts(hass, config, 71.0) is False


async def test_nearest_case_insensitive_name_match(hass: HomeAssistant) -> None:
    """NearestWeightFilter matches names case-insensitively."""
    handlers = {
        "alice": _make_handler_with_weight("ALICE", 65.0),
    }
    _setup_hass_handlers(hass, handlers)

    f = NearestWeightFilter()
    config = {CONF_NAME: "alice", CONF_NEAREST_TOLERANCE: 5.0}
    assert f.accepts(hass, config, 65.0) is True


# ===========================================================================
# build_profile_filter
# ===========================================================================


def test_build_profile_filter_nearest() -> None:
    """build_profile_filter with method=nearest returns NearestWeightFilter."""
    f = build_profile_filter({"profile_method": PROFILE_METHOD_NEAREST})
    assert isinstance(f, NearestWeightFilter)


# ===========================================================================
# NotificationCoordinator — register / unregister
# ===========================================================================


def _make_coordinator(hass: HomeAssistant) -> NotificationCoordinator:
    return NotificationCoordinator(hass)


def _make_handler_mock(
    config: dict | None = None,
    entry_id: str = "entry_1",
) -> MagicMock:
    handler = MagicMock()
    handler.config = config or {}
    handler.accept_pending_measurement = MagicMock()
    return handler


def _make_filter() -> NotificationFilter:
    return NotificationFilter()


async def test_coordinator_register_and_has_entries(hass: HomeAssistant) -> None:
    """has_entries() must return True after register()."""
    coord = _make_coordinator(hass)
    notify_filter = _make_filter()
    handler = _make_handler_mock()

    coord.register(
        entry_id="entry_1",
        user_name="Alice",
        notify_filter=notify_filter,
        device_ids="device_abc",
        handler=handler,
    )
    assert coord.has_entries() is True
    coord.unload()


async def test_coordinator_unregister_removes_entry(hass: HomeAssistant) -> None:
    """unregister() must remove the entry; has_entries() returns False when empty."""
    coord = _make_coordinator(hass)
    coord.register(
        entry_id="entry_1",
        user_name="Alice",
        notify_filter=_make_filter(),
        device_ids="device_abc",
        handler=_make_handler_mock(),
    )

    coord.unregister("entry_1")
    assert coord.has_entries() is False
    coord.unload()


async def test_coordinator_unregister_unknown_id_is_noop(hass: HomeAssistant) -> None:
    """unregister() with an unknown entry_id must not raise."""
    coord = _make_coordinator(hass)
    coord.unregister("does_not_exist")
    coord.unload()


async def test_coordinator_unload_clears_all_entries(hass: HomeAssistant) -> None:
    """unload() must remove all entries and cancel the event listener."""
    coord = _make_coordinator(hass)
    coord.register(
        entry_id="e1",
        user_name="Alice",
        notify_filter=_make_filter(),
        device_ids="d1",
        handler=_make_handler_mock(),
    )
    coord.register(
        entry_id="e2",
        user_name="Bob",
        notify_filter=_make_filter(),
        device_ids="d2",
        handler=_make_handler_mock(),
    )
    coord.unload()
    assert coord.has_entries() is False


# ===========================================================================
# NotificationCoordinator — event routing
# ===========================================================================


async def test_on_notification_action_confirms_matching_user(
    hass: HomeAssistant,
) -> None:
    """mobile_app_notification_action with matching name must confirm the filter."""
    coord = _make_coordinator(hass)
    notify_filter = _make_filter()
    handler = _make_handler_mock()

    coord.register(
        entry_id="e1",
        user_name="Alice",
        notify_filter=notify_filter,
        device_ids="d1",
        handler=handler,
    )

    hass.bus.async_fire(
        EVENT_MOBILE_APP_NOTIFICATION_ACTION,
        {"action": "ALICE"},
    )
    await hass.async_block_till_done()

    assert notify_filter.is_confirmed() is True
    handler.accept_pending_measurement.assert_called_once()
    coord.unload()


async def test_on_notification_action_case_insensitive(hass: HomeAssistant) -> None:
    """Action matching must be case-insensitive."""
    coord = _make_coordinator(hass)
    notify_filter = _make_filter()
    handler = _make_handler_mock()

    coord.register(
        entry_id="e1",
        user_name="Alice",
        notify_filter=notify_filter,
        device_ids="d1",
        handler=handler,
    )

    hass.bus.async_fire(
        EVENT_MOBILE_APP_NOTIFICATION_ACTION,
        {"action": "alice"},
    )
    await hass.async_block_till_done()

    assert notify_filter.is_confirmed() is True
    coord.unload()


async def test_on_notification_action_ignores_unrelated_action(
    hass: HomeAssistant,
) -> None:
    """Action that does not match any registered user must be silently ignored."""
    coord = _make_coordinator(hass)
    notify_filter = _make_filter()
    handler = _make_handler_mock()

    coord.register(
        entry_id="e1",
        user_name="Alice",
        notify_filter=notify_filter,
        device_ids="d1",
        handler=handler,
    )

    hass.bus.async_fire(
        EVENT_MOBILE_APP_NOTIFICATION_ACTION,
        {"action": "BOB"},
    )
    await hass.async_block_till_done()

    assert notify_filter.is_confirmed() is False
    handler.accept_pending_measurement.assert_not_called()
    coord.unload()


async def test_on_notification_action_routes_to_correct_user(
    hass: HomeAssistant,
) -> None:
    """When multiple users are registered, only the tapped one is confirmed."""
    coord = _make_coordinator(hass)
    filter_alice = _make_filter()
    filter_bob = _make_filter()
    handler_alice = _make_handler_mock()
    handler_bob = _make_handler_mock()

    coord.register("e_alice", "Alice", filter_alice, "device_shared", handler_alice)
    coord.register("e_bob", "Bob", filter_bob, "device_shared", handler_bob)

    hass.bus.async_fire(
        EVENT_MOBILE_APP_NOTIFICATION_ACTION,
        {"action": "BOB"},
    )
    await hass.async_block_till_done()

    assert filter_bob.is_confirmed() is True
    assert filter_alice.is_confirmed() is False
    handler_bob.accept_pending_measurement.assert_called_once()
    handler_alice.accept_pending_measurement.assert_not_called()
    coord.unload()


# ===========================================================================
# NotificationCoordinator — async_notify weight pre-filter
# ===========================================================================


async def test_async_notify_skips_out_of_weight_range(hass: HomeAssistant) -> None:
    """async_notify must not call notify service for users outside their weight range."""
    coord = _make_coordinator(hass)
    handler = _make_handler_mock(
        config={
            CONF_NOTIFY_WEIGHT_MIN: 50.0,
            CONF_NOTIFY_WEIGHT_MAX: 70.0,
        }
    )

    coord.register("e1", "Alice", _make_filter(), "d1", handler)

    with patch(
        "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
    ) as mock_call:
        await coord.async_notify(80.0)

    mock_call.assert_not_called()
    coord.unload()


async def test_async_notify_calls_service_for_in_range_user(
    hass: HomeAssistant,
) -> None:
    """async_notify must call the notify service for users within their weight range."""
    coord = _make_coordinator(hass)
    handler = _make_handler_mock(
        config={
            CONF_NOTIFY_WEIGHT_MIN: 50.0,
            CONF_NOTIFY_WEIGHT_MAX: 80.0,
        }
    )

    coord.register("e1", "Alice", _make_filter(), "d1", handler)

    with (
        patch.object(
            coord,
            "_resolve_notify_service",
            new=AsyncMock(return_value="mobile_app_d1"),
        ),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(65.0)

    mock_call.assert_called_once()
    call_args = mock_call.call_args
    assert call_args[0][0] == "notify"
    assert call_args[0][1] == "mobile_app_d1"
    coord.unload()


async def test_async_notify_no_entries_is_noop(hass: HomeAssistant) -> None:
    """async_notify with no registered entries must do nothing and not raise."""
    coord = _make_coordinator(hass)

    with patch(
        "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
    ) as mock_call:
        await coord.async_notify(65.0)

    mock_call.assert_not_called()
    coord.unload()


async def test_async_notify_without_weight_filter_always_sends(
    hass: HomeAssistant,
) -> None:
    """Users without weight range config must always receive the notification."""
    coord = _make_coordinator(hass)
    handler = _make_handler_mock(config={})
    coord.register("e1", "Alice", _make_filter(), "d1", handler)

    with (
        patch.object(
            coord,
            "_resolve_notify_service",
            new=AsyncMock(return_value="mobile_app_d1"),
        ),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(65.0)

    mock_call.assert_called_once()
    coord.unload()


async def test_async_notify_groups_users_on_same_device(hass: HomeAssistant) -> None:
    """Users on the same device must share a single notification call."""
    coord = _make_coordinator(hass)
    shared_device = "device_shared"

    coord.register(
        "e1", "Alice", _make_filter(), shared_device, _make_handler_mock(config={})
    )
    coord.register(
        "e2", "Bob", _make_filter(), shared_device, _make_handler_mock(config={})
    )

    with (
        patch.object(
            coord,
            "_resolve_notify_service",
            new=AsyncMock(return_value="mobile_app_shared"),
        ),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)

    assert mock_call.call_count == 1
    call_data = mock_call.call_args[0][2]
    action_titles = [a["title"] for a in call_data["data"]["actions"]]
    assert "Alice" in action_titles
    assert "Bob" in action_titles
    coord.unload()


async def test_async_notify_sends_separate_notifications_for_different_devices(
    hass: HomeAssistant,
) -> None:
    """Users on different devices must receive separate notification calls."""
    coord = _make_coordinator(hass)

    coord.register(
        "e1", "Alice", _make_filter(), "device_alice", _make_handler_mock(config={})
    )
    coord.register(
        "e2", "Bob", _make_filter(), "device_bob", _make_handler_mock(config={})
    )

    async def mock_resolve(device_id: str) -> str:
        return f"mobile_app_{device_id}"

    with (
        patch.object(coord, "_resolve_notify_service", new=mock_resolve),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)

    assert mock_call.call_count == 2
    coord.unload()


async def test_async_notify_no_users_after_weight_filter(hass: HomeAssistant) -> None:
    """async_notify logs and returns early when all users fail weight pre-filter."""
    coord = _make_coordinator(hass)
    handler = MagicMock()
    handler.config = {CONF_NOTIFY_WEIGHT_MIN: 60.0, CONF_NOTIFY_WEIGHT_MAX: 70.0}

    coord.register("e1", "Alice", NotificationFilter(), "d1", handler)

    with patch(
        "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
    ) as mock_call:
        await coord.async_notify(80.0)

    mock_call.assert_not_called()
    coord.unload()


async def test_async_notify_resolve_returns_none_skips_device(
    hass: HomeAssistant,
) -> None:
    """async_notify skips a device when _resolve_notify_service returns None."""
    coord = _make_coordinator(hass)
    handler = MagicMock()
    handler.config = {}

    coord.register("e1", "Alice", NotificationFilter(), "d1", handler)

    with (
        patch.object(
            coord, "_resolve_notify_service", new=AsyncMock(return_value=None)
        ),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(65.0)

    mock_call.assert_not_called()
    coord.unload()


async def test_async_notify_message_format_error_falls_back(
    hass: HomeAssistant,
) -> None:
    """async_notify falls back to default message when format fails."""
    coord = _make_coordinator(hass)
    handler = MagicMock()
    handler.config = {}

    coord.register("e1", "Alice", NotificationFilter(), "d1", handler)

    bad_translations = {"weighing_title": "Title", "weighing_message": "{bad_key}"}

    with (
        patch.object(
            coord,
            "_get_notify_translations",
            new=AsyncMock(return_value=bad_translations),
        ),
        patch.object(
            coord,
            "_resolve_notify_service",
            new=AsyncMock(return_value="mobile_app_d1"),
        ),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(65.0)

    mock_call.assert_called_once()
    call_data = mock_call.call_args[0][2]
    assert "65" in call_data["message"]
    coord.unload()


# ===========================================================================
# _resolve_notify_service — mobile_app naming rule (#510)
# ===========================================================================


async def _resolve(
    hass: HomeAssistant,
    services: set[str],
    *,
    name: str | None = "Smartphone Alice",
    identifier: str = "alice_phone_id",
    registered_name: str | None = None,
    caplog: pytest.LogCaptureFixture | None = None,
) -> str | None:
    """Register a phone in the real device registry and resolve its service.

    *registered_name* is the name the Companion App registered (in its
    config entry); by default it is the device name.
    """
    entry = MockConfigEntry(
        domain="mobile_app",
        data={"device_name": registered_name if registered_name else name},
    )
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("mobile_app", identifier)},
        name=name,
    )
    for service in services:
        hass.services.async_register("notify", service, AsyncMock())
    coord = _make_coordinator(hass)
    result = await coord._resolve_notify_service(device.id)
    coord.unload()
    return result


async def test_resolve_device_not_in_registry(hass: HomeAssistant) -> None:
    """Must return None and log a warning when device_id is unknown."""
    coord = _make_coordinator(hass)
    result = await coord._resolve_notify_service("unknown_device_id")
    assert result is None
    coord.unload()


async def test_resolve_from_device_name(hass: HomeAssistant) -> None:
    """The service is slugify("mobile_app_" + device name)."""
    result = await _resolve(hass, {"mobile_app_smartphone_alice"}, identifier="uuid-1")
    assert result == "mobile_app_smartphone_alice"


async def test_resolve_accented_name(hass: HomeAssistant) -> None:
    """Accents are removed like Home Assistant does."""
    result = await _resolve(
        hass, {"mobile_app_smartphone_aurelien"}, name="Smartphone Aurélien"
    )
    assert result == "mobile_app_smartphone_aurelien"


async def test_resolve_ios_typographic_apostrophe(hass: HomeAssistant) -> None:
    """IOS default name "Alice’s iPhone" (U+2019) → mobile_app_alices_iphone."""
    result = await _resolve(
        hass,
        {"mobile_app_alices_iphone"},
        name="Alice\u2019s iPhone",
        identifier="8B5C3F0E-1A2B-4C3D-9E8F-0123456789AB",
    )
    assert result == "mobile_app_alices_iphone"


async def test_resolve_straight_apostrophe(hass: HomeAssistant) -> None:
    """A straight apostrophe gives mobile_app_alice_s_iphone."""
    result = await _resolve(hass, {"mobile_app_alice_s_iphone"}, name="Alice's iPhone")
    assert result == "mobile_app_alice_s_iphone"


async def test_resolve_uses_companion_app_registered_name(
    hass: HomeAssistant,
) -> None:
    """The name registered by the app wins over a device renamed in HA."""
    result = await _resolve(
        hass,
        {"mobile_app_alices_iphone", "mobile_app_phone_of_alice"},
        name="Phone of Alice",
        registered_name="Alice\u2019s iPhone",
    )
    assert result == "mobile_app_alices_iphone"


async def test_resolve_mobile_app_identifier_exact_fallback(
    hass: HomeAssistant,
) -> None:
    """The raw mobile_app identifier is still accepted as an exact name."""
    result = await _resolve(
        hass,
        {"mobile_app_smartphone_alice"},
        name="Unrelated",
        identifier="smartphone_alice",
    )
    assert result == "mobile_app_smartphone_alice"


async def test_resolve_never_picks_another_phone(hass: HomeAssistant) -> None:
    """A phone named "iPhone" must not match Bob's notify service."""
    result = await _resolve(
        hass, {"mobile_app_bob_s_iphone"}, name="iPhone", identifier="uuid-2"
    )
    assert result is None


async def test_resolve_device_of_another_integration(hass: HomeAssistant) -> None:
    """A device that mobile_app does not own falls back to its name."""
    entry = MockConfigEntry(domain="other_integration")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("other_integration", "x")},
        name="Smartphone Alice",
    )
    hass.services.async_register("notify", "mobile_app_smartphone_alice", AsyncMock())
    coord = _make_coordinator(hass)
    assert await coord._resolve_notify_service(device.id) == (
        "mobile_app_smartphone_alice"
    )
    coord.unload()


async def test_resolve_no_service_returns_none(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Must return None and name the expected service in the warning."""
    result = await _resolve(hass, set(), name="Alice\u2019s iPhone")
    assert result is None
    assert "notify.mobile_app_alices_iphone" in caplog.text


async def test_resolve_does_not_read_deprecated_config_entries(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """DeviceEntry.config_entries is deprecated (removed in HA 2027.10)."""
    await _resolve(hass, {"mobile_app_smartphone_alice"})
    assert "config_entries" not in caplog.text


# ===========================================================================
# _get_notify_translations
# ===========================================================================


async def test_get_notify_translations_falls_back_to_en(hass: HomeAssistant) -> None:
    """_get_notify_translations falls back to 'en' when primary language fails."""
    coord = _make_coordinator(hass)

    hass.config.language = "xx"

    translations = await coord._get_notify_translations("xx")
    assert isinstance(translations, dict)
    coord.unload()


async def test_get_notify_translations_handles_corrupt_file(
    hass: HomeAssistant,
) -> None:
    """_get_notify_translations returns empty dict when JSON parsing fails."""
    coord = _make_coordinator(hass)

    with patch("builtins.open", side_effect=Exception("corrupt")):
        translations = await coord._get_notify_translations("en")

    assert translations == {}
    coord.unload()


async def test_get_notify_translations_returns_empty_for_missing_common(
    hass: HomeAssistant,
) -> None:
    """_get_notify_translations returns {} when 'common' key is absent."""
    coord = _make_coordinator(hass)

    fake_json = '{"other_key": {}}'
    with patch("builtins.open", mock_open := MagicMock()):
        mock_open.return_value.__enter__.return_value.read.return_value = fake_json
        with patch("json.load", return_value={"other_key": {}}):
            translations = await coord._get_notify_translations("zz")

    assert translations == {}
    coord.unload()


async def test_get_notify_translations_falls_back_to_english(
    hass: HomeAssistant,
) -> None:
    """_get_notify_translations must return English keys when language file is absent."""
    coord = _make_coordinator(hass)

    import os

    original_exists = os.path.exists

    def fake_exists(path: str) -> bool:
        if path.endswith("zz.json"):
            return False
        return original_exists(path)

    with patch("os.path.exists", side_effect=fake_exists):
        result = await coord._get_notify_translations("zz")

    assert isinstance(result, dict)
    coord.unload()


# ===========================================================================
# NotificationCoordinator — several devices per user (#433)
# ===========================================================================


async def _resolve_by_device(device_id: str) -> str:
    return f"mobile_app_{device_id}"


async def test_async_notify_user_on_several_devices_notified_on_each(
    hass: HomeAssistant,
) -> None:
    """A user registered on several devices must appear on each of them."""
    coord = _make_coordinator(hass)
    coord.register(
        "e1", "Alice", _make_filter(), ["d_phone", "d_tablet"], _make_handler_mock()
    )
    # Legacy single-device value (str) is still accepted
    coord.register("e2", "Bob", _make_filter(), "d_phone", _make_handler_mock())

    with (
        patch.object(coord, "_resolve_notify_service", new=_resolve_by_device),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)

    sent = {
        c.args[1]: sorted(a["title"] for a in c.args[2]["data"]["actions"])
        for c in mock_call.call_args_list
    }
    assert sent == {
        "mobile_app_d_phone": ["Alice", "Bob"],
        "mobile_app_d_tablet": ["Alice"],
    }
    coord.unload()


async def test_async_notify_deduplicates_same_measurement(hass: HomeAssistant) -> None:
    """Every notify profile requests the same measurement: send it only once."""
    coord = _make_coordinator(hass)
    coord.register("e1", "Alice", _make_filter(), ["d1"], _make_handler_mock())
    coord.register("e2", "Bob", _make_filter(), ["d1"], _make_handler_mock())

    with (
        patch.object(coord, "_resolve_notify_service", new=_resolve_by_device),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)
        await coord.async_notify(70.0)
        assert mock_call.call_count == 1

        # A different weight is a new measurement
        await coord.async_notify(71.0)
        assert mock_call.call_count == 2
    coord.unload()


async def test_async_notify_same_weight_after_window_is_sent_again(
    hass: HomeAssistant, monkeypatch
) -> None:
    """The same weight on another weigh-in later on must be notified again."""
    from custom_components.bodymiscale import profile as profile_module

    now = [1000.0]
    monkeypatch.setattr(profile_module.time, "monotonic", lambda: now[0])

    coord = _make_coordinator(hass)
    coord.register("e1", "Alice", _make_filter(), ["d1"], _make_handler_mock())

    with (
        patch.object(coord, "_resolve_notify_service", new=_resolve_by_device),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)
        now[0] += 3600
        await coord.async_notify(70.0)

    assert mock_call.call_count == 2
    coord.unload()


async def test_action_discards_other_users_and_clears_notifications(
    hass: HomeAssistant,
) -> None:
    """Confirming one user must discard the measurement for the others.

    The notification must also be cleared on every phone that received it.
    """
    coord = _make_coordinator(hass)
    filter_alice, filter_bob = _make_filter(), _make_filter()
    handler_alice, handler_bob = _make_handler_mock(), _make_handler_mock()
    coord.register("e_alice", "Alice", filter_alice, ["d_alice"], handler_alice)
    coord.register("e_bob", "Bob", filter_bob, ["d_bob", "d_alice"], handler_bob)

    with (
        patch.object(coord, "_resolve_notify_service", new=_resolve_by_device),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)
        mock_call.reset_mock()

        hass.bus.async_fire(EVENT_MOBILE_APP_NOTIFICATION_ACTION, {"action": "ALICE"})
        await hass.async_block_till_done()

    handler_alice.accept_pending_measurement.assert_called_once()
    handler_alice.discard_pending_measurement.assert_not_called()
    handler_bob.discard_pending_measurement.assert_called_once()
    handler_bob.accept_pending_measurement.assert_not_called()

    cleared = {
        c.args[1]
        for c in mock_call.call_args_list
        if c.args[2]["message"] == "clear_notification"
    }
    assert cleared == {"mobile_app_d_alice", "mobile_app_d_bob"}
    for c in mock_call.call_args_list:
        assert c.args[2]["data"]["tag"] == NOTIFICATION_TAG
    coord.unload()


async def test_action_ignored_when_measurement_already_claimed(
    hass: HomeAssistant,
) -> None:
    """A tap with no pending measurement must not arm the filter."""
    coord = _make_coordinator(hass)
    notify_filter = _make_filter()
    handler = _make_handler_mock()
    handler.has_pending_measurement = False
    coord.register("e1", "Bob", notify_filter, ["d1"], handler)

    hass.bus.async_fire(EVENT_MOBILE_APP_NOTIFICATION_ACTION, {"action": "BOB"})
    await hass.async_block_till_done()

    assert notify_filter.is_confirmed() is False
    handler.accept_pending_measurement.assert_not_called()
    coord.unload()


def test_notification_filter_reset() -> None:
    """reset() must drop a confirmation that was not consumed."""
    notify_filter = NotificationFilter()
    notify_filter.confirm()
    notify_filter.reset()
    assert notify_filter.is_confirmed() is False


# ===========================================================================
# async_notify — only notify people who are home
# ===========================================================================


async def _notify_presence(
    hass: HomeAssistant, people: dict[str, str | None], weight: float = 70.0
) -> dict[str, list[str]]:
    """Notify Alice, Bob and Carol, each on their own phone.

    *people* maps a user to the state of their linked person (None: no
    person linked, "missing": a person entity that does not exist). Returns
    the users offered on each notify service.
    """
    coord = _make_coordinator(hass)
    for name, state in people.items():
        config: dict = {}
        if state is not None:
            entity_id = f"person.{name.lower()}"
            config[CONF_NOTIFY_PERSON] = entity_id
            if state != "missing":
                hass.states.async_set(entity_id, state)
        coord.register(
            f"e_{name}",
            name,
            _make_filter(),
            f"device_{name}",
            _make_handler_mock(config=config),
        )

    async def mock_resolve(device_id: str) -> str:
        return f"mobile_app_{device_id}"

    with (
        patch.object(coord, "_resolve_notify_service", new=mock_resolve),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(weight)
    coord.unload()
    return {
        call.args[1]: [a["title"] for a in call.args[2]["data"]["actions"]]
        for call in mock_call.call_args_list
    }


async def test_async_notify_skips_person_away(hass: HomeAssistant) -> None:
    """Only the users whose person is home are notified."""
    sent = await _notify_presence(
        hass, {"Alice": "home", "Bob": "home", "Carol": "not_home"}
    )
    assert sent == {
        "mobile_app_device_Alice": ["Alice"],
        "mobile_app_device_Bob": ["Bob"],
    }


async def test_async_notify_other_zone_is_away(hass: HomeAssistant) -> None:
    """A person in another zone is not home."""
    sent = await _notify_presence(hass, {"Alice": "home", "Carol": "Work"})
    assert list(sent) == ["mobile_app_device_Alice"]


@pytest.mark.parametrize("state", ["unknown", "unavailable", "missing"])
async def test_async_notify_unknown_presence_counts_as_home(
    hass: HomeAssistant, state: str
) -> None:
    """An unknown, unavailable or missing person entity counts as home."""
    sent = await _notify_presence(hass, {"Alice": "home", "Carol": state})
    assert set(sent) == {"mobile_app_device_Alice", "mobile_app_device_Carol"}


async def test_async_notify_without_person_always_notified(
    hass: HomeAssistant,
) -> None:
    """A user with no linked person is notified as before."""
    sent = await _notify_presence(hass, {"Alice": "not_home", "Bob": None})
    assert list(sent) == ["mobile_app_device_Bob"]


async def test_async_notify_nobody_home_notifies_everyone(
    hass: HomeAssistant,
) -> None:
    """If nobody linked is home, everyone is notified so the weigh-in isn't lost."""
    sent = await _notify_presence(
        hass, {"Alice": "not_home", "Bob": "not_home", "Carol": "not_home"}
    )
    assert len(sent) == 3


async def test_async_notify_presence_on_a_shared_phone(hass: HomeAssistant) -> None:
    """On a shared phone, only the button of the person away disappears."""
    coord = _make_coordinator(hass)
    hass.states.async_set("person.child", "not_home")
    coord.register(
        "e1", "Parent", _make_filter(), "device_shared", _make_handler_mock(config={})
    )
    coord.register(
        "e2",
        "Child",
        _make_filter(),
        "device_shared",
        _make_handler_mock(config={CONF_NOTIFY_PERSON: "person.child"}),
    )
    with (
        patch.object(
            coord,
            "_resolve_notify_service",
            new=AsyncMock(return_value="mobile_app_shared"),
        ),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)

    titles = [a["title"] for a in mock_call.call_args[0][2]["data"]["actions"]]
    assert titles == ["Parent"]
    coord.unload()


async def test_async_notify_weight_filter_applies_before_presence(
    hass: HomeAssistant,
) -> None:
    """Nobody home falls back to the users who passed the weight filter only."""
    coord = _make_coordinator(hass)
    hass.states.async_set("person.alice", "not_home")
    hass.states.async_set("person.bob", "not_home")
    coord.register(
        "e1",
        "Alice",
        _make_filter(),
        "device_alice",
        _make_handler_mock(config={CONF_NOTIFY_PERSON: "person.alice"}),
    )
    coord.register(
        "e2",
        "Bob",
        _make_filter(),
        "device_bob",
        _make_handler_mock(
            config={
                CONF_NOTIFY_PERSON: "person.bob",
                CONF_NOTIFY_WEIGHT_MIN: 20.0,
                CONF_NOTIFY_WEIGHT_MAX: 40.0,
            }
        ),
    )

    async def mock_resolve(device_id: str) -> str:
        return f"mobile_app_{device_id}"

    with (
        patch.object(coord, "_resolve_notify_service", new=mock_resolve),
        patch(
            "homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock
        ) as mock_call,
    ):
        await coord.async_notify(70.0)

    assert [c.args[1] for c in mock_call.call_args_list] == ["mobile_app_device_alice"]
    coord.unload()
