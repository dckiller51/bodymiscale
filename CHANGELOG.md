# Changelog

All notable changes to this project will be documented in this file.

<!--next-version-placeholder-->

## 2027.1.1

### 🧰 Maintenance

- **Deprecation warning with notification profiles**: "custom integration 'bodymiscale' accesses `DeviceEntry.config_entries`, which is deprecated". Since Home Assistant 2026.9, a device belongs to a single config entry, and the old attribute stops working in Home Assistant 2027.10. Bodymiscale now finds a phone's Companion App entry with Home Assistant's own helper, which also handles device ids stored before that change. Nothing changes for you. Fixes [#532](https://github.com/dckiller51/bodymiscale/issues/532).

## 2027.1.0

### ✨ New features

- **Notifications only for people at home**: with the interactive push notification method, each profile can now be linked to a person (or a `device_tracker`). That user is then only offered in the notification while the person is home, so household members who are away no longer get it. A person in another zone counts as away; an unknown or unavailable state counts as home; if none of the linked people is home, everyone is notified so the measurement isn't lost. Without a linked person, nothing changes. On a phone shared by several profiles, only the button of the person away disappears. Set it in the profile options.

## 2026.12.2

### ✨ New features

- **Arabic translation**: thanks to [@A-AL-ANAZI](https://github.com/A-AL-ANAZI) in [#518](https://github.com/dckiller51/bodymiscale/pull/518).

### 🧰 Maintenance

- **Deprecation warning at startup on Home Assistant 2026.12**: "The deprecated alias UNDEFINED was used from bodymiscale". Home Assistant 2026.12 renamed its "not set" value from `UNDEFINED` to `Undefined`, and the old name will be removed in 2027.12. Bodymiscale now uses `Undefined`, and still falls back to `UNDEFINED` on Home Assistant versions before 2026.12. Nothing changes for you. Fixes [#516](https://github.com/dckiller51/bodymiscale/issues/516).
- Tests made compatible with Home Assistant 2026.12, where device information became a dataclass.

## 2026.12.1

### 🔧 Bug fixes

- **Status stuck on "Problem" (`weight_low`) after every weigh-in with `xiaomi_ble`**: after a weigh-in, the scale keeps advertising small residual values (e.g. 1.75 kg) instead of 0. Bodymiscale already treated any reading below 10 kg as a scale reset, but only an exact 0 was ignored silently: any other value reported `weight_low`. Since this check runs before the profile filter, every profile sharing the scale switched to "Problem" until the next weigh-in. A reading below 10 kg is now always a silent scale reset: no problem, no measurement. Weights above 200 kg are still reported as `weight_high`. Fixes [#513](https://github.com/dckiller51/bodymiscale/issues/513).

## 2026.12.0

### 🔧 Bug fixes

- **Body composition recalculated without a weigh-in after a restart or a template reload**: an impedance sensor coming back from `unavailable` or `unknown` with its previous value was processed as a new reading, and so were the impedances replayed at startup. In dual-frequency mode, if the last weigh-in had lost its 250 kHz packet, the shared sensors held one user's 50 kHz and another user's 250 kHz impedance, and a restart or a template reload recomputed the body composition from that mix (e.g. body fat moving from 34.2 % to 33.7 % with no weigh-in). Such a value is now ignored, like the weight already was, and the composition is only recalculated on a real weigh-in. After a restart, the sensors keep their last values as before. A sensor that resets to `unknown` between weigh-ins (e.g. ESPHome) still counts as a new reading as soon as a new value arrives. Fixes [#509](https://github.com/dckiller51/bodymiscale/issues/509).
- **Notification profiles: no notification on iPhones named "Alice’s iPhone"**: bodymiscale guessed the notify service of each selected phone and failed when the name contained an apostrophe. iOS names phones like "Alice’s iPhone" by default, with a typographic apostrophe, so the notification was never sent and the measurement expired unassigned. The notify service is now found with Home Assistant's own naming rule, from the name registered by the Companion App (`notify.mobile_app_alices_iphone`). Only an exact service name is accepted: a phone named "iPhone" can no longer be matched to another user's phone (`notify.mobile_app_bob_s_iphone`). If no service is found, the warning names the one expected. Nothing to reconfigure. Fixes [#510](https://github.com/dckiller51/bodymiscale/issues/510).

## 2026.11.3

### 🔧 Bug fixes

- **Notification profiles: impedance lost, only the weight was updated**: in notification mode, the impedance received before the notification was sent was dropped, so after confirming, only the weight was updated and no body composition metric was calculated. This happened on every weigh-in with a stabilized sensor (the notification is sent once the measurement is stable, after the impedance has arrived, e.g. with the S400 in dual-frequency mode), and without one when the impedance was written just before the weight. The impedance of the current weigh-in is now kept until you confirm, while a reading from a previous weigh-in is still never reused. Fixes [#505](https://github.com/dckiller51/bodymiscale/issues/505).

## 2026.11.2

### 🔧 Bug fixes

- **Last measurement time not updated for a same-weight weigh-in with a stabilized sensor (weight range profiles)**: Home Assistant's Bluetooth integrations only update an entity whose value changed, so a weigh-in with exactly the same weight as the previous one leaves the weight sensor untouched. With a stabilized sensor configured, the stabilized OFF→ON transition was then ignored and the last measurement time did not move. Profiles using notifications were not affected. For the other profiles, the stabilized sensor now takes precedence, as it already did with notifications: on a real OFF→ON, the current weight is checked against the profile again and the last measurement time is updated. The weight range still decides which profile the weigh-in belongs to, and a stabilized sensor coming back from `unavailable` or a Home Assistant restart is not counted as a weigh-in. Reported in [#378](https://github.com/dckiller51/bodymiscale/issues/378).

## 2026.11.1

### 🔧 Bug fixes

- **Last measurement time not updated when the weight is the same as the previous weigh-in**: a weight sensor coming back from `unavailable` or `unknown` with its last value is ignored, so that a scale waking up and re-broadcasting its last reading is not counted as a measurement. A real weigh-in with exactly the same weight was ignored too. Such a weight is now held for a few seconds and counted as a new measurement when a fresh impedance reading or a stabilized OFF→ON confirms it. Fixes [lovelace-body-miscale-card#250](https://github.com/dckiller51/lovelace-body-miscale-card/issues/250).

## 2026.11.0

> 🙏 Thank you to [@RX14](https://github.com/RX14)

### ⚠️ Breaking changes

- **Sensor states now carry the full-precision value**: Bodymiscale used to round every metric twice before it reached Home Assistant (once in the calculation engine, once in the sensor), with Python's rounding, which does not round like the Xiaomi Home app on boundary values (e.g. 12.45 % was shown as 12.4 % instead of 12.5 %). Sensor states are now the unrounded calculated value, and rounding is left to the Home Assistant frontend through each sensor's display precision, as Home Assistant intends. Via [#486](https://github.com/dckiller51/bodymiscale/pull/486).
  - **This applies to every calculation mode** (Xiaomi — Zepp Life, Scientific, S400 and Xiaomi Home).
  - **Dashboards, entity pages and history graphs look the same**: they still show the default number of decimals.
  - **Templates, automations, notifications and exports** (InfluxDB, CSV…) that read the raw state will now get the unrounded value, e.g. `24.137462` instead of `24.1`. If you display a state in a message, round it in the template: `{{ states('sensor.john_fat') | float | round(1) }}`.

### ✨ Improvements

- **Display precision you can change**: Since the state is no longer pre-rounded, the **Display precision** option in each entity's settings now really works: you can show 2 or 3 decimals instead of the default, which previously only added trailing zeros.
- **Xiaomi Home mode (S400) closer to the app on rounding boundaries**: The firmware formulas now return full-precision values and keep only the firmware's own internal roundings (rounded fat mass for lean mass, stored bone value, water/protein chain). The final rounding is no longer done twice with Python's half-to-even rule. Via [#486](https://github.com/dckiller51/bodymiscale/pull/486).
- **Default display precision aligned with the Xiaomi Home app**: Bone mass, muscle mass, skeletal muscle mass, body cell mass (BCM), extracellular water (ECW) and intracellular water (ICW) now show 1 decimal by default instead of 2, in every calculation mode. Weight keeps 2 decimals. You can change it back in the entity settings.

### 🧰 Maintenance

- Declared the `health_wellbeing` integration category in the manifest.
- Bumped `actions/checkout` from 4 to 7 ([#481](https://github.com/dckiller51/bodymiscale/pull/481)).

## 2026.10.5

### 🔧 Bug fixes

- **Xiaomi Home mode now matches the S400 firmware itself**: [@RX14](https://github.com/RX14) ran the original S400 Pro firmware under qemu and compared it with the Xiaomi Home mode on more than 30,000 input combinations, then fixed every difference in [#478](https://github.com/dckiller51/bodymiscale/pull/478). Only 4 values in 30,411 still differ by 0.1, on exact rounding boundaries.
  - **Body age for children**: under 18, body age was always shown as 18. It now uses the firmware's youth rule (real age ± 1 year), and the reference body fat for 11-year-old girls is fixed (20 %, not 25 %).
  - **Water and protein**: the firmware forms protein first and gives the remainder to water. Values could differ from the app by 0.1, or by several points when protein reaches its 5 % floor.
  - **Lean mass, muscle and BMR**: lean mass is now weight minus the rounded fat mass, as on the scale. Muscle could differ by 0.1 kg and BMR by up to 3 kcal.
  - **Bone**: below 0.3 kg the firmware stores 0 kg.
- **Body fat floor**: in Xiaomi Home mode, a body fat below 5 % was shown as 5 % instead of the firmware's 3 % floor.

## 2026.10.4

🙏 A huge thank you to [@RX14](https://github.com/RX14), who reverse-engineered the S400 Pro firmware and shared its body composition formulas, smoothing rules and limits under the Apache-2.0 license, making the Xiaomi Home mode possible. Thanks also to everyone who shared their S400 weighings and app values in #349.

### ✨ New features

- **Xiaomi Home calculation mode (S400)**: A new **Xiaomi — Xiaomi Home (S400 only)** calculation mode uses the S400 firmware formulas, reverse-engineered by [@RX14](https://github.com/RX14), to give the same values as the Xiaomi Home app: body fat, lean mass, muscle, water, bone, protein, skeletal muscle, visceral fat, BMR and metabolic age (body age). On 10 S400 weighings reported with their app values, 4 match exactly on every metric, and metabolic age matches on 9. Only available in dual-frequency mode. **Existing S400 profiles are not changed**: they keep the scientific formulas until you select the new mode in the integration options. Closes [[#474](https://github.com/dckiller51/bodymiscale/issues/474)].
- **Notification sent to several phones**: With the interactive notification method, each profile can now select several mobile devices, so anyone in the household can confirm their weigh-in from their own phone (e.g. a child's profile on both parents' phones). Each phone receives a single notification listing the users registered on it. Existing configurations keep working unchanged. Closes [[#433](https://github.com/dckiller51/bodymiscale/issues/433)].

### 🔧 Bug fixes

- **Calculation mode clearer for the S400**: With the S400, choosing **Xiaomi — Zepp Life** silently used the S400 scientific formulas. The S400 now offers only **Scientific** or **Xiaomi Home**, and Zepp Life shows an error. Existing S400 profiles saved with Zepp Life are switched to **Scientific** automatically, which is what they already used: their values do not change.
- **S400 basal metabolism not updated**: In dual-frequency mode, BMR is calculated from lean body mass, but it was computed when the weight arrived, before the impedances, and never refreshed afterwards. It could keep the value of a previous weigh-in. It is now calculated once the impedances of the measurement are received.
- **Same measurement assigned to two users**: When several profiles were notified, a measurement confirmed by one user stayed pending for the others, so a second tap on another phone assigned it to a second user. Once a user confirms, the measurement is now discarded for the other profiles and the notification is cleared on every phone.
- **Duplicate notifications**: Every notification profile requested its own notification for the same measurement, so each phone was notified once per profile. Identical requests are now sent only once.

## 2026.10.3

### 🔧 Bug fixes

- **Weight in pounds above 200 lb flagged as "weight high"**: The 10–200 kg limits were checked before the pound-to-kg conversion, so a scale reporting in `lb` raised a "weight high" problem from 200 lb (≈ 90.7 kg). The conversion now happens first. Fixes [lovelace-body-miscale-card#149](https://github.com/dckiller51/lovelace-body-miscale-card/issues/149).
  - All Home Assistant mass units are now converted (`lb`, `st`, `oz`, `g`…), as well as common spellings used in template sensors (`lbs`, `pounds`, `Kg`…). A missing or unknown unit is still treated as kg, with a warning in the log.
  - Since the 10 kg minimum is now applied after conversion, readings below ≈ 22 lb are reported as "weight low" (they were previously accepted).

## 2026.10.2

> 🙏 Thank you to [@Triple-S](https://github.com/Triple-S)

### ✨ New features

- **Body type sensor**: The body type (obese, overweight, thick-set, lack-exercise, balanced, balanced-muscular, skinny, balanced-skinny, skinny-muscular) was already calculated and translated but never exposed as an entity. It is now available as an `enum` sensor, translated in all supported languages, for profiles with an impedance sensor (standard and dual-frequency modes). Its value appears after the next measurement. Closes [[#273](https://github.com/dckiller51/bodymiscale/issues/273)].

### 🔧 Improvements

- **S400 body score — muscle thresholds based on the Skeletal Muscle Index**: In S400 (dual-frequency) mode, the muscle part of the body score compared skeletal muscle mass (SMM) against total muscle mass thresholds scaled by an arbitrary 0.77 ratio. These thresholds were far too high and penalized most users (e.g. up to ~28 kg SMM for a 165 cm woman, while a typical value is ~18–22 kg). SMM is now compared against the Skeletal Muscle Index (SMI = SMM / height²) cut-points of Janssen et al. (2004), consistent with the Janssen equation already used to calculate SMM: 8.51 / 10.75 kg/m² for men and 5.76 / 6.75 kg/m² for women. **S400 body scores will usually increase.** Documented in `README_S400_UPGRADE.md`. Via [#458](https://github.com/dckiller51/bodymiscale/pull/458).

### 🔧 Bug fixes

- **Last measurement time moving without a new weighing**: `last_measurement_time` was stamped on every valid weight write. Scale integrations such as `xiaomi_ble` re-publish the last weight on every advertisement (idle packets, periodic rebroadcasts about every 50 minutes on the S200), so the timestamp kept moving without any new weighing, and it could also be reset when the scale entity came back after a Home Assistant restart.
  - When a `stabilized` sensor is configured, the timestamp is now updated only on its `OFF` → `ON` transition, and only for a profile that accepted the weight (another user's weighing no longer updates it).
  - The startup replay of the current sensor values no longer updates it.
  - Without a `stabilized` sensor, the behavior is unchanged: every new weight reading, even an identical one, updates it.
- **Repeated notification when the weight sensor comes back from `unavailable`**: When the scale's weight entity became unavailable and then reappeared with the same last value (e.g. Xiaomi S200), it was treated as a new measurement and a new "Who is weighing?" notification was sent. A weight sensor returning from `unavailable`/`unknown` with its last value is now ignored. After a reset to 0 (e.g. ESPHome scales), the next reading is always a new measurement. Closes [[#441](https://github.com/dckiller51/bodymiscale/issues/441)].

## 2026.10.1

### 🔧 Bug fixes

- **Notification sent without a new measurement**: Scale integrations such as `xiaomi_ble` re-publish the last known weight on every advertisement. Each of these writes triggered a new "Who is weighing?" notification, even though the `stabilized` sensor never turned `ON`.
  - When a `stabilized` sensor is configured, the notification is now sent only on its `OFF` → `ON` transition, using the weight read 1 second later (the binary sensor and the weight sensor are not written in a guaranteed order).
  - A `stabilized` sensor already `ON` when Home Assistant starts no longer sends a notification.
  - Without a `stabilized` sensor, an identical weight that is still awaiting confirmation is no longer notified again.
- **Weight-only measurement inheriting another user's impedance**: When a user weighed in without impedance (e.g. a child, or with socks), the impedance sensors were rewritten with the previous user's unchanged values, and Bodymiscale accepted them for the new profile. Impedance values that are only re-reported (`state_reported`, value unchanged) are now ignored; only a genuinely new impedance reading is used. If a profile already stored another user's impedance, reload the integration once after updating. Closes [[#459](https://github.com/dckiller51/bodymiscale/issues/459)].
- **Dual-frequency metrics frozen when packets arrive out of order**: In dual-frequency mode, metrics were only computed when `impedance_high` arrived, assuming it is always the last packet. When `impedance_low` arrived after it (Bluetooth proxies, delayed or lost packets), body fat, skeletal muscle mass, body cell mass and water stayed frozen until the integration was reloaded. Metrics are now computed when either frequency arrives, as soon as both readings belong to the same measurement (received within 15 seconds of each other), so a fresh reading is never combined with a stale one. The reload automation workaround is no longer needed. Closes [[#448](https://github.com/dckiller51/bodymiscale/issues/448)].

## 2026.10.0

> 🙏 Thank you to [@Triple-S](https://github.com/Triple-S)

### 🔧 Improvements & Bug Fixes

- **Minimum Home Assistant Version**: Bumped the minimum required Home Assistant version to **2026.9.0** to properly support modern registry features (`ChildDeviceInfo`), preventing startup import errors on older core versions. Closes [[#454](https://github.com/dckiller51/bodymiscale/issues/454)]
- **Body score calculation improvements**: Addresses the concerns raised in [[#426](https://github.com/dckiller51/bodymiscale/issues/426)]. The calculation logic has been cleaned up and made more readable while staying as close as possible to the original algorithms, making the functions easier to understand and maintain. Closes [[#426](https://github.com/dckiller51/bodymiscale/issues/426)] via [#450](https://github.com/dckiller51/bodymiscale/pull/450).

## 2026.9.0

> 🙏 Thank you to [@Triple-S](https://github.com/Triple-S)

### 🔧 Bug fixes

- Fixed metabolic age ceiling inconsistency in `get_metabolic_age()`. The Science calculation path was previously hard-capped at a fixed value of 80.0 via `check_value_constraints`, causing the sensor to get permanently stuck for heavier or older users, and disagreeing with the S400 mode ceiling. Science mode now consistently uses the dynamic ceiling `get_metabolic_age_clamped(...)` (up to 95) to match Dual-frequency behavior and remain informative. Legacy Xiaomi mode remains strictly untouched (hard-capped at 80.0) to preserve exact clone behavior with official application formulas. Closes [[#439](https://github.com/dckiller51/bodymiscale/issues/439)].
- Fixed metric dependency graph for calculations using impedance mode. Some metrics were calculated in the wrong order, causing incorrect values that only fixed themselves after a Home Assistant restart. The dependency graph now dynamically accounts for impedance mode changes.
  - Fixed Extracellular Water (ECW) calculations by adding its missing required dependencies for Total Body Water (TBW).
  - Fixed Intracellular Water (ICW) and ECW/TBW ratio dependencies, which now correctly rely on compartment TBW instead of `WATER_PERCENTAGE`.
- Fixed impedance value precision for the Xiaomi S400 scale. The integration was previously rounding impedance data to a precision of 1, but it now correctly passes through the raw values with their native 0.1 precision.

## 2026.8.0

### 🔧 Bug fixes

- Fixed Lean Body Mass (LBM) being systematically overestimated for **female** profiles in **Scientific** and **S400 (dual-frequency)** modes. The hardware-calibrated foot-to-foot formula lacks a sex term; cross-validation against reference data (Xiaomi Home app, clinical literature) shows female LBM was ~16 % too high, causing downstream errors:

  - Body fat underestimated by ~12–15 percentage points
  - BMR (Katch-McArdle) overestimated by ~180 kcal
  - Muscle mass, bone mass, protein % and body score all skewed high
    A correction factor of **0.84** is now applied to female LBM in Science and Dual-frequency modes. Xiaomi Legacy mode is unchanged — it already compensates downstream via its `adjust`/`coeff` constants. Closes [#412](https://github.com/dckiller51/bodymiscale/issues/412).

- Fixed HA 2027.8.0 deprecation warning on the umbrella entity (`bodymiscale.<name>`) by returning `None` for `device_info` when the entity is not bound to a config-entry platform. Sensors remain correctly attached to the device.
- Fixed an issue where the `stabilized` binary sensor and notify weight limits remained stuck in the memory after being removed in the options flow. Clearing these fields now correctly removes them from the entry configuration.

## 2026.7.0

### ✨ New features

- Added optional `stabilized` binary sensor support (`CONF_SENSOR_STABILIZED`)
  — when configured, recalculation fires immediately when the sensor turns `ON`,
  bypassing the 5-second debounce window. This eliminates the measurement delay
  for scales that expose a stabilization signal (e.g. Xiaomi S400 via ESPHome
  or xiaomi_ble).

- Switched state tracking from `state_changed` to `state_changed` + `state_reported`
  — the handler now listens to both events. `state_reported` fires on every write
  from the scale, even when the value is identical to the previous one. This ensures
  `last_measurement_time` is always updated and recalculation always triggers,
  regardless of whether the weight has changed between two weighings.

### 🔧 Bug fixes

- Fixed impedance leaking across profiles when using the weight-range
  identification method (method 2) — when a measurement was rejected by a
  profile's weight filter, `_last_accepted_weight` was not cleared and kept
  the profile's own previous weight. The next impedance reading was then
  re-validated against that stale weight, which still fell within the
  profile's range, so it was wrongly accepted even though it belonged to a
  different user's weighing. `_last_accepted_weight` is now reset whenever
  a weight measurement is rejected by the profile filter.
  Closes [#397](https://github.com/dckiller51/bodymiscale/issues/397).

- Fixed interactive NOTIFY push notification being resent on every Home
  Assistant restart / integration reload when the physical scale sensor
  doesn't reset after a weighing and keeps exposing its last value. The
  initial sensor-state replay performed at startup (used to prime problem
  status and derived metrics) was being treated as a genuine new
  measurement and re-entered the interactive notification flow. A
  `_bootstrapping` flag now suppresses the notification side effect during
  this initial replay.
  Closes [#393](https://github.com/dckiller51/bodymiscale/issues/393).

## 2026.5.6

### 🔧 Bug fixes

- Refactored metric recalculation to use topological ordering — all derived
  metrics are now computed in a single deterministic pass (BMI → LBM →
  FAT_PERCENTAGE → ... → BODY_SCORE), eliminating redundant cascade
  recalculations.
- Fixed double/redundant recalculations when weight and impedance arrive as
  separate state updates — a `_settling` flag now blocks intermediate
  recalculations until the debounce window elapses. A 5-second debounce
  (`RECALCULATION_DEBOUNCE` in `const.py`) ensures all sensors (weight,
  impedance_low, impedance_high) have settled before the single recalculation
  fires.
  Closes [#378](https://github.com/dckiller51/bodymiscale/issues/378).
- Fixed `last_measurement_time` updating twice per measurement cycle (once on
  weight, once on impedance) — timestamp is now stamped once in
  `_on_debounce_elapsed` after all sensors have settled.
  Closes [#378](https://github.com/dckiller51/bodymiscale/issues/378).
- Fixed renamed `bone_cell_mass` to `bcm` in attributes to match the
  bodymiscale component attribute name.

## 2026.5.5

### 🔧 Bug fixes

- Fixed sensor name translations not being applied in the UI [[#222](https://github.com/dckiller51/bodymiscale/issues/222)] — `_attr_name` was overriding `translation_key` for all entities. The main umbrella entity now sets its name explicitly while normal sensors delegate name resolution to HA via `translation_key`

## 2026.5.4

### 🌍 Translations

- Added `nearest_weight`, `initial_weight` and `nearest_tolerance` translations for all supported languages (DA, DE, ES, FR, IT, NL, PL, pt-BR, RO, RU, SK, zh-Hans, zh-Hant).

## 2026.5.3

> 🙏 Thank you to [@Eskander](https://github.com/Eskander) for contributing the `nearest_weight` profile method — [[#379](https://github.com/dckiller51/bodymiscale/pull/379)].

### 🆕 New features

#### Nearest-weight profile method

- New `nearest_weight` profile method — automatically assigns a measurement to the
  user whose current weight is closest to the sensor value, following the approach
  proposed in [#11 (comment)](https://github.com/dckiller51/bodymiscale/issues/11#issuecomment-2009918440).
  Closes [#373](https://github.com/dckiller51/bodymiscale/issues/373).
- Configurable tolerance (`nearest_tolerance`, default ±5 kg) — measurement is
  rejected if no user's current weight falls within the tolerance window.
- `initial_weight` field — seeds the user's current weight on first setup so the
  filter is operational immediately without waiting for a prior accepted measurement.
- Tie-breaking: when two users are equidistant, the match is awarded alphabetically.

---

### ⚙️ Changes

#### New constants (`const.py`)

- `PROFILE_METHOD_NEAREST`
- `CONF_INITIAL_WEIGHT`
- `CONF_NEAREST_TOLERANCE`

---

### 🔧 Bug fixes

- Fixed `async_step_profile` exceeding pylint branch limit — extracted `_validate_weight`, `_validate_nearest` and `_validate_notify` as module-level helpers.

## 2026.5.2

### Bug Fixes

- Fix notification service resolution failing for devices with accented names (e.g. `Smartphone Frédéric` → `mobile_app_smartphone_frederic`) by applying Unicode NFKD normalization before fuzzy matching in `_resolve_notify_service`.

## 2026.5.1

### Bug Fixes

- Set minimum Home Assistant version to **2026.3.0** (Python 3.14 required) [[#374](https://github.com/dckiller51/bodymiscale/issues/374)].

## 2026.5.0

> 🙏 This release is dedicated to [@mano3m](https://github.com/mano3m), whose PR [#355](https://github.com/dckiller51/bodymiscale/pull/355) was the inspiration and technical foundation for this version — state restoration, Dutch translations, profile ID filtering and weight range filtering. Thank you for this outstanding contribution.

### 🆕 New features

#### Profile system and interactive notifications

- New `profile.py` — complete profile management architecture:
  - `NotificationCoordinator`: central coordinator for sending interactive push notifications to mobile devices
  - Notification translations loaded dynamically based on HA server language (`_get_notify_translations`)
  - Added optional weight pre-filter for notification profiles (`notify_weight_min` / `notify_weight_max`) — when configured, a notification is only sent to a user if the measured weight falls within their range, allowing up to 5+ users to share the same scale without exceeding the 3-action limit on mobile notifications
  - `ProfileFilter` (ABC) + implementations `NoFilterProfile`, `WeightRangeFilter`, `ProfileIdFilter`: automatic profile selection based on measured weight, a sensor identifier, or no filter
  - `build_profile_filter()`: factory that instantiates the correct filter based on configuration
  - Support for 4 profile detection methods: `none`, `weight_range`, `notification`, `profile_id`
- New sensor `sensor.profile_id` — active profile identifier during a weigh-in

#### Dutch translations

- Added `translations/nl.json`

#### Impedance sensors created by the integration

- bodymiscale now creates its own impedance sensors (no more external `input_number` helpers needed for storage)
- Automatic state restoration on startup via `RestoreSensor` — no more `unknown` state after HA restart

#### Improved cold start

- Current state of scale sensors is read at startup in `BodyScaleMetricsHandler.__init__` — calculations are available immediately without waiting for a new weigh-in, including after migration from a previous version

---

### ⚙️ Changes

#### Restructured config flow (VERSION 1 → 4)

- Added `async_migrate_entry` — automatic migration of existing v1, v2 and v3 config entries:
  - v1 → v2: move `name`/`birthday`/`gender` to `data`, move `height`/sensors to `options`
  - v2 → v3: add `impedance_mode` and `calculation_mode`, purge `last_measurement_time`
  - v3 → v4: add `profile_method`
- Refactored form schemas into 4 distinct functions:
  - `_get_user_schema` — identity (name, birthday, gender)
  - `_get_modes_schema` — height, impedance mode, calculation mode, profile method
  - `_get_sensors_schema` — scale sensors
  - `_get_profile_schema` — profile method and notification
- Removed `_get_impedance_schema` and `_get_main_options_schema` (replaced)
- Added `_purge_impedance_keys`, `_purge_other_method_keys`, `_validate_weight_range`
- Removed manual `last_measurement_time` sensor configuration — bodymiscale now manages the timestamp automatically from `state.last_changed` after each valid measurement, simplifying setup and avoiding stale timestamps

#### Internal metrics (`metrics/__init__.py`)

- New `_MetricsStore` — internal store with differentiated TTL between source metrics (weight, impedance) and derived metrics, replaces the simple dict

#### New constants (`const.py`)

- `CONF_NOTIFY_DEVICE_ID`, `CONF_NOTIFY_SERVICE` — notification configuration
- `CONF_NOTIFY_WEIGHT_MIN`, `CONF_NOTIFY_WEIGHT_MAX` - weight range for the notification
- `CONF_PROFILE_ID`, `CONF_SENSOR_PROFILE_ID` — profile identification
- `CONF_PROFILE_METHOD`, `PROFILE_METHOD_NONE/NOTIFY/WEIGHT/ID`, `PROFILE_METHOD_OPTIONS`
- `CONF_WEIGHT_MIN`, `CONF_WEIGHT_MAX` — weight range for profile filter
- `EVENT_MOBILE_APP_NOTIFICATION_ACTION` — HA event for notification response
- `NOTIFICATION_COORDINATOR`, `NOTIFICATION_TAG`, `PENDING_MEASUREMENT_TIMEOUT`
- `MAIN_ENTITIES`, `CONSTRAINT_PROFILE_ID_MIN/MAX`

#### Developer tooling

- Migration from `setup.cfg` + `mypy.ini` + `requirements.txt` + `bandit.yaml` → unified `pyproject.toml`
- Replaced flake8/black/isort with **Ruff** (lint + format)
- Modernized `.devcontainer.json` — `astral-sh.ruff` extension, removed black/flake8/autopep8
- Added `.codespell-ignore` for scientific terms in docstrings
- `pre-commit`: added `codespell`, `yamllint`, `bandit` hooks

---

### 🗑️ Removals

- `cachetools` removed from `requirements` in `manifest.json` — no longer used
- `bandit.yaml` removed — bandit config migrated to `pyproject.toml`
- `setup.cfg`, `mypy.ini`, `requirements.txt` removed — consolidated into `pyproject.toml`

---

### 🔧 Bug fixes

- Fixed [[#362](https://github.com/dckiller51/bodymiscale/issues/362)] — `Metric.SKELETAL_MUSCLE_MASS` was incorrectly listed as a dependency of `Metric.BODY_SCORE` but is only available in dual frequency mode; removed from dependencies so body score is correctly calculated in single impedance mode
- Fixed [[#276](https://github.com/dckiller51/bodymiscale/issues/276)], [[#342](https://github.com/dckiller51/bodymiscale/issues/342)], [[#343](https://github.com/dckiller51/bodymiscale/issues/343)] — the S400 is now supported via profile ID filtering (the S400 sends a profile ID per user via BLE); note that the S400 uses its own calculation engine.
- Fixed [[#320](https://github.com/dckiller51/bodymiscale/issues/320)] — profile ID filtering is now natively supported; configure a profile ID sensor per user and bodymiscale will automatically route measurements to the correct profile
- Fixed [[#11](https://github.com/dckiller51/bodymiscale/issues/11)], [[#38](https://github.com/dckiller51/bodymiscale/issues/38)], [[#238](https://github.com/dckiller51/bodymiscale/issues/238)], [[#252](https://github.com/dckiller51/bodymiscale/issues/252)], [[#282](https://github.com/dckiller51/bodymiscale/issues/282)] — profile filtering (weight range, profile ID, notification) allows multiple users to share the same scale sensors; combined with automatic state restoration, dedicated per-user `input_number` helpers are no longer needed
- Fixed [[#171](https://github.com/dckiller51/bodymiscale/issues/171)], [[#235](https://github.com/dckiller51/bodymiscale/issues/235)], [[#330](https://github.com/dckiller51/bodymiscale/issues/330)] — TTLCache expiry during reload caused metrics to be cleared for all but the first user to trigger a callback; replaced by `_MetricsStore` which preserves source metrics independently per user across restarts and reloads
- Possibly fixed [[#117](https://github.com/dckiller51/bodymiscale/issues/117)] — the new `_MetricsStore` with differentiated TTL ensures derived metrics are recalculated even when source values are unchanged
- Fixed [[#37](https://github.com/dckiller51/bodymiscale/issues/37)] — automatic state restoration via `RestoreSensor` ensures all metrics persist across restarts and reloads
- YAML → UI migration: `birthday`, `height` and impedance sensors correctly preserved when migrating from an old YAML config to UI configuration
- Fixed metric dependency graph being shared across all profile instances — `depended_by` was mutated on global `_METRIC_DEPS` objects, causing each metric recalculation to fire N times (where N = number of configured users). Each `BodyScaleMetricsHandler` now owns an isolated copy of the dependency graph.

---

### 📐 Blueprint

- **Blueprint**: Updated `interactive_notification_user_selection_weight_data_update.yaml`. (thank you @DJaeger)
  - Added **dual-impedance** support (Low & High Frequency) for Xiaomi S400 scales.
  - Integrated smart Min/Max sorting for LF/HF values.
  - Added 30s data freshness check for improved accuracy.
  - Added 2-decimal rounding for assistance mode.

## 2026.4.5

### 🐛 Bug Fixes

- **Water Percentage (Dual Mode):** Corrected the displayed water percentage in
  S400 dual-frequency mode. The Deurenberg formula was producing physiologically
  implausible values (>90% for BMI <28), which were then clamped to 73%. The
  displayed percentage now consistently uses the **Pace & Rathbun (1945)**
  constant (`(100 − fat%) × 0.73`), expressing TBW as a percentage of **total
  body weight** (~55–65% typical range) rather than an inflated figure. The
  underlying Deurenberg TBW liters are still used internally for ECW/ICW/BCM
  compartment calculations. (Fixes [#360](https://github.com/dckiller51/bodymiscale/issues/360)).

- **Skeletal Muscle Mass (Standard Mode):** Fixed an issue where
  `skeletal_muscle_mass` was incorrectly exposed as an attribute in standard
  (single-frequency) mode. This metric now only appears in **dual-frequency
  mode**.

## 2026.4.4

### ⚠️ IMPORTANT: Scientific Engine Overhaul

This version replaces the experimental Lukaski-based equations with a more robust clinical model specifically optimized for S400 dual-frequency hardware. Users may notice slight shifts in their metrics as we move towards higher physiological accuracy and better medical alignment.

### 🚀 S400 Dual-Frequency Enhancements

- **Full Engine Replacement:** Replaced experimental Lukaski core with a clinical-grade multi-frequency suite:

  - **LBM:** New hardware-calibrated equation utilizing $Z_{lf}$ (50 kHz) to eliminate the "over-fat" bias common in consumer foot-to-foot scales.
  - **TBW (Total Body Water):** Implemented **Deurenberg et al. (1995)** utilizing $Z_{hf}$ (250 kHz), offering superior validation against isotope dilution.
  - **ECW (Extracellular Water):** Introduced **De Lorenzo et al. (1997)** for precise fluid partitioning.
  - **BMR:** Replaced statistical models with **Katch-McArdle (1996)** (`370 + 21.6 × LBM`). This prioritizes actual measured Lean Body Mass, providing much higher accuracy for athletic or overweight users.
  - **Metabolic Age:** Now calculated using a BMR-relative ratio, reflecting actual metabolic health based on measured cellular activity.

- **New Exclusive Metrics:** Unlocked 5 clinical sensors for dual-frequency mode:
  - `extracellular_water` (ECW) & `intracellular_water` (ICW).
  - `ecw_tbw_ratio`: Key indicator for hydration and nutritional status (Normal: 37–39%).
  - `body_cell_mass` (BCM): The metabolically active compartment of your body.
  - `skeletal_muscle_mass` (SMM): **Janssen et al. (2000)** equation, validated against MRI.

### 🧪 Science & Global Changes

- **BMR (Science Mode):** Standardized to the **Schofield (WHO)** equation for all non-dual
  devices, ensuring alignment with international health standards.
- **Water (Science Mode):** Now uses the **Pace & Rathbun (1945)** constant (73% of lean mass)
  instead of the Xiaomi 70% factor, for better physiological accuracy.
- **Protein Calculation:** Shifted to the **Wang et al. (1999)** molecular compartment model.
  Proteins are now calculated as a stable 19.5% fraction of LBM for better cross-metric
  consistency (applies to both Science and S400 modes).
- **Body Score:** Minimum score clamped to **10** (previously 0) to distinguish a
  low-but-measurable result from an unavailable metric.
- **Home Assistant Integration:** New sensor entities for the 5 S400 metrics are created
  automatically when `impedance_mode: dual` is detected.

## 2026.4.3

- **Added (Experimental):** Dual-frequency impedance support for Xiaomi S400 and compatible scales. A new `impedance_mode` selector in the integration configuration allows choosing between `None`, `Standard` (single-frequency), and `Dual-frequency S400` (50 kHz + 250 kHz). ⚠️ The S400 dual-frequency mode is **experimental** — formulas are calibrated on a single reference point and results may vary depending on your body composition and scale firmware. Help us improve them: [#349](https://github.com/dckiller51/bodymiscale/issues/349).
- **Added:** New `impedance_low` and `impedance_high` sensor entities exposed when dual-frequency mode is active.
- **Added:** Separate `calculation_mode` and `impedance_mode` settings. `calculation_mode` (Xiaomi / Scientific) applies only to standard single-frequency mode. The S400 dual-frequency mode uses its own dedicated formulas regardless of this setting.
- **Changed:** Calculation modes are now clearly separated by purpose — `Xiaomi` replicates
  the Zepp Life / Mi Fit app results exactly, `Scientific` uses WHO-recommended equations,
  and `S400` uses its own dedicated dual-frequency adapted formulas.
  _(Note: the specific equations for Scientific and S400 modes were revised in 2026.4.4.)_
- **Fixed:** Migration path from config entry version 2 → 3 now correctly sets `impedance_mode` based on existing sensor configuration.

## 2026.4.2

- **Improved:** Enhanced measurement processing to ensure calculations (BMI, body fat, etc.) are triggered even when weight or impedance values remain identical to the previous reading. (Fixes [#346](https://github.com/dckiller51/bodymiscale/issues/346)).

## 2026.4.1

- **Fixed:** Fixed floating-point discrepancies in sensor history by implementing consistent rounding logic (Fixes [#341](https://github.com/dckiller51/bodymiscale/issues/341)).

## 2026.4.0

- **Added:** New "Scientific" calculation mode for BMR and Body Composition, selectable in the integration configuration (Fixes [#337](https://github.com/dckiller51/bodymiscale/issues/337)).
- **Added:** Hybrid "Last Measurement Time" logic. The sensor is now always available and uses state.last_changed as a fallback if no source sensor is provided (Fixes [#335](https://github.com/dckiller51/bodymiscale/issues/335)).
- **Improved:** Metric recalculation trigger. Sensors now refresh immediately when weight or impedance states change in Home Assistant, even if the values are identical.
- **Fixed:** Better handling of TIMESTAMP sensors to prevent "Unavailable" states after a restart
- **Changed:** Timestamps are now generated by Home Assistant instead of the ESP32. This fixes time sync issues and improves reliability for the weight_impedance_update.yaml blueprint (thank you @cavemancave).

## 2026.1.0

- **Updated:** Russian translation (thank you @denser).

## 2025.9.0

- **Added:** Danish language support (thank you @Milfeldt).
- **Fixed:** Fixed pylint warnings regarding BaseException and Exception in the configuration file.
- **Fixed:** Automatic code formatting with Black and import reorganization with isort.
- **Fixed:** Fixed mypy errors related to incorrect types for state and datetime.
- **Changed (Development):** Updated the development environment to use **Python 3.13**.
- **Changed:** Automatic conversion of sensor values to float with exception handling.
- **Removed:** Unnecessary suppressions in pylintrc.
- **Removed:** Obsolete option abstract-class-little-used removed from Pylint configuration.

## 2025.4.0

- **Fix:** Ensure Bodymiscale entity attributes (including metrics and last measurement time) persist correctly. The internal `TTLCache` used for storing entity attributes has been replaced with a standard dictionary to prevent data loss when only the last measurement time sensor updates.
- **Refactor:** The `TTLCache` in `BodyScaleMetricsHandler` (in `metrics.py`) is now used solely for internal optimization of metric calculations and distribution.
- **Added:** Ability to integrate your latest weight sensor. This integration creates a new sensor `last_measurement_time` and adds an attribute to the `Bodymiscale` component to display the last measurement time.
- **Updated:** Polish translation (thank you @witold-gren).
- **Added:** Slovakia language support (thank you @milandzuris).
- **Improved:** README presentation for better readability.

## 2024.6.0

- **Removed** The `group.py` file, as its functionality is no longer needed.

## 2024.1.3

- **Fixed:** Corrected an issue with the minimal Home Assistant version check.

## 2024.1.2

- **Fixed:** Another correction to the minimal Home Assistant version check.

## 2024.1.1

- **Changed:** Version number patch.

## 2024.1.0

- **Fixed:** [#218](https://github.com/dckiller51/bodymiscale/issues/218) - Set `state_class` as a class variable after installing Core 2024.1 beta (@edenhaus).

## 2023.11.2

- **Fixed:** Corrected the calculation issue when the main weight sensor is in pounds (lb).
- **Added:** Device class "weight" for weight, muscle mass, and bone mass sensors (thanks @5high, @impankratov).
- **Added:** Native unit of measurement "KILOGRAMS" for weight, muscle mass, and bone mass sensors. You can change the measurement units directly in the sensor. The conversion is automatic and will not impact the results.
- **Added:** Native unit of measurement "kcal" for the basal metabolism sensor.
- **Added:** Native unit of measurement "PERCENTAGE" for body fat, protein, and water sensors.
- **Added:** Display precision of 0 for the following sensors to display integer values: - Basal metabolism - Visceral fat - Metabolic age - Body score

## 2023.11.1

- **Added:** Traditional Chinese language support (thank you @yauyauwind).

## 2023.11.0

- **Changed:** The minimum Home Assistant version is now 2023.9.0.
- **Added:** Simple Chinese language support (thank you @5high).
- **Changed:** Version number format to calendar versioning (YYYY.MM.Patch).

## v3.1.2

- **Fixed:** [#27](https://github.com/dckiller51/bodymiscale/issues/27) and [#181](https://github.com/dckiller51/bodymiscale/issues/181) - Resolved the visceral fat result issue.

## v3.1.1

- **Changed:** Updated state body type and BMI label for translation.

## v3.1.0

- **Changed:** Updated state problems, body type, and BMI label for translation.
- **Updated:** Translations for DE, EN, ES, FR, IT, PL, PT-BR, RO, and RU.
- **Added:** Height limit low validation (#122).
- **Fixed:** Naming inconsistencies (#191).

## v3.0.9

- **Changed:** Moved DeviceInfo from entity to device registry.
- **Changed:** Used shorthand attributes.
- **Added:** Support for input type "number" in addition to "sensor" and "input_number".

## v3.0.8

- **Fixed:** [#173](https://github.com/dckiller51/bodymiscale/issues/173) - Resolved naming issues after installing Core 2023.7.0 (@edenhaus).
- **Added:** Logger to manifest (@edenhaus).

## v3.0.7

- **Changed:** Removed sensor body type from sensor, but it is still available as an attribute in the component.
- **Changed:** Refactored `async_setup_platforms` to `async_forward_entry_setups`.
- **Fixed:** Spanish translation (thank you @Nahuel-BM).

## v3.0.6

- **Added:** Spanish language support (thank you @Xesquy).

## v3.0.5

- **Changed:** Moved the `get_age` function to utils (thank you @Gerto).
- **Added:** `ATTR_AGE` to `state_attributes` (thank you @Gerto).

## v3.0.4

- **Added:** Support for input type "input_number" in addition to "sensor" (thank you @erannave).

## v3.0.3

- **Added:** Russian language support (thank you @glebsterx).

## v3.0.2

- **Added:** Romanian language support (thank you @18rrs).

## v3.0.1

- **Fixed:** [#104](https://github.com/dckiller51/bodymiscale/issues/104) - Subscribe to the correct handler.
- **Added:** Italian language support (thank you @mansellrace).
- **Added:** Polish language support (thank you @LukaszP2).

## v3.0.0

- **Changed:** Created a sensor for each attribute (@edenhaus).
- **Updated:** pt-BR translation (@dckiller51).
- **Updated:** FR translation (@dckiller51).
- **Updated:** Pylint from 2.13.9 to 2.14.3 (@dependabot).
- **Updated:** actions/setup-python from 3 to 4 (@dependabot).
- **Updated:** Mypy from 0.960 to 0.961 (@dependabot).
- **Removed:** YAML support and fixed config flow options (@edenhaus).
- **Updated:** pre-commit from 2.18.1 to 2.19.0 (@dependabot).
- **Updated:** github/codeql-action from 1 to 2 (@dependabot).

## v2.1.1

- **Fixed:** Error for iOS users where the birthday selection was not displayed.
- **Fixed:** Error in selecting a date lower than 1970.
- **Updated:** FR translation.

## v2.1.0

- **Added:** Config flow (thank you @edenhaus). YAML file is no longer used. You can now easily add users via the Home Assistant UI (Settings -> Devices & Services -> Add -> Bodymiscale).

## v2.0.0

Major update by @edenhaus, improving code quality and enabling development in a devcontainer.

- **Added:** Code quality tools (pre-commit).
- **Removed** Unused code (e.g., Holtek).
- **Used:** `@cached_property` to optimize calculations.
- **Adjusted:** Names and code to Python coding styles.
- **Updated:** CI actions.
- **Added:** Devcontainer for easier development.

## v1.1.5

- **Fixed:** Convert weight from lbs to kgs if your scale is set to this unit (thank you @rale).

- **Added:** Portuguese Brazilian language support (thank you @hudsonbrendon).

## v1.1.4

- **Updated:** `get_age` function to correctly calculate age from DOB (thank you @borpin).
- **Used:** Assignment expressions.

## v1.1.3

- **Updated:** README to indicate default integration availability in HACS.
- **Updated:** `iot_class` (thank you @edenhaus).

## v1.1.2

- **Updated:** For default integration in HACS.

## v1.1.1

- **Fixed:** Startup errors (thank you @stefangries).

## v1.1.0

- **Added:** Body score (thank you @alinelena).

## v1.0.0

- **Updated:** For the "181B" model: display the minimum score if the impedance sensor is unavailable.

## v0.0.8

- **Fixed:** Spelling error: "Lack-exerscise" to "Lack-exercise".

## v0.0.7

- **Updated:** Decimal handling (@typxxi).
- **Updated:** README (@typxxi).

## v0.0.6

- **Changed:** Attribute names to snake_case format (thanks to Pavel Popov).

## v0.0.5

- **Changed:** Renamed `HomeAssistantType` to `HomeAssistant` for integrations.

## v0.0.4

- **Fixed:** Startup error.
- **Updated:** README (@Ernst79).

## v0.0.3

Removed: Units for future custom card compatibility.

## v0.0.2

Implemented: Calculations (thanks to lolouk44).

## v0.0.1

Initial release.
