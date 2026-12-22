"""
The TTS frequency/temperature conversions and the shift factors they apply:
Booij–Thoone from the sweep's own moduli, or a shift-factor table, in the
`tts_*` DataFrame transforms.

Pure functions — no Flask app; only the 'BT' and bundled shift-table cases
read bundled files from disk. Run while iterating on shift
math or the TTS collapse/scatter logic.

    python -m unittest tests.trive.test_shift_factors
"""
import unittest
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import sys
from unittest import mock
import numpy as np
import pandas as pd

# Append the directory above 'tests' to sys.path to find the 'app' module
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from app.trive.tts import (
    tts_temperature_to_frequency_V2,
    tts_frequency_to_temperature_V2,
)
from app.trive.calibration import estimate_tg
from app.config import Config
from app.utils.util import upload_init

from ._paths import DYNAMFIT_DIR
from ._peakless_sweep import PEAKLESS_SLOPE, peakless_sweep


class TestTtsTemperatureToFrequencyV2(unittest.TestCase):
    T_REF = 25.0
    C1 = 17.44
    C2 = 51.6
    EA = 50.0
    R = 8.31446261815324  # J/(mol K)
    MASTER_FREQ = 2.5

    @classmethod
    def _a_T(cls, T):
        # The fixture's shift: Arrhenius (EA kJ/mol) at or below T_REF,
        # log10 a_T = -C1 (T - T_REF) / (C2 + T - T_REF) above it.
        T = np.asarray(T, dtype=float)
        dT = T - cls.T_REF
        arrhenius = np.exp(cls.EA * 1000.0 / cls.R * (
            1.0 / (T + 273.15) - 1.0 / (cls.T_REF + 273.15)))
        return np.where(dT <= 0.0, arrhenius,
                        10.0 ** (-cls.C1 * dT / (cls.C2 + dT)))

    def _input_df(self, T_values):
        # Build a temperature sweep that _table(T_values) collapses to
        # MASTER_FREQ: per-row Frequency = MASTER_FREQ / a_T(T).
        T = np.array(T_values, dtype=float)
        n = len(T)
        return pd.DataFrame({
            'Temperature': T,
            'Frequency': self.MASTER_FREQ / self._a_T(T),
            "E'": np.full(n, 100.0),
            "E''": np.full(n, 10.0),
        })

    def _table(self, T_values):
        # A shift-factor table at the given temperatures.
        T = np.array(T_values, dtype=float)
        return {'Temperature': T, 'a_T': self._a_T(T)}

    def _manual(self, T_values):
        df = self._input_df(T_values)
        return df, tts_temperature_to_frequency_V2(
            df, 'manual', shiftData=self._table(T_values))

    def test_output_columns(self):
        _, result = self._manual([25.0, 30.0, 35.0])
        self.assertListEqual(list(result.columns), ['Frequency', 'Temperature', "E'", "E''"])

    def test_output_length(self):
        df, result = self._manual([25.0, 30.0, 35.0])
        self.assertEqual(len(result), len(df))

    def test_table_round_trip(self):
        # The table holds the a_T the sweep was built with, so every row
        # collapses to MASTER_FREQ.
        _, result = self._manual([20.0, 25.0, 30.0, 35.0])
        np.testing.assert_allclose(result['Frequency'].values, self.MASTER_FREQ)

    def test_table_a_T_multiplies_each_rows_frequency(self):
        # When shiftData is provided, it multiplies Frequency directly. With a
        # Temperature column the factors are interpolated onto the data
        # temperatures — an identity here since the grids coincide.
        df = self._input_df([25.0, 30.0, 35.0])
        shiftData = {'Temperature': [25.0, 30.0, 35.0], 'a_T': [0.5, 1.5, 2.0]}
        result = tts_temperature_to_frequency_V2(
            df, 'manual', shiftData=shiftData,
        )
        expected = df['Frequency'].values * np.array([0.5, 1.5, 2.0])
        np.testing.assert_allclose(
            np.sort(result['Frequency'].values), np.sort(expected),
        )

    def test_E_columns_preserved(self):
        _, result = self._manual([25.0, 30.0, 35.0])
        # E' and E'' are constant 100/10 throughout the fixture; they should
        # pass through unchanged regardless of row order.
        np.testing.assert_array_equal(result["E'"].values, np.full(3, 100.0))
        np.testing.assert_array_equal(result["E''"].values, np.full(3, 10.0))

    def test_does_not_mutate_input(self):
        """The caller's sweep and shift table are unchanged by a transform
        that sorts the rows, shifts them and drops the one at 50 C."""
        df = self._input_df([35.0, 50.0, 20.0, 30.0])
        table = self._table([20.0, 30.0, 35.0])
        df_before = df.copy()
        table_before = {name: v.copy() for name, v in table.items()}
        result = tts_temperature_to_frequency_V2(df, 'manual',
                                                 shiftData=table)
        self.assertEqual(len(result), 3)
        pd.testing.assert_frame_equal(df, df_before)
        for name, values in table_before.items():
            np.testing.assert_array_equal(table[name], values)

    def test_rejects_unknown_shift_model(self):
        # Unknown shift_model is a server-bug class: the route's allow-list
        # must match this function's, so reaching here with 'bogus' is a
        # contract violation rather than user error.
        df = self._input_df([25.0, 30.0, 35.0])
        with self.assertRaises(AssertionError):
            tts_temperature_to_frequency_V2(df, 'bogus', Tg=self.T_REF)

    def test_wlf_is_an_unknown_shift_model(self):
        """'WLF' is not a shift model here: like any unknown model it is an
        AssertionError (the route refuses it first)."""
        df = self._input_df([25.0, 30.0, 35.0])
        with self.assertRaises(AssertionError):
            tts_temperature_to_frequency_V2(df, 'WLF', Tg=self.T_REF)

    def test_shiftData_interpolates_mismatched_row_count(self):
        # Shift file (5 rows) and data file (3 rows) need not match: a_T is
        # interpolated in log10 space onto the data temperatures.
        df = self._input_df([25.0, 30.0, 35.0])
        shiftData = {
            'Temperature': [20.0, 25.0, 30.0, 35.0, 40.0],
            'a_T': [10.0, 1.0, 0.1, 0.01, 0.001],  # log-linear: -0.2 decades/°C
        }
        result = tts_temperature_to_frequency_V2(df, 'manual', shiftData=shiftData)
        self.assertEqual(len(result), 3)  # one row per data temperature
        # log10(a_T) is linear in T, so interpolation at 25/30/35 → 1.0/0.1/0.01.
        expected = df['Frequency'].values * np.array([1.0, 0.1, 0.01])
        np.testing.assert_allclose(
            np.sort(result['Frequency'].values), np.sort(expected), rtol=1e-6,
        )

    def test_manual_without_shiftData_raises_value_error(self):
        # User picks 'manual' in the UI but forgets to upload the shift file.
        df = self._input_df([25.0, 30.0, 35.0])
        with self.assertRaisesRegex(ValueError, 'shift-factor file'):
            tts_temperature_to_frequency_V2(df, 'manual', Tg=self.T_REF)

    def test_manual_without_shiftData_suggests_only_a_file(self):
        """The 'manual'-without-a-file error offers a shift-factor file and
        no shift model."""
        df = self._input_df([25.0, 30.0, 35.0])
        with self.assertRaises(ValueError) as ctx:
            tts_temperature_to_frequency_V2(df, 'manual')
        message = str(ctx.exception)
        self.assertIn('shift-factor file', message)
        self.assertNotIn('WLF', message)
        self.assertNotIn('hybrid', message)

    def test_no_usable_shift_factor_error_names_no_model(self):
        """When no row has a finite, positive a_T the ValueError says no row
        has a usable shift factor, and names no model, pole or shift
        window."""
        df = self._input_df([25.0, 30.0, 35.0])
        with self.assertRaises(ValueError) as ctx:
            tts_temperature_to_frequency_V2(
                df, 'manual', shiftData={'a_T': [0.0, -1.0, np.nan]})
        message = str(ctx.exception)
        self.assertIn('usable shift factor', message)
        self.assertIn('a_T', message)
        for word in ('WLF', 'hybrid', 'C2', 'singularity',
                     'shift-factor window'):
            with self.subTest(word=word):
                self.assertNotIn(word, message)

    def test_output_has_reset_index(self):
        _, result = self._manual([25.0, 30.0, 35.0])
        self.assertListEqual(list(result.index), list(range(len(result))))

    def test_missing_frequency_column_assumes_one_hz(self):
        # Pure temperature sweep input (no Frequency col) → shifted Frequency == a_T.
        T = np.array([20.0, 25.0, 30.0])
        df = pd.DataFrame({
            'Temperature': T,
            "E'": np.full(len(T), 100.0),
            "E''": np.full(len(T), 10.0),
        })
        result = tts_temperature_to_frequency_V2(
            df, 'manual', shiftData=self._table(T))
        np.testing.assert_allclose(
            np.sort(result['Frequency'].values), np.sort(self._a_T(T)),
        )


