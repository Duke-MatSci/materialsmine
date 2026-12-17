"""
Time-temperature superposition applied to a data frame: collapsing a
temperature sweep onto a frequency master curve, and scattering a master curve
back across a temperature axis.

`shift` and `booij_thoone` supply a_T(T); this module decides which rows survive it, how an
uploaded shift table is interpolated, and — for the reverse direction, which is
visualization only — what to fall back to when no usable model exists.
"""

import numpy as np
import pandas as pd
from scipy.interpolate import interp1d

from .booij_thoone import booij_thoone_log10_shift, booij_thoone_window
from .shift import (hybrid_shift, inverse_hybrid_shift, inverse_wlf_shift,
                    wlf_log10_shift, wlf_shift)


# Drop master-curve rows whose |log10(a_T)| exceeds this (every model but
# 'BT', which keeps its own window instead); near the WLF
# singularity (T → T_ref − C2) shift factors blow up and overflow the Prony fit.
MAX_ABS_LOG10_SHIFT = 15.0

# Reference frequency / temperature for the frequency-domain visualization's
# inverse-WLF scatter; arbitrary but stable so the temperature axis stays
# comparable across uploads. In the upload's own frequency units, which are
# not inspected and are taken as rad/s.
VIS_REF_FREQUENCY = 1.0

# Sweep rows up to this many °C past a shift-factor file's temperature range
# are extrapolated along its end segment; rows further out are dropped.
SHIFT_TABLE_EDGE_TOLERANCE = 1.0

# Booij-Thoone reads a_T off a temperature sweep's own moduli, so a master
# curve has nothing to derive it from; the route and the inverse V2 refuse
# with this text.
BT_FREQUENCY_DOMAIN_MESSAGE = (
    "The Booij–Thoone shift model needs the temperature sweep itself; a "
    "frequency-domain master curve has no temperatures to derive it from. "
    "Use a shift-factor file instead."
)


def wlf_window(T, T_ref, C1, C2):
    """
    The rows a WLF transform keeps: those above the pole T_ref - C2 whose
    |log10 a_T| is at most MAX_ABS_LOG10_SHIFT. Never raises, so the rows
    near the pole can be dropped instead of failing the whole upload.
    """
    T = np.asarray(T, dtype=float)
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        log_a_T = wlf_log10_shift(T, T_ref, C1, C2)
        return (T > T_ref - C2) & (np.abs(log_a_T) <= MAX_ABS_LOG10_SHIFT)


def shift_table_curve(shiftData):
    """
    A shift-factor table's usable (temperatures, log10 a_T), ascending in
    temperature, with log10 a_T averaged over equal temperatures.

    Rows with a non-finite temperature or a non-finite or non-positive a_T
    are ignored. Raises ValueError if fewer than two distinct temperatures
    are left.
    """
    tbl = pd.DataFrame(shiftData)
    T = tbl['Temperature'].to_numpy(dtype=float)
    a_T = tbl['a_T'].to_numpy(dtype=float)
    usable = np.isfinite(T) & np.isfinite(a_T) & (a_T > 0)
    T_u, inverse = np.unique(T[usable], return_inverse=True)
    if len(T_u) < 2:
        raise ValueError(
            "The shift-factor file has fewer than two usable temperatures "
            "(rows with a positive, finite a_T at distinct temperatures)."
        )
    log_a = (np.bincount(inverse, weights=np.log10(a_T[usable]))
             / np.bincount(inverse))
    return T_u, log_a


def shift_table_shift(shiftData, T):
    """
    log10 a_T at temperatures T from a shift-factor table, interpolated in
    log10 a_T (see shift_table_curve), and the mask of the T within
    SHIFT_TABLE_EDGE_TOLERANCE of the table's temperature range. Inside
    that tolerance the end segments are extrapolated.
    """
    T_tab, log_a = shift_table_curve(shiftData)
    T = np.asarray(T, dtype=float)
    log_a_T = interp1d(T_tab, log_a, kind='linear', bounds_error=False,
                       fill_value='extrapolate')(T)
    in_range = ((T >= T_tab[0] - SHIFT_TABLE_EDGE_TOLERANCE)
                & (T <= T_tab[-1] + SHIFT_TABLE_EDGE_TOLERANCE))
    return log_a_T, in_range


