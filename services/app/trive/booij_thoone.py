"""
Booij-Thoone shift factors from a fixed-frequency temperature sweep.

Booij & Thoone (1982, Rheol. Acta, doi 10.1007/BF01520701, eq. 34) give the
local Kramers-Kronig approximation delta ~ (pi/2) d log|E*| / d log omega.
At one measurement frequency, time-temperature superposition turns each step
between neighbouring temperatures into a step of log10 a_T:

    dlog10 a_T = (pi/2) * dlog10|E*| / mean(delta)

so a sweep's own moduli give its shift factors with no model fitted.
"""

import numpy as np

from .calibration import argmax_peak

# Rows whose tan delta falls below this are not referred to: each step divides
# by delta, so where the loss nearly vanishes noise in |E*| becomes decades of
# a_T.
BT_MIN_TAN_DELTA = 0.005

_KELVIN = 273.15


def _distinct(T, values):
    """Distinct temperatures ascending, each value averaged over its rows,
    and each row's index into the distinct temperatures."""
    T_u, inverse = np.unique(T, return_inverse=True)
    counts = np.bincount(inverse, minlength=len(T_u))
    means = [np.bincount(inverse, weights=v, minlength=len(T_u)) / counts
             for v in values]
    return T_u, inverse, means


def booij_thoone_log10_shift(T, E_stor, E_loss, T_ref,
                             rubber_correction=True):
    """
    log10 a_T of each row of a fixed-frequency temperature sweep, 0 at T_ref.

    Rows are taken in ascending temperature; where a temperature repeats,
    log10|E*| and the loss angle are averaged over its rows. With
    rubber_correction, |E*| above the tan delta peak T_peak is divided by
    T/T_peak in kelvin, since rubber elasticity makes it proportional to
    absolute temperature. The steps are summed from the coldest temperature
    and the value at T_ref, interpolated linearly, is subtracted.

    Parameters:
        T: temperatures in C, one per row.
        E_stor, E_loss: storage and loss moduli (E or G, any unit).
        T_ref (float): reference temperature in C, inside the sweep.
        rubber_correction (bool): apply the correction above T_peak.

    Returns:
        numpy.ndarray: log10 a_T per row, in the input's order.

    Raises:
        ValueError: for unequal lengths, a non-finite temperature, a modulus
            that is not positive and finite, fewer than two distinct
            temperatures, T_ref outside the sweep, or (with the correction
            on) no tan delta peak.
    """
    T = np.array(T, dtype=float)
    E_stor = np.array(E_stor, dtype=float)
    E_loss = np.array(E_loss, dtype=float)
    if not (T.ndim == E_stor.ndim == E_loss.ndim == 1
            and len(T) == len(E_stor) == len(E_loss)):
        raise ValueError(
            "Temperature, storage and loss columns must have equal lengths.")
    if not np.all(np.isfinite(T)):
        raise ValueError("Every temperature must be a finite number.")
    for name, E in (('storage', E_stor), ('loss', E_loss)):
        if not np.all(np.isfinite(E) & (E > 0)):
            raise ValueError(
                f"Booij-Thoone shift factors need every {name} modulus to be "
                "positive and finite.")
    if len(np.unique(T)) < 2:
        raise ValueError(
            "Booij-Thoone shift factors need at least two distinct "
            "temperatures.")
    if not T.min() <= T_ref <= T.max():
        raise ValueError(
            f"The reference temperature {T_ref:g} lies outside the sweep's "
            f"temperatures ({T.min():g} to {T.max():g}).")

    log_E = np.log10(np.hypot(E_stor, E_loss))
    delta = np.arctan2(E_loss, E_stor)

    if rubber_correction:
        order = np.argsort(T, kind='stable')
        try:
            T_peak = T[order][argmax_peak(E_loss[order] / E_stor[order])]
        except ValueError:
            raise ValueError(
                "The sweep has no tan delta peak, which the rubber "
                "correction above the glass transition needs.") from None
        above = T > T_peak
        log_E[above] -= np.log10((T[above] + _KELVIN) / (T_peak + _KELVIN))

    T_u, inverse, (log_E_u, delta_u) = _distinct(T, (log_E, delta))
    steps = (np.pi / 2) * np.diff(log_E_u) / (0.5 * (delta_u[1:]
                                                      + delta_u[:-1]))
    log_a_T = np.concatenate(([0.0], np.cumsum(steps)))
    log_a_T -= np.interp(T_ref, T_u, log_a_T)
    return log_a_T[inverse]


def booij_thoone_window(T, E_stor, E_loss, T_ref):
    """
    The rows a Booij-Thoone transform keeps, as a boolean mask in the
    input's order. Never raises.

    Over the distinct temperatures ascending, each with its averaged loss
    angle, keeps the contiguous run around the temperature nearest T_ref
    (the colder on a tie), stopping short of the first temperature on each
    side whose tan delta is below BT_MIN_TAN_DELTA. All False when tan delta
    at the start is itself below the floor.
    """
    T = np.asarray(T, dtype=float)
    E_stor = np.asarray(E_stor, dtype=float)
    E_loss = np.asarray(E_loss, dtype=float)
    keep = np.zeros(len(T), dtype=bool)
    if len(T) == 0:
        return keep
    with np.errstate(invalid='ignore', divide='ignore'):
        usable = (np.isfinite(E_stor) & np.isfinite(E_loss)
                  & (E_stor > 0) & (E_loss > 0))
        delta = np.where(usable, np.arctan2(E_loss, E_stor), np.nan)
        T_u, inverse, (delta_u,) = _distinct(T, (delta,))
        ok = np.tan(delta_u) >= BT_MIN_TAN_DELTA
        start = int(np.nanargmin(np.abs(T_u - T_ref))) \
            if np.any(np.isfinite(T_u)) else 0
    if not ok[start]:
        return keep
    lo = start
    while lo > 0 and ok[lo - 1]:
        lo -= 1
    hi = start
    while hi < len(T_u) - 1 and ok[hi + 1]:
        hi += 1
    in_run = np.zeros(len(T_u), dtype=bool)
    in_run[lo:hi + 1] = True
    return in_run[inverse]