def _bt_moduli(log10_modulus, tan_delta):
    """E' and E'' for the given log10|E*| and tan delta."""
    delta = np.arctan(tan_delta)
    modulus = 10.0 ** np.asarray(log10_modulus, dtype=float)
    return modulus * np.cos(delta), modulus * np.sin(delta)


def _bt_bundled_df(name):
    """A bundled temperature sweep as a V2 frame with a 'row' column that
    numbers the rows in ascending temperature, plus its tan delta peak."""
    with mock.patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
        upload = upload_init(name, 'temperature')
    T = upload['Temperature']
    df = pd.DataFrame({
        'Temperature': T,
        "E'": upload['E Storage'],
        "E''": upload['E Loss'],
        'row': np.arange(len(T)),
    })
    return df, estimate_tg(T, upload['E Storage'], upload['E Loss'])[0]


def _bt_peaked_df(tan_delta=None):
    """A sweep from 0 to 100 C, by default with one tan delta peak at 50 C,
    and |E*| falling 0.05 decades per C; no Frequency column."""
    T = np.arange(0.0, 101.0, 2.0)
    if tan_delta is None:
        tan_delta = 0.2 + 0.5 * np.exp(-((T - 50.0) / 12.0) ** 2)
    E_stor, E_loss = _bt_moduli(9.0 - 0.05 * T, tan_delta)
    return pd.DataFrame({
        'Temperature': T, "E'": E_stor, "E''": E_loss,
        'row': np.arange(len(T)),
    })