def tts_temperature_to_frequency_V2(temp_sweep_data, shift_model, *,
                                    Tg=None, TC=None, C1=None, C2=None, Ea=None,
                                    shiftData=None):
    """
    Convert temperature-sweep viscoelastic data to frequency-sweep data via TTS.

    Computes a shift factor a_T per row and returns a new DataFrame at the
    reference temperature with shifted frequencies (Frequency * a_T). Rows are
    sorted by Temperature ascending before the shift is applied.

    The reference temperature is selected from shift_model: 'WLF' uses Tg
    (glass transition); 'hybrid' uses TC (WLF/Arrhenius crossover); 'BT'
    uses Tg.

    Parameters:
        temp_sweep_data (pd.DataFrame): Input data with columns
            ['Temperature', "E'", "E''"], optionally including 'Frequency'
            for the per-row measurement frequency. If 'Frequency' is absent,
            a frequency of 1.0 is assigned (a fixed-frequency DMA temperature
            sweep); like every frequency here it is taken as rad/s.
        shift_model (str): Which shift function to apply. 'WLF' uses
            wlf_shift on the rows wlf_window keeps; 'hybrid' uses hybrid_shift
            (Arrhenius at or below TC, WLF above); 'BT' derives a_T from the
            sweep's own moduli (booij_thoone_log10_shift, referred to Tg) on
            the rows booij_thoone_window keeps, needs one measurement
            frequency, and ignores C1, C2, Ea and TC; 'manual' requires
            shiftData and uses it directly.
        Tg (float): WLF reference temperature (used when shift_model == 'WLF').
            Also the reference temperature for 'BT'.
        TC (float): Hybrid WLF/Arrhenius crossover temperature (used when
            shift_model == 'hybrid').
        C1 (float): WLF equation parameter C1.
        C2 (float): WLF equation parameter C2.
        Ea (float): Arrhenius activation energy in kJ/mol; used only when
            shift_model == 'hybrid'.
        shiftData: Optional precomputed shift factors. When falsy (None,
            empty, etc.), shift factors are computed from shift_model with
            the supplied parameters. When truthy, must be convertible to a
            DataFrame with an 'a_T' column. If it also has a 'Temperature'
            column (as upload_init(..., 'shift') produces), a_T is interpolated
            in log10 space onto the data temperatures, so the shift file need
            not match the data file's row count or grid (log10 a_T is
            averaged over the file's equal temperatures; rows up to
            SHIFT_TABLE_EDGE_TOLERANCE past its temperature range are
            extrapolated, and rows further out are dropped). Without a
            'Temperature' column, a_T is used positionally and must match
            the row count of temp_sweep_data sorted by Temperature ascending.

    Returns:
        pd.DataFrame: Frequency-sweep data at T_ref with columns
        ['Frequency', 'Temperature', "E'", "E''"], sorted by Frequency with a
        fresh 0..N-1 index. Input temp_sweep_data is not mutated. Rows whose
        |log10(a_T)| exceeds MAX_ABS_LOG10_SHIFT are dropped (WLF-singularity
        guard), and under WLF so is every row at or below the pole
        Tg - C2 (see wlf_window), so the result may be shorter than the input.
        'BT' skips that guard: it drops the rows outside booij_thoone_window
        and any with a non-finite a_T. A shift table with temperatures also
        drops the rows more than SHIFT_TABLE_EDGE_TOLERANCE past its range.

    Raises:
        ValueError: If shift_model is 'manual' without shiftData, if a
            shift table has fewer than two usable temperatures or shares no
            temperature range with the sweep, or if no rows
            fall within the valid shift-factor window (|log10 a_T| bound).
            For 'BT' also: Tg missing, a Frequency column that varies, the
            loss at Tg below BT_MIN_TAN_DELTA, or any error from
            booij_thoone_log10_shift.
    """
    df = temp_sweep_data.sort_values('Temperature')
    T = df['Temperature'].to_numpy()

    if shiftData:
        a_T_df = pd.DataFrame(shiftData)
        assert 'a_T' in a_T_df.columns, \
            f"shiftData must have an 'a_T' column; got {list(a_T_df.columns)}. " \
            "shiftData should come from upload_init(..., 'shift') which guarantees this."
        if 'Temperature' in a_T_df.columns:
            # Interpolate a_T onto the data temperatures (in log10 space, since
            # shift factors span many decades) so the shift and data files need
            # not share a row count or grid; rows too far past the file's
            # range are dropped before the window guard below.
            log_a_T, in_range = shift_table_shift(shiftData, T)
            if not np.any(in_range):
                raise ValueError(
                    "The temperature sweep and the shift-factor file share "
                    f"no temperature range: the sweep spans {T.min():g} to "
                    f"{T.max():g} °C. Upload a shift-factor file that covers "
                    "the sweep's temperatures."
                )
            df, T = df.iloc[in_range], T[in_range]
            a_T = np.power(10.0, log_a_T[in_range])
        else:
            # Legacy positional form: a_T aligns row-for-row with the sorted data.
            a_T = a_T_df['a_T'].to_numpy()
            if len(a_T) != len(T):
                raise ValueError(
                    f"Shift file has {len(a_T)} rows but data file has {len(T)} rows. "
                    "Include a Temperature column in the shift file to interpolate, "
                    "or match the row counts."
                )
    elif shift_model == 'WLF':
        # Rows outside wlf_window get an infinite a_T, which the window check
        # below drops along with any other out-of-window row.
        in_window = wlf_window(T, Tg, C1, C2)
        a_T = np.full(len(T), np.inf)
        a_T[in_window] = wlf_shift(T[in_window], Tg, C1, C2)
    elif shift_model == 'hybrid':
        a_T = hybrid_shift(T, TC, C1, C2, Ea)
    elif shift_model == 'BT':
        if Tg is None:
            raise ValueError(
                "The Booij–Thoone shift model needs a reference temperature "
                "(Tg)."
            )
        if 'Frequency' in df.columns:
            freq = df['Frequency'].to_numpy(dtype=float)
            if not np.allclose(freq, freq[0], rtol=1e-6, atol=0.0):
                raise ValueError(
                    "The Booij–Thoone shift model needs one measurement "
                    "frequency, but the Frequency column varies between rows."
                )
        E_stor = df["E'"].to_numpy()
        E_loss = df["E''"].to_numpy()
        log_a_T = booij_thoone_log10_shift(T, E_stor, E_loss, Tg)
        in_window = booij_thoone_window(T, E_stor, E_loss, Tg)
        if not np.any(in_window):
            raise ValueError(
                f"The loss at the reference temperature {Tg:g} is too low to "
                "refer to (tan δ below the Booij–Thoone floor); pick a "
                "reference nearer the loss peak."
            )
        with np.errstate(over='ignore'):
            a_T = np.power(10.0, log_a_T)
        a_T[~in_window] = np.nan
    elif shift_model == 'manual':
        raise ValueError(
            "Manual shift model selected but no shift-factor file was provided. "
            "Upload a shift-factor file or pick 'WLF' or 'hybrid'."
        )
    else:
        assert False, (
            f"Unknown shift_model: {shift_model!r}; expected 'WLF', 'hybrid', "
            "'BT', or 'manual'. The route must restrict shift_model to this set."
        )

    T_ref = {'WLF': Tg, 'hybrid': TC, 'BT': Tg}.get(shift_model)  # None for 'manual'

    if shift_model == 'BT' and not shiftData:
        # BT's own window has dropped the low-loss rows; the 15-decade guard's
        # verdict would depend on T_ref, so only finite a_T is required here.
        keep = np.isfinite(a_T) & (a_T > 0)
        if not np.any(keep):
            raise ValueError(
                "No data rows have a usable Booij–Thoone shift factor.")
    else:
        # Drop rows outside the valid shift window (see MAX_ABS_LOG10_SHIFT).
        with np.errstate(divide='ignore', invalid='ignore'):
            keep = np.abs(np.log10(a_T)) <= MAX_ABS_LOG10_SHIFT
    if not np.any(keep):
        raise ValueError(
            "No data rows fall within the valid shift-factor window "
            f"(|log10 a_T| ≤ {MAX_ABS_LOG10_SHIFT:g}). The temperature range likely "
            "sits too close to the WLF T_ref − C2 singularity; narrow the range, "
            "adjust Tg/C2, use the hybrid model, or provide manual shift factors."
        )
    if not np.all(keep):
        df = df.iloc[keep]
        a_T = a_T[keep]

    source_omega = df['Frequency'].to_numpy() if 'Frequency' in df.columns else 1.0
    out = df.assign(Frequency=source_omega * a_T, Temperature=T_ref)
    canonical = ['Frequency', 'Temperature', "E'", "E''"]
    extras = [c for c in df.columns if c not in canonical]
    return out[canonical + extras].sort_values('Frequency').reset_index(drop=True)


