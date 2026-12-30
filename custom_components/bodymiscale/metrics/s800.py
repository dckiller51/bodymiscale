"""Xiaomi S800 calculation mode (experimental).

Lean body mass uses the hand-to-foot BIA equation of Sun et al. 2003
(Am J Clin Nutr 77:331-40):

    men:   FFM = -10.68 + 0.65 H²/R + 0.26 W + 0.02 R
    women: FFM =  -9.53 + 0.69 H²/R + 0.17 W + 0.02 R

The other factors were adjusted to the Xiaomi Home app on two weigh-ins of one
man, whose impedance barely changed between them. So neither the unit of the
raw impedances (``RAW_PER_OHM``) nor the values for other people are confirmed.
The equation for women is not adjusted; it probably gives too much lean mass
and therefore too little body fat compared with the app.
"""

from ..models import Gender

# Difference between the app and the equation for men; unknown for women.
_LEAN_OFFSET_MALE = 0.24

# Shares of the lean body mass shown by the app.
WATER_OF_LEAN = 0.7405
BONE_OF_LEAN = 0.0535


def lean_body_mass(gender: Gender, h: float, w: float, z: float) -> float:
    """Lean body mass (kg) from height (cm), weight (kg) and impedance (ohm)."""
    index = h * h / z
    if gender == Gender.MALE:
        lean = -10.68 + 0.65 * index + 0.26 * w + 0.02 * z + _LEAN_OFFSET_MALE
    else:
        lean = -9.53 + 0.69 * index + 0.17 * w + 0.02 * z
    return max(0.0, min(lean, w * 0.98))