class TestTtsTemperatureToFrequencyV2BT(unittest.TestCase):
    """The 'BT' (Booij-Thoone) shift model: a_T from the sweep's own moduli,
    referred to Tg."""

    DGEBA = 'dgeba-ipda-wide-bar-1Hz_temp.tsv'
    PMMA = 'PMMA-R09-1Hz_temp-sweep-clean.csv'

    def _log10_by_row(self, result):
        # log10 of the shifted frequency, indexed by the source row number.
        return pd.Series(np.log10(result['Frequency'].to_numpy()),
                         index=result['row'].to_numpy())

    def test_bt_shifts_a_bundled_sweep_to_its_tan_delta_peak(self):
        """DGEBA-IPDA referred to its tan delta peak keeps rows 0-90, each at
        Frequency = a_T, in the usual columns, sorted, freshly indexed."""
        df, Tg = _bt_bundled_df(self.DGEBA)
        result = tts_temperature_to_frequency_V2(df, 'BT', Tg=Tg)
        self.assertListEqual(
            list(result.columns),
            ['Frequency', 'Temperature', "E'", "E''", 'row'],
        )
        self.assertListEqual(sorted(result['row']), list(range(91)))
        self.assertListEqual(list(result.index), list(range(91)))
        self.assertTrue(np.all(np.diff(result['Frequency'].to_numpy()) >= 0))
        np.testing.assert_array_equal(result['Temperature'].to_numpy(),
                                      np.full(91, Tg))
        source = df.set_index('row')
        np.testing.assert_array_equal(
            result["E'"].to_numpy(),
            source.loc[result['row'], "E'"].to_numpy())
        np.testing.assert_array_equal(
            result["E''"].to_numpy(),
            source.loc[result['row'], "E''"].to_numpy())
        log10_a_T = self._log10_by_row(result)
        for row, expected in ((0, 14.202621), (47, 3.533851),
                              (90, -4.731013)):
            with self.subTest(row=row):
                self.assertAlmostEqual(log10_a_T[row], expected, delta=1e-6)

    def test_bt_keeps_shifts_beyond_fifteen_decades(self):
        """PMMA referred to its hottest temperature keeps all 75 rows, the
        coldest shifted more than 15 decades."""
        df, _ = _bt_bundled_df(self.PMMA)
        Tg = float(df['Temperature'].max())
        result = tts_temperature_to_frequency_V2(df, 'BT', Tg=Tg)
        self.assertEqual(len(result), 75)
        log10_a_T = self._log10_by_row(result)
        # The table's values at the tan delta peak, less row 74's.
        self.assertAlmostEqual(log10_a_T[0], 12.423392 + 4.061774, delta=2e-6)
        self.assertAlmostEqual(log10_a_T[37], 2.889641 + 4.061774, delta=2e-6)
        self.assertAlmostEqual(log10_a_T[74], 0.0, delta=1e-12)

    def test_bt_drops_a_cold_end_without_loss_and_keeps_rows_whole(self):
        """Rows 0-9 (0-18 C), whose tan delta is under the floor, are
        dropped; rows 10-50 keep their own moduli, hottest row at the lowest
        frequency and the row at Tg unshifted."""
        T = np.arange(0.0, 101.0, 2.0)
        df = _bt_peaked_df(tan_delta=np.where(
            T < 20.0, 0.002, 0.2 + 0.5 * np.exp(-((T - 50.0) / 12.0) ** 2)))
        result = tts_temperature_to_frequency_V2(df, 'BT', Tg=40.0)
        self.assertListEqual(list(result['row']), list(range(50, 9, -1)))
        for column in ("E'", "E''"):
            with self.subTest(column=column):
                np.testing.assert_array_equal(
                    result[column].to_numpy(),
                    df[column].to_numpy()[50:9:-1])
        self.assertAlmostEqual(self._log10_by_row(result)[20], 0.0,
                               delta=1e-12)

    def test_bt_scales_a_constant_measurement_frequency(self):
        """A Frequency column constant to round-off is the source omega:
        output Frequency is that omega times the a_T a frame without one
        gets."""
        df = _bt_peaked_df()
        omega = 2.0 * np.pi
        jitter = 1.0 + 1e-9 * (-1.0) ** np.arange(len(df))
        with_freq = df.assign(Frequency=omega * jitter)
        bare = tts_temperature_to_frequency_V2(df, 'BT', Tg=40.0)
        result = tts_temperature_to_frequency_V2(with_freq, 'BT', Tg=40.0)
        self.assertEqual(len(result), len(bare))
        scaled = result.set_index('row')['Frequency']
        unit = bare.set_index('row')['Frequency']
        np.testing.assert_allclose(scaled.loc[unit.index].to_numpy(),
                                   omega * unit.to_numpy(), rtol=1e-6)

    def test_bt_rejects_a_varying_measurement_frequency(self):
        """A Frequency column whose values differ by 2% between rows is a
        ValueError saying it varies: BT needs one measurement frequency."""
        df = _bt_peaked_df()
        df['Frequency'] = np.where(np.arange(len(df)) % 2, 1.02, 1.0)
        with self.assertRaisesRegex(ValueError, 'Frequency column varies'):
            tts_temperature_to_frequency_V2(df, 'BT', Tg=40.0)

    def test_bt_needs_a_reference_temperature(self):
        """'BT' without Tg is a ValueError that names Tg."""
        with self.assertRaisesRegex(ValueError, 'Tg'):
            tts_temperature_to_frequency_V2(_bt_peaked_df(), 'BT')

    def test_bt_refuses_a_reference_where_the_loss_is_too_low(self):
        """A Tg where tan delta is under the floor is a ValueError about the
        low loss."""
        df, _ = _bt_bundled_df(self.DGEBA)
        Tg = float(df['Temperature'].iloc[91])
        with self.assertRaises(ValueError) as ctx:
            tts_temperature_to_frequency_V2(df, 'BT', Tg=Tg)
        message = str(ctx.exception)
        self.assertIn('loss', message.lower())

    def test_bt_rejects_a_reference_outside_the_sweep(self):
        """A Tg beyond the sweep's temperatures is a ValueError."""
        for Tg in (-10.0, 110.0):
            with self.subTest(Tg=Tg):
                with self.assertRaises(ValueError):
                    tts_temperature_to_frequency_V2(_bt_peaked_df(), 'BT',
                                                    Tg=Tg)

    def test_bt_shifts_a_sweep_without_a_tan_delta_peak(self):
        """The rubber correction applies to every row and needs no tan delta
        peak: a sweep without one is shifted by its exact a_T."""
        T = np.arange(0.0, 101.0, 2.0)
        E_stor, E_loss = _bt_moduli(*peakless_sweep(T))
        df = pd.DataFrame({'Temperature': T, "E'": E_stor, "E''": E_loss,
                           'row': np.arange(len(T))})
        result = tts_temperature_to_frequency_V2(df, 'BT', Tg=50.0)
        self.assertEqual(len(result), len(T))
        np.testing.assert_allclose(
            self._log10_by_row(result).loc[df['row']],
            PEAKLESS_SLOPE * (T - 50.0), rtol=0, atol=1e-10)

    def test_bt_does_not_mutate_input(self):
        """The input frame is unchanged by a 'BT' transform that drops
        rows."""
        df, Tg = _bt_bundled_df(self.DGEBA)
        df = df.sample(frac=1.0, random_state=5)
        before = df.copy()
        result = tts_temperature_to_frequency_V2(df, 'BT', Tg=Tg)
        self.assertEqual(len(result), 91)
        pd.testing.assert_frame_equal(df, before)

    def test_shift_table_wins_over_bt(self):
        """With a shift table, 'BT' uses the table: no Tg and no
        constant Frequency are needed."""
        T = np.array([25.0, 30.0, 35.0])
        df = pd.DataFrame({
            'Temperature': T,
            'Frequency': np.array([1.0, 2.0, 4.0]),
            "E'": np.full(3, 100.0),
            "E''": np.full(3, 10.0),
        })
        shiftData = {'Temperature': [25.0, 30.0, 35.0],
                     'a_T': [0.5, 1.5, 2.0]}
        result = tts_temperature_to_frequency_V2(df, 'BT', shiftData=shiftData)
        np.testing.assert_allclose(
            np.sort(result['Frequency'].to_numpy()),
            np.sort(np.array([1.0, 2.0, 4.0]) * np.array([0.5, 1.5, 2.0])),
        )

    def test_unknown_model_message_lists_bt(self):
        """The unknown-model error lists 'BT' among the valid models."""
        with self.assertRaisesRegex(AssertionError, r'\bBT\b'):
            tts_temperature_to_frequency_V2(_bt_peaked_df(), 'bogus', Tg=40.0)