def tts_frequency_to_temperature(
        freq_sweep_data: pd.DataFrame,
        omega_ref: float,
        T_ref: float,
        C1: float,
        C2: float,
) -> pd.DataFrame:
    """
    Convert frequency-sweep viscoelastic data to temperature-sweep data via TTS.

    For each row computes a_T = Frequency / omega_ref and inverts the WLF
    equation about T_ref to find the temperature that would produce that shift
    factor. The returned DataFrame is at the reference frequency omega_ref.

    Parameters:
        freq_sweep_data (pd.DataFrame): Input data with columns
            ['Frequency', "E'", "E''"].
        omega_ref (float): Reference frequency for shifting.
        T_ref (float): WLF reference temperature.
        C1 (float): WLF parameter C1.
        C2 (float): WLF parameter C2.

    Returns:
        pd.DataFrame: Temperature-sweep data at omega_ref with columns
        ['Frequency', 'Temperature', "E'", "E''"], sorted by Temperature with a
        fresh 0..N-1 index. Input freq_sweep_data is not mutated.

    Raises:
        ValueError: If the inverse-WLF computation hits a singularity.
    """
    omega = freq_sweep_data['Frequency'].to_numpy()
    a_T = omega / omega_ref
    shifted_T = inverse_wlf_shift(a_T, T_ref, C1, C2)

    return pd.DataFrame({
        'Frequency': np.full(len(omega), omega_ref),
        'Temperature': shifted_T,
        "E'": freq_sweep_data["E'"].to_numpy(),
        "E''": freq_sweep_data["E''"].to_numpy(),
    }).sort_values('Temperature').reset_index(drop=True)


