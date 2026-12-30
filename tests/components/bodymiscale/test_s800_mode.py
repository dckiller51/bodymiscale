"""Tests for the experimental S800 calculation mode."""

from __future__ import annotations

import pytest

from custom_components.bodymiscale.config_flow import _validate_calculation_mode
from custom_components.bodymiscale.const import (
    ALGO_S800,
    CONF_CALCULATION_MODE,
    CONF_GENDER,
    CONF_HEIGHT,
    CONF_IMPEDANCE_MODE,
    IMPEDANCE_MODE_DUAL,
    IMPEDANCE_MODE_NONE,
    IMPEDANCE_MODE_STANDARD,
)
from custom_components.bodymiscale.metrics.impedance import (
    get_bone_mass,
    get_fat_percentage,
    get_lbm,
    get_muscle_mass,
    get_water_percentage,
)
from custom_components.bodymiscale.models import Gender, Metric


def _calculate(gender: Gender) -> dict[Metric, float]:
    config = {
        CONF_GENDER: gender,
        CONF_HEIGHT: 175.0,
        CONF_CALCULATION_MODE: ALGO_S800,
        CONF_IMPEDANCE_MODE: IMPEDANCE_MODE_STANDARD,
    }
    metrics = {Metric.WEIGHT: 80.0, Metric.AGE: 40.0, Metric.IMPEDANCE: 500.0}
    for metric, function in (
        (Metric.LBM, get_lbm),
        (Metric.FAT_PERCENTAGE, get_fat_percentage),
        (Metric.WATER_PERCENTAGE, get_water_percentage),
        (Metric.BONE_MASS, get_bone_mass),
        (Metric.MUSCLE_MASS, get_muscle_mass),
    ):
        metrics[metric] = function(config, metrics)
    return metrics


def test_men() -> None:
    """Every value follows from the lean body mass."""
    result = _calculate(Gender.MALE)
    lean = -10.68 + 0.65 * 61.25 + 0.26 * 80 + 0.02 * 500 + 0.24
    assert result[Metric.LBM] == pytest.approx(lean)
    assert result[Metric.FAT_PERCENTAGE] == pytest.approx(100 - lean / 0.8)
    assert result[Metric.WATER_PERCENTAGE] == pytest.approx(lean / 0.8 * 0.7405)
    assert result[Metric.MUSCLE_MASS] == pytest.approx(lean * (1 - 0.0535))


def test_women() -> None:
    """Women have their own equation."""
    lean = -9.53 + 0.69 * 61.25 + 0.17 * 80 + 0.02 * 500
    assert _calculate(Gender.FEMALE)[Metric.LBM] == pytest.approx(lean)


@pytest.mark.parametrize(
    ("impedance_mode", "valid"),
    [
        (IMPEDANCE_MODE_STANDARD, True),
        (IMPEDANCE_MODE_NONE, False),
        (IMPEDANCE_MODE_DUAL, False),
    ],
)
def test_needs_single_impedance(impedance_mode: str, valid: bool) -> None:
    """The mode only works with the single impedance sensor."""
    errors: dict[str, str] = {}
    _validate_calculation_mode(
        {CONF_CALCULATION_MODE: ALGO_S800, CONF_IMPEDANCE_MODE: impedance_mode}, errors
    )
    assert (errors == {}) is valid