def _table_sweep(T_values):
    """A sweep at the given temperatures with no Frequency column, so a
    row's shifted Frequency is its a_T; 'row' numbers the rows."""
    T = np.asarray(T_values, dtype=float)
    n = len(T)
    return pd.DataFrame({
        'Temperature': T, "E'": np.full(n, 100.0), "E''": np.full(n, 10.0),
        'row': np.arange(n),
    })


def _bundled(name, domain):
    with mock.patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
        return upload_init(name, domain)


class TestTtsTemperatureToFrequencyV2ShiftTable(unittest.TestCase):
    """
    A shift-factor table applied to a temperature sweep: log10 a_T is
    averaged over a table's equal temperatures, rows up to 1 C past the
    table's temperature range follow its end segment, and rows further
    out are dropped.
    """

    # (sweep, table, rows kept, coldest and hottest kept temperature)
    BUNDLED = (
        ('VeroCyan-1Hz_temp.tsv', 'VeroCyan-80C_shiftfactors.tsv',
         122, None),
        ('PETMP-TATATO-OLD-wide-bar-1Hz_temp.tsv',
         'PETMP-TATATO-OLD-wide-bar-55C_shiftfactors.tsv', 75, None),
        ('PMMA-R09-1Hz_temp-sweep-clean.csv',
         'PMMA-R09-shift-factors-148C.csv', 59, (97.19, 170.15)),
        ('agilus30-1Hz_temp.tsv', 'agilus30-20C_shiftfactors.tsv',
         85, (-30.03, None)),
        ('dgeba-ipda-wide-bar-1Hz_temp.tsv',
         'dgeba-ipda-wide-bar-170C_shiftfactors.tsv', 91, (99.97, 195.98)),
    )

    @staticmethod
    def _log10_a_T(df, table):
        """{temperature: log10 a_T} for the rows the transform keeps."""
        result = tts_temperature_to_frequency_V2(df, 'manual',
                                                 shiftData=table)
        T = df.set_index('row')['Temperature']
        return dict(zip(T.loc[result['row']].to_numpy(),
                        np.log10(result['Frequency'].to_numpy())))

    def _assert_log10_a_T(self, got, expected):
        self.assertEqual(sorted(got), sorted(expected), got)
        np.testing.assert_allclose([got[T] for T in sorted(expected)],
                                   [expected[T] for T in sorted(expected)],
                                   rtol=0, atol=1e-9)

    def test_repeated_end_temperature_is_averaged_and_nothing_drops(self):
        """Two table rows at 10 C count as one at their mean log10 a_T, 4;
        rows at and just past that end keep finite shifts along the
        averaged end segment."""
        table = {'Temperature': [10.0, 10.0, 20.0, 30.0, 40.0],
                 'a_T': [1e3, 1e5, 1e2, 1e1, 1.0]}
        df = _table_sweep([9.5, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0,
                           40.0, 40.5])
        self._assert_log10_a_T(self._log10_a_T(df, table), {
            9.5: 4.1, 10.0: 4.0, 15.0: 3.0, 20.0: 2.0, 25.0: 1.5,
            30.0: 1.0, 35.0: 0.5, 40.0: 0.0, 40.5: -0.05})

    def test_repeated_interior_temperature_is_averaged_over_every_row(self):
        """Three table rows at 20 C (log10 a_T 0, 0.5 and 2.5) count as
        one at 1.0, at that temperature and on both sides of it."""
        table = {'Temperature': [10.0, 20.0, 20.0, 20.0, 30.0],
                 'a_T': 10.0 ** np.array([2.0, 0.0, 0.5, 2.5, -1.0])}
        df = _table_sweep([10.0, 15.0, 20.0, 25.0, 30.0])
        self._assert_log10_a_T(self._log10_a_T(df, table), {
            10.0: 2.0, 15.0: 1.5, 20.0: 1.0, 25.0: 0.0, 30.0: -1.0})

    def test_rows_within_a_degree_past_the_table_follow_its_end_segment(
            self):
        """Rows 0.9 C past either end are kept and extrapolated in log10
        a_T; rows 1.1 C past are dropped."""
        table = {'Temperature': [20.0, 30.0, 40.0], 'a_T': [10.0, 1.0, 0.1]}
        df = _table_sweep([18.9, 19.1, 20.0, 30.0, 40.0, 40.9, 41.1])
        self._assert_log10_a_T(self._log10_a_T(df, table), {
            19.1: 1.09, 20.0: 1.0, 30.0: 0.0, 40.0: -1.0, 40.9: -1.09})

    def test_unusable_table_rows_are_ignored_and_do_not_widen_the_range(
            self):
        """Rows with a NaN temperature or a NaN or non-positive a_T take
        no part: the range is 20 to 40 C, so rows at 5 and 55 drop."""
        table = {'Temperature': [np.nan, 0.0, 20.0, 30.0, 40.0, 60.0],
                 'a_T': [1e3, np.nan, 10.0, 1.0, 0.1, -5.0]}
        df = _table_sweep([5.0, 19.5, 30.0, 40.5, 55.0])
        self._assert_log10_a_T(self._log10_a_T(df, table), {
            19.5: 1.05, 30.0: 0.0, 40.5: -1.05})

    def test_table_without_temperatures_applies_from_the_coldest_row_up(
            self):
        """a_T without a Temperature column goes row by row to the sweep in
        ascending temperature, whatever the sweep's own row order."""
        df = _table_sweep([30.0, 10.0, 40.0, 20.0]).assign(
            Frequency=[1.0, 3.0, 5.0, 7.0])
        result = tts_temperature_to_frequency_V2(
            df, 'manual', shiftData={'a_T': [8.0, 4.0, 2.0, 1.0]})
        # 30 C: 1 * 2; 40 C: 5 * 1; 10 C: 3 * 8; 20 C: 7 * 4.
        self.assertListEqual(list(result['row']), [0, 2, 1, 3])
        np.testing.assert_allclose(result['Frequency'].to_numpy(),
                                   [2.0, 5.0, 24.0, 28.0])

    def test_table_with_fewer_than_two_usable_temperatures_raises(self):
        """One row, one temperature twice, or one usable row: a ValueError
        about the shift-factor file."""
        df = _table_sweep([29.5, 30.0, 30.5])
        for case, table in (
                ('one row', {'Temperature': [30.0], 'a_T': [1.0]}),
                ('one temperature', {'Temperature': [30.0, 30.0],
                                     'a_T': [1.0, 10.0]}),
                ('one usable row', {'Temperature': [10.0, 20.0, 30.0],
                                    'a_T': [1.0, -1.0, np.nan]})):
            with self.subTest(case=case):
                with self.assertRaises(ValueError) as ctx:
                    tts_temperature_to_frequency_V2(df, 'manual',
                                                    shiftData=table)
                self.assertIn('file', str(ctx.exception).lower())

    def test_sweep_sharing_no_temperature_range_with_the_table_raises(self):
        """A 0-80 C sweep against a 200-300 C table is a ValueError saying
        the two share no temperature range, whether the extrapolation is
        shallow or steep."""
        df = _table_sweep(np.arange(0.0, 81.0, 10.0))
        for case, table in (
                ('shallow', {'Temperature': [200.0, 300.0],
                             'a_T': [10.0, 0.1]}),
                ('steep', {'Temperature': [200.0, 201.0],
                           'a_T': [1.0, 0.1]})):
            with self.subTest(case=case):
                with self.assertRaises(ValueError) as ctx:
                    tts_temperature_to_frequency_V2(df, 'manual',
                                                    shiftData=table)
                message = str(ctx.exception)
                self.assertIn('shift-factor file', message)
                self.assertIn('temperature range', message)

    def test_rows_inside_the_range_are_kept_however_large_their_a_T(self):
        """Rows the table reaches are kept even at about 1e19: a table needs
        only finite, positive a_T, interpolated in log10."""
        table = {'Temperature': [0.0, 80.0], 'a_T': [1e20, 1e18]}
        df = _table_sweep([10.0, 20.0, 30.0])
        self._assert_log10_a_T(self._log10_a_T(df, table), {
            10.0: 19.75, 20.0: 19.5, 30.0: 19.25})

    def test_bundled_sweeps_keep_the_rows_their_tables_reach(self):
        """Each bundled sweep against its own table: PMMA keeps 59 of 75
        rows, 97.19 to 170.15 C; DGEBA-IPDA 91 of 95, 99.97 to 195.98 C;
        Agilus30's -30.03 C row is kept; VeroCyan and PETMP keep all."""
        for sweep, table_name, n_kept, edges in self.BUNDLED:
            with self.subTest(sweep=sweep):
                upload = _bundled(sweep, 'temperature')
                table = _bundled(table_name, 'shift')
                df = _table_sweep(upload['Temperature']).assign(**{
                    "E'": upload['E Storage'], "E''": upload['E Loss']})
                result = tts_temperature_to_frequency_V2(
                    df, 'manual', shiftData=table)
                self.assertEqual(len(result), n_kept)
                kept = np.sort(df.set_index('row')['Temperature']
                               .loc[result['row']].to_numpy())
                if edges is None:
                    continue
                for got, want in zip((kept[0], kept[-1]), edges):
                    if want is not None:
                        self.assertAlmostEqual(got, want, delta=0.01)


