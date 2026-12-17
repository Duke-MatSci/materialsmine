"""
Peak estimates from a temperature sweep: estimate_tg, which the /extract/
route and scripts share to estimate Tg (the tan δ peak), and the peak finder
and edge warning behind it.
"""

import numpy as np
from scipy.signal import find_peaks


def argmax_peak(signal: np.ndarray) -> int:
    """
    Return the index of the most prominent peak in a 1-D signal.

    Uses scipy.signal.find_peaks with prominence=0.01 to locate candidate
    peaks and picks the one with the largest signal value.

    Parameters:
        signal (numpy.ndarray): 1-D array to scan for peaks.

    Returns:
        int: Index of the most prominent peak in signal.

    Raises:
        ValueError: If find_peaks returns no peaks.
    """
    assert isinstance(signal, np.ndarray) and signal.ndim == 1, \
        "signal must be a 1-D numpy.ndarray"
    peaks, _ = find_peaks(signal, prominence=0.01)
    if len(peaks) == 0:
        raise ValueError(
            "No peaks found. Try lowering the prominence parameter or enter the value manually."
        )
    return int(peaks[np.argmax(signal[peaks])])


def peak_edge_warning(peak_T: float, T: np.ndarray, label: str,
                      margin: float = 5.0):
    """
    Warn when an estimated peak temperature sits near the data's edge.

    A tan-δ or E-loss peak within margin °C of the measured range's end is
    suspect: the true peak may lie beyond the range, or the "peak" may be a
    boundary/instrument artifact (the failure mode that motivated this check —
    the bundled Agilus30 ramp's since-cropped tail rows spiked tan δ at the
    hot edge and dragged the Tg estimate 21 °C hot). The estimate itself is
    still used by the caller; this only produces the user-facing caution.

    Parameters:
        peak_T (float): Estimated peak temperature in °C.
        T (numpy.ndarray): 1-D array of the data's temperatures in °C.
        label (str): Display name for the message, e.g. 'Tg'.
        margin (float): Proximity threshold in °C. Defaults to 5.

    Returns:
        str | None: Warning message, or None when the peak is comfortably
        interior.
    """
    T = np.asarray(T, dtype=float)
    lo, hi = float(T.min()), float(T.max())
    if min(peak_T - lo, hi - peak_T) < margin:
        return (
            f"Estimated {label} = {peak_T:g} °C is within {margin:g} °C of the "
            f"edge of the data's temperature range ({lo:g} to {hi:g} °C); the "
            "true peak may lie outside the measured range or be an edge "
            f"artifact. Consider supplying {label} manually."
        )
    return None


def estimate_tg(temperatures, E_stor, E_loss):
    """
    Estimate Tg as the temperature at the tan δ (E_loss / E_stor) peak.

    Returns:
        tuple: (Tg in °C, edge warning from peak_edge_warning or None).
    """
    T = np.asarray(temperatures, dtype=float)
    tan_delta = (np.asarray(E_loss, dtype=float)
                 / np.asarray(E_stor, dtype=float))
    Tg = T[argmax_peak(tan_delta)]
    return Tg, peak_edge_warning(Tg, T, 'Tg')
