"""
A temperature sweep with no tan delta peak whose Booij-Thoone shift factors
are known in closed form. Underscore-prefixed so it is never collected as a
test module, and free of app imports so the expected values are independent.
"""
import numpy as np

# Decades of a_T per C: log10 a_T = PEAKLESS_SLOPE * (T - T_ref) exactly.
PEAKLESS_SLOPE = -0.1


def peakless_sweep(T):
    """log10|E*| and tan delta at temperatures T in C. The loss angle rises
    linearly with T, and |E*| is absolute temperature times the modulus whose
    steps are (2/pi) * mean loss angle * step of log10 a_T."""
    T = np.asarray(T, dtype=float)
    delta = 0.1 + 0.004 * T
    # The integral of delta over T, which the trapezoid rule gives exactly.
    area = 0.1 * T + 0.002 * T ** 2
    log10_modulus = (6.0 + np.log10(T + 273.15)
                     + PEAKLESS_SLOPE * (2.0 / np.pi) * area)
    return log10_modulus, np.tan(delta)