class TestTtsFrequencyToTemperatureV2(unittest.TestCase):
    """
    The frequency→temperature visualization inverse through a shift-factor
    table. Anything else — no table, 'BT', an uninvertible table — RAISES so
    the route's 400 snackbar tells the user their inputs were unusable.
    """

    OMEGA_REF = 1.0
    # Monotonic shift table: log10(a_T) = [2, 1, 0, -1, -2]; a_T == 1 at T = 30.
    SHIFT_T = [10.0, 20.0, 30.0, 40.0, 50.0]
    SHIFT_A_T = [1e2, 1e1, 1e0, 1e-1, 1e-2]

    def _shift(self, **over):
        d = {'Temperature': list(self.SHIFT_T), 'a_T': list(self.SHIFT_A_T)}
        d.update(over)
        return d

    def _master_df(self, freqs, ep=100.0, epp=10.0):
        freqs = np.asarray(freqs, dtype=float)
        n = len(freqs)
        return pd.DataFrame(
            {'Frequency': freqs, "E'": np.full(n, ep), "E''": np.full(n, epp)}
        )

    # --- manual path ---
    def test_manual_round_trip_against_temp_V2(self):
        # Scatter a temp sweep to a master curve with the forward V2 manual path,
        # then invert with V2 manual → recover the original temperatures.
        temps = [15.0, 25.0, 35.0]
        temp_df = pd.DataFrame(
            {'Temperature': temps, "E'": [1.0, 2.0, 3.0], "E''": [0.1, 0.2, 0.3]}
        )
        scattered = tts_temperature_to_frequency_V2(
            temp_df, 'manual', shiftData=self._shift(),
        )
        recovered = tts_frequency_to_temperature_V2(
            scattered, 'manual', shiftData=self._shift(),
        )
        np.testing.assert_allclose(
            np.sort(recovered['Temperature'].values), sorted(temps), atol=1e-6,
        )

    def test_manual_a_T_unity_maps_to_reference_T(self):
        # Frequency == omega_ref → a_T == 1 → the table's a_T=1 temperature (30).
        df = self._master_df([self.OMEGA_REF])
        result = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        np.testing.assert_allclose(result['Temperature'].values, [30.0])

    def test_manual_follows_the_table(self):
        # The shift table actually reaches the mapping: moving its
        # temperatures 5 C hotter moves every temperature 5 C hotter.
        df = self._master_df([0.1, 1.0, 10.0])
        manual = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        hotter = self._shift(Temperature=[T + 5.0 for T in self.SHIFT_T])
        moved = tts_frequency_to_temperature_V2(df, 'manual', shiftData=hotter)
        np.testing.assert_allclose(
            np.sort(moved['Temperature'].values),
            np.sort(manual['Temperature'].values) + 5.0,
        )

    def test_mismatched_grid_interpolates(self):
        # 5-row shift table, 3-row master curve → 3 temperatures.
        df = self._master_df([0.1, 1.0, 10.0])
        result = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        self.assertEqual(len(result), 3)

    # --- error paths ---

    def test_manual_without_shiftData_raises(self):
        # Now mirrors tts_temperature_to_frequency_V2's manual contract.
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(df, 'manual', shiftData=None)
        self.assertIn('no shift-factor file', str(ctx.exception))

    def test_manual_without_shiftData_suggests_only_a_file(self):
        """The 'manual'-without-a-file error offers a shift-factor file and
        no shift model."""
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(df, 'manual', shiftData=None)
        message = str(ctx.exception)
        self.assertIn('shift-factor file', message)
        self.assertNotIn('WLF', message)
        self.assertNotIn('hybrid', message)

    def test_wlf_is_an_unknown_shift_model(self):
        """'WLF' is not a shift model here: like any unknown model it is an
        AssertionError (the route refuses it first)."""
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(AssertionError):
            tts_frequency_to_temperature_V2(df, 'WLF')

    def test_bt_without_a_table_raises_value_error(self):
        """'BT' needs a temperature sweep's own moduli, so a master curve
        with no shift table is a ValueError naming Booij-Thoone."""
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(df, 'BT')
        message = str(ctx.exception)
        self.assertIn('Thoone', message)
        self.assertIn('temperature', message.lower())
        self.assertIn('file', message.lower())

    def test_shift_table_without_Temperature_raises(self):
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(
                df, 'manual', shiftData={'a_T': [0.5, 1.0, 2.0]},
            )
        message = str(ctx.exception)
        self.assertIn('could not be inverted', message)

    def test_uninvertible_table_suggests_only_a_file(self):
        """An uninvertible table's error asks for a cleaner shift-factor
        file and offers no shift model."""
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(
                df, 'manual', shiftData={'a_T': [0.5, 1.0, 2.0]},
            )
        message = str(ctx.exception)
        self.assertIn('file', message)
        self.assertNotIn('WLF', message)
        self.assertNotIn('hybrid', message)

    def test_unusable_table_raises(self):
        df = self._master_df([0.1, 1.0, 10.0])
        # single row, and all-nonpositive a_T: both leave < 2 usable points.
        for bad in ({'Temperature': [30.0], 'a_T': [1.0]},
                    {'Temperature': [10.0, 20.0], 'a_T': [-1.0, -2.0]}):
            with self.assertRaises(ValueError):
                tts_frequency_to_temperature_V2(df, 'manual', shiftData=bad)

    # --- noisy / non-monotonic shift tables ---
    def test_manual_noisy_nonmonotonic_table(self):
        # a_T noise flips the local ordering at one row; ordering the pairs by
        # log10(a_T) keeps np.interp valid, does NOT raise, and stays close to
        # the clean-table result.
        clean = self._shift()
        noisy = self._shift()
        a = np.array(noisy['a_T'], dtype=float)
        a[2] = 10 ** 1.1  # was 10**0, now exceeds its neighbour at T=20 (10**1)
        noisy['a_T'] = a.tolist()
        df = self._master_df([0.05, 0.5, 5.0, 50.0])
        r_clean = tts_frequency_to_temperature_V2(df, 'manual', shiftData=clean)
        r_noisy = tts_frequency_to_temperature_V2(df, 'manual', shiftData=noisy)
        np.testing.assert_allclose(
            np.sort(r_noisy['Temperature'].values),
            np.sort(r_clean['Temperature'].values), atol=5.0,
        )

    def test_manual_flat_table_raises(self):
        # A shift table with no a_T trend (equal ends) is not invertible,
        # and the error says that rather than blaming the master curve.
        df = self._master_df([0.1, 1.0, 10.0])
        flat = {'Temperature': [10.0, 20.0, 30.0], 'a_T': [5.0, 5.0, 5.0]}
        with self.assertRaisesRegex(ValueError, 'a_T does not vary'):
            tts_frequency_to_temperature_V2(df, 'manual', shiftData=flat)

    # --- output contract ---
    def test_output_columns(self):
        df = self._master_df([0.1, 1.0, 10.0])
        result = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        self.assertListEqual(list(result.columns), ['Frequency', 'Temperature', "E'", "E''"])

    def test_frequency_column_is_omega_ref(self):
        df = self._master_df([0.1, 1.0, 10.0])
        result = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        np.testing.assert_array_equal(
            result['Frequency'].values, np.full(len(df), self.OMEGA_REF),
        )

    def test_output_sorted_by_temperature(self):
        df = self._master_df([10.0, 0.1, 1.0])  # unsorted frequencies
        result = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        self.assertTrue(np.all(np.diff(result['Temperature'].values) >= 0))

    def test_output_has_reset_index(self):
        df = self._master_df([0.1, 1.0, 10.0])
        result = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        self.assertListEqual(list(result.index), list(range(len(result))))

    def test_does_not_mutate_input(self):
        df = self._master_df([10.0, 0.1, 1.0])
        before = df.copy()
        tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        pd.testing.assert_frame_equal(df, before)