def tts_frequency_to_temperature_hybrid(
        freq_sweep_data: pd.DataFrame,
        omega_ref: float,
        TC: float,
        C1: float,
        C2: float,
        Ea: float,
) -> pd.DataFrame:
    """
    Convert frequency-sweep viscoelastic data to temperature-sweep data via
    inverse hybrid TTS.

    The hybrid analog of tts_frequency_to_temperature: for each row computes
    a_T = Frequency / omega_ref and inverts the hybrid Arrhenius/WLF model
    about TC (inverse_hybrid_shift) to find the temperature that would
    produce that shift factor. The returned DataFrame is at the reference
    frequency omega_ref.

    Parameters:
        freq_sweep_data (pd.DataFrame): Input data with columns
            ['Frequency', "E'", "E''"].
        omega_ref (float): Reference frequency for shifting.
        TC (float): WLF/Arrhenius crossover temperature in °C.
        C1 (float): WLF parameter C1.
        C2 (float): WLF parameter C2.
        Ea (float): Arrhenius activation energy in kJ/mol.

    Returns:
        pd.DataFrame: Temperature-sweep data at omega_ref with columns
        ['Frequency', 'Temperature', "E'", "E''"], sorted by Temperature with a
        fresh 0..N-1 index. Input freq_sweep_data is not mutated.

    Raises:
        ValueError: If the inverse-hybrid computation hits a singularity or a
            frequency lies beyond the model's WLF horizon (see
            inverse_hybrid_shift).
    """
    omega = freq_sweep_data['Frequency'].to_numpy()
    a_T = omega / omega_ref
    shifted_T = inverse_hybrid_shift(a_T, TC, C1, C2, Ea)

    return pd.DataFrame({
        'Frequency': np.full(len(omega), omega_ref),
        'Temperature': shifted_T,
        "E'": freq_sweep_data["E'"].to_numpy(),
        "E''": freq_sweep_data["E''"].to_numpy(),
    }).sort_values('Temperature').reset_index(drop=True)


