"""
Time-temperature superposition applied to a data frame: collapsing a
temperature sweep onto a frequency master curve, and scattering a master curve
back across a temperature axis.

`booij_thoone` or an uploaded shift-factor file supplies a_T(T); this module
decides which rows survive it, how an uploaded shift table is interpolated
and, for the reverse direction, which is visualization only, how the table is
inverted.
"""

import numpy as np
import pandas as pd
from scipy.interpolate import interp1d

from .booij_thoone import booij_thoone_log10_shift, booij_thoone_window


# Reference frequency for the frequency-domain visualization's temperature
# view; arbitrary but stable so the temperature axis stays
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
                                    Tg=None, shiftData=None):
    """
    Convert temperature-sweep viscoelastic data to frequency-sweep data via TTS.

    Computes a shift factor a_T per row and returns a new DataFrame at the
    reference temperature with shifted frequencies (Frequency * a_T). Rows are
    sorted by Temperature ascending before the shift is applied.

    The reference temperature is Tg for 'BT'; for 'manual' it is the
    table's own and is not recorded (Temperature is None).

    Parameters:
        temp_sweep_data (pd.DataFrame): Input data with columns
            ['Temperature', "E'", "E''"], optionally including 'Frequency'
            for the per-row measurement frequency. If 'Frequency' is absent,
            a frequency of 1.0 is assigned (a fixed-frequency DMA temperature
            sweep); like every frequency here it is taken as rad/s.
        shift_model (str): 'BT' derives a_T from the sweep's own moduli
            (booij_thoone_log10_shift, referred to Tg) on the rows
            booij_thoone_window keeps and needs one measurement frequency;
            'manual' requires shiftData and uses it directly.
        Tg (float): The reference temperature for 'BT'.
        shiftData: Optional precomputed shift factors. When falsy (None,
            empty, etc.), shift factors come from shift_model. When truthy, must be convertible to a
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
        fresh 0..N-1 index. Input temp_sweep_data is not mutated. Rows
        without a finite, positive a_T are dropped, so the result may be
        shorter than the input; 'BT' also drops the rows outside
        booij_thoone_window, and a shift table with temperatures the rows
        more than SHIFT_TABLE_EDGE_TOLERANCE past its range.

    Raises:
        ValueError: If shift_model is 'manual' without shiftData, if a
            shift table has fewer than two usable temperatures or shares no
            temperature range with the sweep, or if no row has a finite,
            positive a_T.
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
            # range are dropped.
            log_a_T, in_range = shift_table_shift(shiftData, T)
            if not np.any(in_range):
                raise ValueError(
                    "The temperature sweep and the shift-factor file share "
                    f"no temperature range: the sweep spans {T.min():g} to "
                    f"{T.max():g} °C. Upload a shift-factor file that covers "
                    "the sweep's temperatures."
                )
            df, T = df.iloc[in_range], T[in_range]
            with np.errstate(over='ignore'):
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
            "Upload a shift-factor file."
        )
    else:
        assert False, (
            f"Unknown shift_model: {shift_model!r}; expected 'BT' or "
            "'manual'. The route must restrict shift_model to this set."
        )

    T_ref = Tg if shift_model == 'BT' else None  # None for a table

    with np.errstate(invalid='ignore'):
        keep = np.isfinite(a_T) & (a_T > 0)
    if not np.any(keep):
        if shift_model == 'BT' and not shiftData:
            raise ValueError(
                "No data rows have a usable Booij–Thoone shift factor.")
        raise ValueError(
            "No data rows have a usable shift factor (a finite, positive "
            "a_T)."
        )
    if not np.all(keep):
        df = df.iloc[keep]
        a_T = a_T[keep]

    source_omega = df['Frequency'].to_numpy() if 'Frequency' in df.columns else 1.0
    out = df.assign(Frequency=source_omega * a_T, Temperature=T_ref)
    canonical = ['Frequency', 'Temperature', "E'", "E''"]
    extras = [c for c in df.columns if c not in canonical]
    return out[canonical + extras].sort_values('Frequency').reset_index(drop=True)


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
            tts_frequency_to_temperature_V2 reports any of these as a
            ValueError.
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
                                    Tg=None, shiftData=None,
                                    omega_ref: float = VIS_REF_FREQUENCY) -> pd.DataFrame:
    """
    Convert a frequency master curve to a temperature sweep via inverse TTS.

    Mirror image of tts_temperature_to_frequency_V2, used to build the
    temperature-axis visualization for a frequency-domain upload. The only
    source of the view is a shift-factor table (shiftData), inverted by
    _freq_to_temp_via_shift_table; anything else raises, as the route's
    normal 400-with-message, rather than drawing a view from values the user
    never chose.

    Parameters:
        freq_sweep_data (pd.DataFrame): Master curve with columns
            ['Frequency', "E'", "E''"].
        shift_model (str): 'manual' or 'BT'. Without shiftData, 'manual'
            raises (no file) and 'BT' raises BT_FREQUENCY_DOMAIN_MESSAGE.
        Tg (float): Accepted for symmetry with the forward V2; not used.
        shiftData: Optional shift-factor table {'Temperature': ..., 'a_T': ...};
            when present it is inverted whatever shift_model is.
        omega_ref (float): Reference (physical) frequency; a_T == 1 there.

    Returns:
        pd.DataFrame: Temperature-sweep data at omega_ref with columns
        ['Frequency', 'Temperature', "E'", "E''"], sorted by Temperature.
        Master-curve points beyond a shift table's a_T range are left out.

    Raises:
        ValueError: If the shift table cannot be inverted, or shift_model is
            'manual' or 'BT' without a table.
        AssertionError: For any other shift_model without a table.
    """
    if shiftData:
        try:
            return _freq_to_temp_via_shift_table(freq_sweep_data, shiftData, omega_ref)
        except (ValueError, KeyError, AssertionError) as exc:
            raise ValueError(
                "The uploaded shift-factor table could not be inverted to build "
                f"the temperature view ({exc}). Clean or replace the "
                "shift-factor file."
            ) from exc
    if shift_model == 'manual':
        # Mirrors the forward transform's contract (which also raises here).
        raise ValueError(
            "Manual shift model selected but no shift-factor file was provided. "
            "Upload a shift-factor file."
        )
    if shift_model == 'BT':
        raise ValueError(BT_FREQUENCY_DOMAIN_MESSAGE)
    assert False, (
        f"Unknown shift_model {shift_model!r}; expected 'BT' or 'manual'. "
        "The route must restrict shift_model to this set."
    )