class TestTtsFrequencyToTemperatureV2ShiftTableRange(unittest.TestCase):
    """
    A master curve read through a shift-factor table at omega_ref = 1:
    points beyond the table's a_T range leave the temperature view rather
    than pile up at its end temperatures, and a table's equal temperatures
    count once, at their mean log10 a_T.
    """

    # log10 a_T = 2, 1, 0, -1, -2 at 10 ... 50 C.
    TABLE = {'Temperature': [10.0, 20.0, 30.0, 40.0, 50.0],
             'a_T': [1e2, 1e1, 1e0, 1e-1, 1e-2]}
    # (master curve, table, points kept, temperatures left)
    BUNDLED = (
        ('VeroCyan-80C_mastercurve.tsv', 'VeroCyan-80C_shiftfactors.tsv',
         575, (-10.0, 109.5)),
        ('PETMP-TATATO-OLD-wide-bar-55C_mastercurve.tsv',
         'PETMP-TATATO-OLD-wide-bar-55C_shiftfactors.tsv',
         343, (30.5, 90.0)),
        ('PMMA-R09-master-clean-148C.csv', 'PMMA-R09-shift-factors-148C.csv',
         40, (122.8, 167.7)),
        ('agilus30-20C_mastercurve.tsv', 'agilus30-20C_shiftfactors.tsv',
         430, (-29.9, 69.9)),
        ('dgeba-ipda-wide-bar-170C_mastercurve.tsv',
         'dgeba-ipda-wide-bar-170C_shiftfactors.tsv', 517, (105.1, 194.7)),
    )

    @staticmethod
    def _master(freqs):
        freqs = np.asarray(freqs, dtype=float)
        n = len(freqs)
        return pd.DataFrame({'Frequency': freqs, "E'": np.full(n, 100.0),
                             "E''": np.full(n, 10.0)})

    def _temperatures(self, freqs, table):
        result = tts_frequency_to_temperature_V2(
            self._master(freqs), 'manual', shiftData=table)
        return np.sort(result['Temperature'].to_numpy())

    def test_points_beyond_the_a_T_range_are_dropped_and_its_ends_kept(self):
        """Of 1e-3 ... 1e3 rad/s, the points at a_T 1e-2 and 1e2 (the
        table's ends) and 1 are kept, each with its own E' and E''; 1e-3
        and 1e3 leave the view."""
        master = pd.DataFrame({'Frequency': [1e-2, 1e3, 1.0, 1e-3, 1e2],
                               "E'": [300.0, 100.0, 500.0, 200.0, 400.0],
                               "E''": [20.0, 50.0, 10.0, 40.0, 30.0]})
        result = tts_frequency_to_temperature_V2(master, 'manual',
                                                 shiftData=self.TABLE)
        np.testing.assert_allclose(result['Temperature'].to_numpy(),
                                   [10.0, 30.0, 50.0], rtol=0, atol=1e-9)
        self.assertListEqual(list(result["E'"]), [400.0, 500.0, 300.0])
        self.assertListEqual(list(result["E''"]), [30.0, 10.0, 20.0])

    def test_range_is_the_extreme_a_T_of_the_usable_rows(self):
        """A noisy interior a_T of 10**2.5 widens the range past the end
        rows' 10**2; a zero a_T does not widen it below 10**-2."""
        table = {'Temperature': [0.0, 10.0, 20.0, 30.0, 40.0, 50.0],
                 'a_T': [0.0, 1e2, 1e1, 10.0 ** 2.5, 1e-1, 1e-2]}
        got = self._temperatures(
            [1e-5, 1e-2, 10.0 ** 2.2, 10.0 ** 2.5, 10.0 ** 2.6], table)
        self.assertEqual(len(got), 3, got)

    def test_repeated_temperature_takes_the_averaged_curve(self):
        """Table rows at 20 C with log10 a_T 2 and 0 count as one at 1:
        a_T 1, 10 and 100 read 25, 20 and 15 C, not a plateau at 20."""
        table = {'Temperature': [10.0, 20.0, 20.0, 30.0],
                 'a_T': [1e3, 1e2, 1e0, 1e-1]}
        np.testing.assert_allclose(
            self._temperatures([1.0, 1e1, 1e2], table), [15.0, 20.0, 25.0],
            rtol=0, atol=1e-9)

    def test_no_point_inside_the_a_T_range_raises_naming_the_usual_causes(
            self):
        """Every point beyond the table's a_T range is a ValueError naming
        a different reference temperature, frequencies in Hz and the frequency
        the view is drawn at."""
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(
                self._master([1e5, 1e6]), 'manual', shiftData=self.TABLE,
                omega_ref=2.5)
        message = str(ctx.exception)
        self.assertIn('reference', message.lower())
        self.assertIn('Hz', message)
        self.assertIn('"Temperature view at" frequency, 2.5 rad/s', message)

    def test_bundled_master_curves_keep_the_points_their_tables_reach(self):
        """Each bundled master curve against its own table keeps the points
        and temperature span the five tables reach at 1 rad/s."""
        for master, table_name, n_kept, (lo, hi) in self.BUNDLED:
            with self.subTest(master=master):
                upload = _bundled(master, 'frequency')
                df = pd.DataFrame({'Frequency': upload['Frequency'],
                                   "E'": upload['E Storage'],
                                   "E''": upload['E Loss']})
                result = tts_frequency_to_temperature_V2(
                    df, 'manual', shiftData=_bundled(table_name, 'shift'))
                T = result['Temperature'].to_numpy()
                self.assertEqual(len(T), n_kept)
                self.assertAlmostEqual(T.min(), lo, delta=0.06)
                self.assertAlmostEqual(T.max(), hi, delta=0.06)


if __name__ == '__main__':
    unittest.main()