def _freq_to_temp_via_shift_table(freq_sweep_data: pd.DataFrame, shiftData,
                                  omega_ref: float) -> pd.DataFrame:
    """
    Map master-curve frequencies to temperatures using an uploaded shift table.

    This is the "manual" frequency→temperature inversion: for each master-curve
    point a_T = Frequency / omega_ref, and the temperature is read off the shift
    table by interpolating Temperature against log10(a_T) (shift factors span
    many decades, so interpolate in log space) — the inverse of the shiftData
    branch of tts_temperature_to_frequency_V2, on the same averaged table
    (shift_table_curve). Points beyond the table's a_T range are dropped.

    The shift table is used as data, not fit to a model. Physically a_T(T) is
    monotonic, but measurement noise in a_T can create local non-monotonicity
    (Temperature is the reliable axis). The monotonic trend direction is read
    from the two ENDS of the table (a flat table has no invertible trend), and
    the (log10 a_T, Temperature) pairs are then ordered by log10 a_T so np.interp
    gets the increasing x it requires; residual a_T noise cannot break the
    lookup and no table rows are dropped.

    Parameters:
        freq_sweep_data (pd.DataFrame): Master curve with columns
            ['Frequency', "E'", "E''"].
        shiftData: Shift factors convertible to a DataFrame with 'a_T' and
            'Temperature' columns (as upload_init(..., 'shift') produces).
        omega_ref (float): Reference (physical) frequency; a_T == 1 there.

    Returns:
        pd.DataFrame: Temperature-sweep data at omega_ref with columns
        ['Frequency', 'Temperature', "E'", "E''"], sorted by Temperature.
        Master-curve points beyond a shift table's a_T range are left out.

    Raises:
        ValueError, KeyError, AssertionError: If the shift table lacks the
            required columns, has fewer than 2 usable temperatures or no a_T
            trend, or no point lies within its a_T range.
            Callers treat any of these as "not usable" and fall back to a
            default view.
    """
    tbl = pd.DataFrame(shiftData)
    assert 'a_T' in tbl.columns and 'Temperature' in tbl.columns, (
        "manual frequency→temperature needs a shift table with 'a_T' and "
        "'Temperature' columns (from upload_init(..., 'shift'))."
    )
    T, log_a = shift_table_curve(tbl)

    # Temperature is the reliable axis; a_T carries the measurement noise. Order
    # by T and read the monotonic trend from the two ENDS of the table (cheap,
    # rather than scanning every row). A flat table has no invertible trend.
    # No model is fit and no table rows are dropped.
    # TODO: the robust long-term fix for noisy shift tables is to FIT a monotone
    # shift-factor model (reuse fit_wlf_coefficients / fit_hybrid_coefficients,
    # or a monotone spline) and invert that, and to expose that fit as a GUI
    # option — the frequency→temperature analog of the /fit-shift flow. That
    # would replace both this direct inversion and the universal-WLF fallback.
    if log_a[0] == log_a[-1]:
        raise ValueError("shift-table a_T does not vary across its temperature range.")

    # np.interp needs strictly-increasing xp: order the (log10 a_T, T) pairs by
    # log10 a_T. The a_T→T direction follows automatically from the sort.
    order = np.argsort(log_a)
    log_a, T = log_a[order], T[order]
    omega = freq_sweep_data['Frequency'].to_numpy()
    log_omega = np.log10(omega / omega_ref)
    inside = (log_omega >= log_a[0]) & (log_omega <= log_a[-1])
    if not np.any(inside):
        raise ValueError(
            "no master-curve point lies within the table's a_T range; the "
            "table may refer to a reference temperature other than the "
            "master curve's, or the frequencies may be in Hz rather than "
            "rad/s"
        )
    shifted_T = np.interp(log_omega[inside], log_a, T)

    return pd.DataFrame({
        'Frequency': np.full(len(shifted_T), omega_ref),
        'Temperature': shifted_T,
        "E'": freq_sweep_data["E'"].to_numpy()[inside],
        "E''": freq_sweep_data["E''"].to_numpy()[inside],
    }).sort_values('Temperature').reset_index(drop=True)


def tts_frequency_to_temperature_V2(freq_sweep_data: pd.DataFrame, shift_model, *,
                                    Tg=None, TC=None, C1=None, C2=None, Ea=None,
                                    shiftData=None,
                                    omega_ref: float = VIS_REF_FREQUENCY) -> pd.DataFrame:
    """
    Convert a frequency master curve to a temperature sweep via inverse TTS.

    Mirror image of tts_temperature_to_frequency_V2, used to build the
    temperature-axis visualization for a frequency-domain upload. Selection of
    the inverse-shift model (shiftData wins, matching the forward V2):

        1. manual — shiftData present → invert the shift table
           (_freq_to_temp_via_shift_table).
        2. WLF    — shift_model == 'WLF' with Tg, C1, C2 all supplied →
           analytic inverse WLF (tts_frequency_to_temperature / inverse_wlf_shift).
        3. hybrid — shift_model == 'hybrid' with TC, C1, C2, Ea all supplied →
           analytic inverse hybrid (tts_frequency_to_temperature_hybrid /
           inverse_hybrid_shift).

    Anything else raises. This used to degrade silently to a universal-WLF
    view (the pre-V2 hardcoded behavior) because the conversion is
    visualization-only and there was no way to warn without failing the whole
    /extract/ response; that left users looking at curves synthesized from
    constants they never chose, with no signal. Unusable inputs are the
    user's to fix, so they now surface as the route's normal 400-with-message:

        - WLF or hybrid with an incomplete parameter set names what is
          missing — the anchor (Tg or TC) is required in this domain, it
          cannot be estimated from a master curve,
        - a WLF/hybrid singularity, a frequency beyond the hybrid's WLF
          horizon, or an uninvertible shift table propagates instead of
          being papered over.

    Parameters:
        freq_sweep_data (pd.DataFrame): Master curve with columns
            ['Frequency', "E'", "E''"].
        shift_model (str): 'WLF', 'hybrid', or 'manual'; 'BT' without
            shiftData raises (BT_FREQUENCY_DOMAIN_MESSAGE).
        Tg (float): WLF reference temperature (used when shift_model == 'WLF').
        TC (float): WLF/Arrhenius crossover temperature (used when
            shift_model == 'hybrid').
        C1 (float): WLF parameter C1 (used for 'WLF' and 'hybrid').
        C2 (float): WLF parameter C2 (used for 'WLF' and 'hybrid').
        Ea (float): Arrhenius activation energy in kJ/mol (used when
            shift_model == 'hybrid').
        shiftData: Optional shift-factor table {'Temperature': ..., 'a_T': ...};
            when usable it takes priority (manual path).
        omega_ref (float): Reference (physical) frequency; a_T == 1 there.

    Returns:
        pd.DataFrame: Temperature-sweep data at omega_ref with columns
        ['Frequency', 'Temperature', "E'", "E''"], sorted by Temperature.
        Master-curve points beyond a shift table's a_T range are left out.

    Raises:
        ValueError: If the shift table cannot be inverted, shift_model is
            'BT' without a table, WLF or hybrid parameters are incomplete,
            or the inverse WLF/hybrid hits a singularity or the hybrid's WLF
            horizon.
    """
    if shiftData:
        try:
            return _freq_to_temp_via_shift_table(freq_sweep_data, shiftData, omega_ref)
        except (ValueError, KeyError, AssertionError) as exc:
            raise ValueError(
                "The uploaded shift-factor table could not be inverted to build "
                f"the temperature view ({exc}). Clean or replace the shift file, "
                "or switch to the WLF model."
            ) from exc
    if shift_model == 'manual':
        # Mirrors the forward transform's contract (which also raises here).
        raise ValueError(
            "Manual shift model selected but no shift-factor file was provided. "
            "Upload a shift-factor file or pick 'WLF'."
        )
    if shift_model == 'BT':
        raise ValueError(BT_FREQUENCY_DOMAIN_MESSAGE)
    if shift_model == 'hybrid':
        missing = [name for name, val in
                   (('Tc', TC), ('C1', C1), ('C2', C2), ('Ea', Ea))
                   if val is None]
        if missing:
            raise ValueError(
                f"Hybrid needs {', '.join(missing)} to build the temperature "
                "view for frequency-domain data. Tc cannot be estimated from "
                "a master curve — enter it directly."
            )
        return tts_frequency_to_temperature_hybrid(
            freq_sweep_data, omega_ref, TC, C1, C2, Ea)
    if shift_model == 'WLF':
        missing = [name for name, val in
                   (('Tg', Tg), ('C1', C1), ('C2', C2)) if val is None]
        if missing:
            raise ValueError(
                f"WLF needs {', '.join(missing)} to build the temperature view "
                "for frequency-domain data. Tg cannot be estimated from a "
                "master curve — enter it directly."
            )
        return tts_frequency_to_temperature(freq_sweep_data, omega_ref, Tg, C1, C2)
    assert False, (
        f"Unreachable shift_model {shift_model!r}: update_line_chart's intent "
        "gate admits only a requested transform here."
    )
