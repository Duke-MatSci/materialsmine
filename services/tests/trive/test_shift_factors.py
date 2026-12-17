"""
Time–temperature superposition shift factors and the TTS frequency/temperature
conversions: WLF, Arrhenius (`_arr_shift`), the piecewise `hybrid_shift`, the
inverse WLF and inverse hybrid, and the `tts_*` DataFrame transforms that
apply them.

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

from app.trive.shift import (
    wlf_shift,
    _arr_shift,
    hybrid_shift,
    inverse_wlf_shift,
    _inverse_arr_shift,
    inverse_hybrid_shift,
)
from app.trive.tts import (
    tts_temperature_to_frequency_V2,
    tts_frequency_to_temperature,
    tts_frequency_to_temperature_hybrid,
    tts_frequency_to_temperature_V2,
)
from app.trive.calibration import estimate_tg
from app.config import Config
from app.utils.util import upload_init

from ._paths import DYNAMFIT_DIR


class TestWlfShift(unittest.TestCase):
    def test_identity_at_T_ref(self):
        # T == T_ref → a_T == 1.0 exactly.
        T = np.array([100.0])
        result = wlf_shift(T, T_ref=100.0, C1=17.44, C2=51.6)
        np.testing.assert_array_equal(result, np.array([1.0]))

    def test_known_value(self):
        # T - T_ref = C2 → denom = 2*C2, exponent = -C1/2.
        # With C1=2 and C2=10 → a_T = 10^-1 = 0.1.
        T = np.array([20.0])
        result = wlf_shift(T, T_ref=10.0, C1=2.0, C2=10.0)
        np.testing.assert_allclose(result, np.array([0.1]))

    def test_array_in_array_out(self):
        T = np.array([100.0, 110.0, 120.0])
        result = wlf_shift(T, T_ref=100.0, C1=17.44, C2=51.6)
        self.assertIsInstance(result, np.ndarray)
        self.assertEqual(result.shape, (3,))

    def test_raises_on_singularity(self):
        # T - T_ref = -C2 → denom = 0.
        T = np.array([0.0])
        with self.assertRaises(ValueError):
            wlf_shift(T, T_ref=51.6, C1=17.44, C2=51.6)

    def test_raises_on_array_with_singularity(self):
        # One element hits the singularity.
        T = np.array([100.0, 0.0, 120.0])
        with self.assertRaises(ValueError):
            wlf_shift(T, T_ref=51.6, C1=17.44, C2=51.6)

    def test_accepts_scalar(self):
        # Scalar input is promoted to length-1 ndarray output.
        result = wlf_shift(100.0, T_ref=100.0, C1=17.44, C2=51.6)
        self.assertIsInstance(result, np.ndarray)
        self.assertEqual(result.shape, (1,))
        np.testing.assert_array_equal(result, np.array([1.0]))

    def test_rejects_2d_ndarray(self):
        with self.assertRaises(AssertionError):
            wlf_shift(np.array([[100.0, 110.0]]), T_ref=100.0, C1=17.44, C2=51.6)


class TestArrShift(unittest.TestCase):
    def test_identity_at_T_ref(self):
        # T == T_ref → a_T == 1.0 exactly.
        T = np.array([25.0])
        result = _arr_shift(T, T_ref=25.0, Ea=50.0)
        np.testing.assert_array_equal(result, np.array([1.0]))

    def test_direction(self):
        # With Ea > 0, T > T_ref → a_T < 1.
        T = np.array([50.0])
        result = _arr_shift(T, T_ref=25.0, Ea=50.0)
        self.assertLess(result[0], 1.0)

    def test_raises_at_absolute_zero(self):
        T = np.array([-273.15])
        with self.assertRaises(ValueError):
            _arr_shift(T, T_ref=25.0, Ea=50.0)


class TestHybridShift(unittest.TestCase):
    T_REF = 25.0
    C1 = 17.44
    C2 = 51.6
    EA = 50.0  # kJ/mol

    def test_ascending_mixed(self):
        # Crosses T_ref; result preserves ascending order, monotone-decreasing in T.
        T = np.array([10.0, 20.0, 30.0, 40.0])
        result = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(result.shape, T.shape)
        self.assertTrue(np.all(np.diff(result) <= 0))

    def test_descending_mixed(self):
        # Descending T → a_T monotonically increasing along the input.
        T = np.array([40.0, 30.0, 20.0, 10.0])
        result = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(result.shape, T.shape)
        self.assertTrue(np.all(np.diff(result) >= 0))

    def test_ascending_and_descending_consistent(self):
        # The same temperatures in opposite order should produce the same a_T
        # values, just reversed.
        T_asc = np.array([10.0, 20.0, 30.0, 40.0])
        T_desc = T_asc[::-1]
        result_asc = hybrid_shift(T_asc, self.T_REF, self.C1, self.C2, self.EA)
        result_desc = hybrid_shift(T_desc, self.T_REF, self.C1, self.C2, self.EA)
        np.testing.assert_allclose(result_desc, result_asc[::-1])

    def test_all_below_T_ref(self):
        # All Arrhenius; final element at T == T_ref gives a_T == 1.
        T = np.array([10.0, 20.0, 25.0])
        result = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(result.shape, T.shape)
        np.testing.assert_allclose(result[-1], 1.0)

    def test_all_above_T_ref(self):
        # All WLF; with positive C1, a_T < 1 throughout.
        T = np.array([30.0, 40.0, 50.0])
        result = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(result.shape, T.shape)
        self.assertTrue(np.all(result < 1.0))

    def test_accepts_scalar_below_T_ref(self):
        # Scalar at T_ref → Arrhenius bucket → a_T == 1.
        result = hybrid_shift(self.T_REF, self.T_REF, self.C1, self.C2, self.EA)
        self.assertIsInstance(result, np.ndarray)
        self.assertEqual(result.shape, (1,))
        np.testing.assert_allclose(result, np.array([1.0]))

    def test_accepts_scalar_above_T_ref(self):
        # Scalar above T_ref → WLF bucket → a_T < 1.
        result = hybrid_shift(self.T_REF + 10.0, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(result.shape, (1,))
        self.assertLess(result[0], 1.0)

    def test_accepts_single_element_array(self):
        T = np.array([self.T_REF + 10.0])
        result = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(result.shape, (1,))

    def test_rejects_2d_ndarray(self):
        with self.assertRaises(AssertionError):
            hybrid_shift(
                np.array([[10.0, 20.0]]),
                self.T_REF, self.C1, self.C2, self.EA,
            )

    def test_rejects_non_finite(self):
        T = np.array([10.0, np.nan, 30.0])
        with self.assertRaises(AssertionError):
            hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)

    def test_rejects_unsorted(self):
        T = np.array([10.0, 30.0, 20.0, 40.0])
        with self.assertRaises(AssertionError):
            hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)

    def test_accepts_duplicate_temperatures(self):
        # Real ramps carry repeated temperature rows (the bundled VeroCyan
        # sample has one), so ties must not trip the monotonicity check:
        # duplicates get identical shift factors that agree with the tie-free
        # evaluation.
        T_ties = np.array([10.0, 20.0, 20.0, 30.0, 40.0])
        T_uniq = np.array([10.0, 20.0, 30.0, 40.0])
        a_ties = hybrid_shift(T_ties, self.T_REF, self.C1, self.C2, self.EA)
        a_uniq = hybrid_shift(T_uniq, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(a_ties[1], a_ties[2])
        np.testing.assert_allclose(a_ties[[0, 1, 3, 4]], a_uniq)

    def test_accepts_duplicate_temperatures_descending(self):
        T = np.array([40.0, 30.0, 20.0, 20.0, 10.0])
        result = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        reversed_eval = hybrid_shift(
            T[::-1], self.T_REF, self.C1, self.C2, self.EA,
        )
        np.testing.assert_allclose(result, reversed_eval[::-1])

    def test_accepts_all_constant_temperatures(self):
        # An all-tie array satisfies both direction tests; it lands in the
        # ascending branch, where the direction is irrelevant anyway.
        T = np.full(3, self.T_REF + 10.0)
        result = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        self.assertEqual(result.shape, T.shape)
        self.assertTrue(np.all(result == result[0]))

    def test_a_T_ref_scales_output(self):
        # a_T_ref multiplies every returned shift factor.
        T = np.array([10.0, 20.0, 30.0, 40.0])
        base = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        scaled = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA, a_T_ref=5.0)
        np.testing.assert_allclose(scaled, 5.0 * base)

    def test_explicit_ascending_matches_autodetect(self):
        # Passing ascending explicitly bypasses direction detection but must
        # yield the same numbers as letting hybrid_shift detect it.
        T = np.array([10.0, 20.0, 30.0, 40.0])
        auto = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        forced = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA, ascending=True)
        np.testing.assert_allclose(forced, auto)

    def test_explicit_descending_matches_autodetect(self):
        T = np.array([40.0, 30.0, 20.0, 10.0])
        auto = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        forced = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA, ascending=False)
        np.testing.assert_allclose(forced, auto)


class TestInverseWlfShift(unittest.TestCase):
    T_REF = 100.0
    C1 = 17.44
    C2 = 51.6

    def test_identity_at_a_T_unity(self):
        # log10(1) = 0 → T = T_ref exactly.
        result = inverse_wlf_shift(np.array([1.0]), self.T_REF, self.C1, self.C2)
        np.testing.assert_array_equal(result, np.array([self.T_REF]))

    def test_round_trip_with_wlf_shift(self):
        # T → a_T → T should recover the original temperatures.
        T = np.array([110.0, 120.0, 150.0, 200.0])
        a_T = wlf_shift(T, self.T_REF, self.C1, self.C2)
        T_back = inverse_wlf_shift(a_T, self.T_REF, self.C1, self.C2)
        np.testing.assert_allclose(T_back, T)

    def test_accepts_scalar(self):
        result = inverse_wlf_shift(1.0, self.T_REF, self.C1, self.C2)
        self.assertIsInstance(result, np.ndarray)
        self.assertEqual(result.shape, (1,))

    def test_rejects_2d_ndarray(self):
        with self.assertRaises(AssertionError):
            inverse_wlf_shift(np.array([[1.0, 0.5]]), self.T_REF, self.C1, self.C2)

    def test_raises_on_nonpositive_a_T(self):
        with self.assertRaises(ValueError):
            inverse_wlf_shift(np.array([0.0]), self.T_REF, self.C1, self.C2)
        with self.assertRaises(ValueError):
            inverse_wlf_shift(np.array([-1.0]), self.T_REF, self.C1, self.C2)


class TestInverseHybridShift(unittest.TestCase):
    """
    Inverse of the piecewise hybrid model. The branch decision is a threshold
    at a_T == a_T_ref (the hybrid's value at T_ref): at-or-above inverts
    through Arrhenius, below through WLF — exact for physical parameters,
    where both branches are monotone decreasing and meet at (T_ref, a_T_ref).
    """

    T_REF = 25.0
    C1 = 17.44
    C2 = 51.6
    EA = 200.0

    def test_identity_at_a_T_unity(self):
        result = inverse_hybrid_shift(np.array([1.0]), self.T_REF,
                                      self.C1, self.C2, self.EA)
        np.testing.assert_allclose(result, [self.T_REF])

    def test_round_trip_spanning_the_crossover(self):
        # Forward then inverse recovers T on BOTH sides of T_REF, including
        # points close to the kink.
        T = np.array([-20.0, 0.0, 24.0, 25.0, 26.0, 60.0, 120.0])
        a_T = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        T_back = inverse_hybrid_shift(a_T, self.T_REF, self.C1, self.C2, self.EA)
        np.testing.assert_allclose(T_back, T, atol=1e-9)

    def test_branches_match_the_dedicated_inverses(self):
        # Cold side (a_T > 1) is pure inverse Arrhenius; hot side (a_T < 1)
        # is pure inverse WLF about the same reference.
        cold = np.array([10.0, 1e3])
        hot = np.array([0.5, 1e-3])
        got_hot = inverse_hybrid_shift(hot, self.T_REF, self.C1, self.C2, self.EA)
        np.testing.assert_allclose(
            got_hot, inverse_wlf_shift(hot, self.T_REF, self.C1, self.C2))
        got_cold = inverse_hybrid_shift(cold, self.T_REF, self.C1, self.C2, self.EA)
        expected_cold = _inverse_arr_shift(cold, self.T_REF, self.EA)
        self.assertTrue(np.all(got_cold <= self.T_REF))
        np.testing.assert_allclose(got_cold, expected_cold)

    def test_a_T_ref_rescales_the_threshold(self):
        # Data referenced off T_REF: forward with a_T_ref K, inverse with the
        # same K, round-trips.
        K = 10.0 ** 1.7
        T = np.array([-10.0, 25.0, 80.0])
        a_T = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA, a_T_ref=K)
        T_back = inverse_hybrid_shift(a_T, self.T_REF, self.C1, self.C2,
                                      self.EA, a_T_ref=K)
        np.testing.assert_allclose(T_back, T, atol=1e-9)

    def test_preserves_input_order_without_sorting(self):
        # Unlike hybrid_shift, the input needs no sort order (the branch test
        # is elementwise); output stays aligned with input.
        T = np.array([60.0, -20.0, 25.0, 120.0, 0.0])
        a_T = np.concatenate([
            hybrid_shift(np.sort(T), self.T_REF, self.C1, self.C2, self.EA)
        ])[np.argsort(np.argsort(T))]
        T_back = inverse_hybrid_shift(a_T, self.T_REF, self.C1, self.C2, self.EA)
        np.testing.assert_allclose(T_back, T, atol=1e-9)

    def test_accepts_scalar(self):
        result = inverse_hybrid_shift(1.0, self.T_REF, self.C1, self.C2, self.EA)
        self.assertIsInstance(result, np.ndarray)
        self.assertEqual(result.shape, (1,))

    def test_raises_on_nonpositive_a_T(self):
        for bad in (0.0, -1.0, np.nan):
            with self.assertRaises(ValueError):
                inverse_hybrid_shift(np.array([bad]), self.T_REF,
                                     self.C1, self.C2, self.EA)

    def test_raises_beyond_the_wlf_horizon(self):
        # log10(a_T) <= -C1 is reached by WLF only as T → ∞; past it the raw
        # inverse-WLF formula would return a finite wrong-branch temperature,
        # so the hybrid inverse must refuse instead.
        beyond = np.array([10.0 ** (-self.C1 - 0.5)])
        with self.assertRaises(ValueError) as ctx:
            inverse_hybrid_shift(beyond, self.T_REF, self.C1, self.C2, self.EA)
        self.assertIn('horizon', str(ctx.exception))

    def test_raises_on_unphysical_parameters(self):
        # Negative Ea makes the Arrhenius side increase with T, contradicting
        # the split; the branch-consistency check catches it.
        with self.assertRaises(ValueError):
            inverse_hybrid_shift(np.array([100.0]), self.T_REF,
                                 self.C1, self.C2, -self.EA)


class TestTtsTemperatureToFrequencyV2(unittest.TestCase):
    T_REF = 25.0
    C1 = 17.44
    C2 = 51.6
    EA = 50.0
    MASTER_FREQ = 2.5

    def _input_df(self, T_values):
        # Build a temperature sweep whose hybrid TTS shift collapses every row
        # to MASTER_FREQ: per-row Frequency = MASTER_FREQ / a_T(T).
        T = np.array(T_values, dtype=float)
        a_T = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        n = len(T)
        return pd.DataFrame({
            'Temperature': T,
            'Frequency': self.MASTER_FREQ / a_T,
            "E'": np.full(n, 100.0),
            "E''": np.full(n, 10.0),
        })

    def _params(self, **overrides):
        # T_REF stands in for both Tg (WLF reference) and TC (hybrid crossover);
        # the fixture data round-trips for either interpretation.
        kwargs = dict(Tg=self.T_REF, TC=self.T_REF,
                      C1=self.C1, C2=self.C2, Ea=self.EA)
        kwargs.update(overrides)
        return kwargs

    def _plain_df(self, T_values):
        # A minimal df with unit source frequency, so post-shift Frequency == a_T
        # and clamping is driven purely by the WLF shift magnitude.
        T = np.array(T_values, dtype=float)
        n = len(T)
        return pd.DataFrame({
            'Temperature': T,
            'Frequency': np.ones(n),
            "E'": np.full(n, 100.0),
            "E''": np.full(n, 10.0),
        })

    def test_clamps_rows_beyond_valid_shift_window(self):
        # Tg=25, C2=51.6 → WLF singularity at -26.6°C. T=-20°C sits near it and
        # yields |log10 a_T| ≈ 119 ≫ MAX_ABS_LOG10_SHIFT, so that row must be
        # dropped rather than blow the frequency axis out to ~1e120.
        df = self._plain_df([-20.0, 25.0, 40.0])
        result = tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        self.assertEqual(len(result), 2)  # the T=-20 row is clamped away
        self.assertTrue(np.all(np.isfinite(result['Frequency'].to_numpy())))

    def test_raises_when_all_rows_outside_shift_window(self):
        # Every row near the singularity → nothing survives the window → error.
        df = self._plain_df([-20.0, -22.0])
        with self.assertRaisesRegex(ValueError, 'valid shift-factor window'):
            tts_temperature_to_frequency_V2(df, 'WLF', **self._params())

    def test_output_columns(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        self.assertListEqual(list(result.columns), ['Frequency', 'Temperature', "E'", "E''"])

    def test_output_length(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        self.assertEqual(len(result), len(df))

    def test_temperature_column_is_T_ref(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        np.testing.assert_array_equal(
            result['Temperature'].values, np.full(len(df), self.T_REF),
        )

    def test_hybrid_round_trip(self):
        # Data was built via hybrid_shift → 'hybrid' TTS recovers MASTER_FREQ.
        df = self._input_df([20.0, 25.0, 30.0, 35.0])
        result = tts_temperature_to_frequency_V2(df, 'hybrid', **self._params())
        np.testing.assert_allclose(result['Frequency'].values, self.MASTER_FREQ)

    def test_WLF_round_trip_above_T_ref(self):
        # All T > T_ref: hybrid_shift == wlf_shift, so 'WLF' TTS also recovers
        # MASTER_FREQ on data built via hybrid_shift.
        df = self._input_df([30.0, 35.0, 40.0])
        result = tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        np.testing.assert_allclose(result['Frequency'].values, self.MASTER_FREQ)

    def test_identity_single_row_at_T_ref(self):
        # Single row at T_ref → a_T == 1 → output Frequency == input Frequency.
        df = self._input_df([self.T_REF])
        result_wlf = tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        result_hybrid = tts_temperature_to_frequency_V2(df, 'hybrid', **self._params())
        np.testing.assert_allclose(result_wlf['Frequency'].values, df['Frequency'].values)
        np.testing.assert_allclose(result_hybrid['Frequency'].values, df['Frequency'].values)

    def test_shiftData_override_uses_supplied_a_T(self):
        # When shiftData is provided, it multiplies Frequency directly;
        # shift_model parameters are ignored. With a Temperature column the
        # factors are interpolated onto the data temperatures — an identity here
        # since the grids coincide.
        df = self._input_df([25.0, 30.0, 35.0])
        shiftData = {'Temperature': [25.0, 30.0, 35.0], 'a_T': [0.5, 1.5, 2.0]}
        result = tts_temperature_to_frequency_V2(
            df, 'WLF', **self._params(shiftData=shiftData),
        )
        expected = df['Frequency'].values * np.array([0.5, 1.5, 2.0])
        np.testing.assert_allclose(
            np.sort(result['Frequency'].values), np.sort(expected),
        )

    def test_E_columns_preserved(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_temperature_to_frequency_V2(df, 'hybrid', **self._params())
        # E' and E'' are constant 100/10 throughout the fixture; they should
        # pass through unchanged regardless of row order.
        np.testing.assert_array_equal(result["E'"].values, np.full(3, 100.0))
        np.testing.assert_array_equal(result["E''"].values, np.full(3, 10.0))

    def test_does_not_mutate_input(self):
        df = self._input_df([25.0, 30.0, 35.0])
        original_columns = list(df.columns)
        tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        self.assertListEqual(list(df.columns), original_columns)

    def test_rejects_unknown_shift_model(self):
        # Unknown shift_model is a server-bug class: the route's allow-list
        # must match this function's, so reaching here with 'bogus' is a
        # contract violation rather than user error.
        df = self._input_df([25.0, 30.0, 35.0])
        with self.assertRaises(AssertionError):
            tts_temperature_to_frequency_V2(df, 'bogus', **self._params())

    def test_manual_with_shiftData_succeeds(self):
        # 'manual' selects the shiftData path; WLF/hybrid params are ignored.
        df = self._input_df([25.0, 30.0, 35.0])
        shiftData = {'Temperature': [25.0, 30.0, 35.0], 'a_T': [0.5, 1.5, 2.0]}
        result = tts_temperature_to_frequency_V2(
            df, 'manual', shiftData=shiftData,
        )
        expected = df['Frequency'].values * np.array([0.5, 1.5, 2.0])
        np.testing.assert_allclose(
            np.sort(result['Frequency'].values), np.sort(expected),
        )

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
            tts_temperature_to_frequency_V2(df, 'manual', **self._params())

    def test_output_has_reset_index(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_temperature_to_frequency_V2(df, 'WLF', **self._params())
        self.assertListEqual(list(result.index), list(range(len(result))))

    def test_missing_frequency_column_assumes_one_hz(self):
        # Pure temperature sweep input (no Frequency col) → shifted Frequency == a_T.
        T = np.array([20.0, 25.0, 30.0])
        df = pd.DataFrame({
            'Temperature': T,
            "E'": np.full(len(T), 100.0),
            "E''": np.full(len(T), 10.0),
        })
        result = tts_temperature_to_frequency_V2(df, 'hybrid', **self._params())
        expected_a_T = hybrid_shift(T, self.T_REF, self.C1, self.C2, self.EA)
        np.testing.assert_allclose(
            np.sort(result['Frequency'].values), np.sort(expected_a_T),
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

    DGEBA = 'dgeba-ipd-wide-bar-1Hz_temp.tsv'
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
        for row, expected in ((0, 11.085078), (47, 3.469396),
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
        self.assertAlmostEqual(log10_a_T[0], 11.348602 + 4.061774, delta=2e-6)
        self.assertAlmostEqual(log10_a_T[37], 2.844897 + 4.061774, delta=2e-6)
        self.assertAlmostEqual(log10_a_T[74], 0.0, delta=1e-12)

    def test_bt_ignores_wlf_and_hybrid_parameters(self):
        """C1, C2, Ea and TC do not change a 'BT' result."""
        df = _bt_peaked_df()
        bare = tts_temperature_to_frequency_V2(df, 'BT', Tg=40.0)
        with_params = tts_temperature_to_frequency_V2(
            df, 'BT', Tg=40.0, TC=60.0, C1=17.44, C2=51.6, Ea=150.0)
        pd.testing.assert_frame_equal(with_params, bare)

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
        """A Frequency column whose values differ between rows is a
        ValueError: BT needs one measurement frequency."""
        df = _bt_peaked_df()
        df['Frequency'] = np.where(np.arange(len(df)) % 2, 10.0, 1.0)
        with self.assertRaises(ValueError):
            tts_temperature_to_frequency_V2(df, 'BT', Tg=40.0)

    def test_bt_needs_a_reference_temperature(self):
        """'BT' without Tg is a ValueError that names Tg."""
        with self.assertRaisesRegex(ValueError, 'Tg'):
            tts_temperature_to_frequency_V2(_bt_peaked_df(), 'BT')

    def test_bt_refuses_a_reference_where_the_loss_is_too_low(self):
        """A Tg where tan delta is under the floor is a ValueError about the
        low loss, not about the 15-decade shift window."""
        df, _ = _bt_bundled_df(self.DGEBA)
        Tg = float(df['Temperature'].iloc[91])
        with self.assertRaises(ValueError) as ctx:
            tts_temperature_to_frequency_V2(df, 'BT', Tg=Tg)
        message = str(ctx.exception)
        self.assertIn('loss', message.lower())
        self.assertNotIn('shift-factor window', message)
        self.assertNotIn('≤ 15', message)

    def test_bt_rejects_a_reference_outside_the_sweep(self):
        """A Tg beyond the sweep's temperatures is a ValueError."""
        for Tg in (-10.0, 110.0):
            with self.subTest(Tg=Tg):
                with self.assertRaises(ValueError):
                    tts_temperature_to_frequency_V2(_bt_peaked_df(), 'BT',
                                                    Tg=Tg)

    def test_bt_rejects_a_sweep_without_a_tan_delta_peak(self):
        """'BT' applies the rubber correction, so a sweep whose tan delta
        has no peak is a ValueError."""
        T = np.arange(0.0, 101.0, 2.0)
        df = _bt_peaked_df(tan_delta=0.05 + 0.002 * T)
        with self.assertRaises(ValueError):
            tts_temperature_to_frequency_V2(df, 'BT', Tg=50.0)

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
        """With a shift table, 'BT' uses the table: no Tg, no constant
        Frequency and no tan delta peak are needed."""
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
        ('dgeba-ipd-wide-bar-1Hz_temp.tsv',
         'dgeba-ipd-wide-bar-170C_shiftfactors.tsv', 91, (99.97, 195.98)),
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
        the two share no temperature range, raised before the 15-decade
        guard whether or not the extrapolation would pass it."""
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
                self.assertNotIn('shift-factor window', message)

    def test_rows_inside_the_range_but_past_fifteen_decades_keep_the_guard(
            self):
        """When every row lies inside the table's range but past the
        15-decade guard, the guard's error stands."""
        table = {'Temperature': [0.0, 80.0], 'a_T': [1e20, 1e18]}
        with self.assertRaisesRegex(ValueError, 'shift-factor window'):
            tts_temperature_to_frequency_V2(
                _table_sweep([10.0, 20.0, 30.0]), 'manual', shiftData=table)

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


class TestTtsFrequencyToTemperature(unittest.TestCase):
    T_REF = 25.0
    C1 = 17.44
    C2 = 51.6
    OMEGA_REF = 1.0

    def _input_df(self, T_values):
        # Build a freq sweep whose inverse-WLF maps each row back to T in T_values:
        # per-row Frequency = OMEGA_REF * a_T(T).
        T = np.array(T_values, dtype=float)
        a_T = wlf_shift(T, self.T_REF, self.C1, self.C2)
        n = len(T)
        return pd.DataFrame({
            'Frequency': self.OMEGA_REF * a_T,
            "E'": np.full(n, 100.0),
            "E''": np.full(n, 10.0),
        })

    def test_output_columns(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        self.assertListEqual(list(result.columns), ['Frequency', 'Temperature', "E'", "E''"])

    def test_output_length(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        self.assertEqual(len(result), len(df))

    def test_frequency_column_is_omega_ref(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        np.testing.assert_array_equal(
            result['Frequency'].values, np.full(len(df), self.OMEGA_REF),
        )

    def test_round_trip_temperatures(self):
        T_input = [27.0, 30.0, 35.0]
        df = self._input_df(T_input)
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        np.testing.assert_allclose(result['Temperature'].values, sorted(T_input))

    def test_identity_at_omega_ref(self):
        # Frequency == omega_ref means a_T = 1, so inverse WLF gives T = T_ref.
        df = pd.DataFrame({
            'Frequency': [self.OMEGA_REF],
            "E'": [100.0],
            "E''": [10.0],
        })
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        np.testing.assert_allclose(result['Temperature'].values, [self.T_REF])

    def test_E_columns_preserved(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        np.testing.assert_array_equal(result["E'"].values, np.full(3, 100.0))
        np.testing.assert_array_equal(result["E''"].values, np.full(3, 10.0))

    def test_does_not_mutate_input(self):
        df = self._input_df([25.0, 30.0, 35.0])
        original_columns = list(df.columns)
        original_freq = df['Frequency'].to_numpy().copy()
        tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        self.assertListEqual(list(df.columns), original_columns)
        np.testing.assert_array_equal(df['Frequency'].values, original_freq)

    def test_output_has_reset_index(self):
        df = self._input_df([25.0, 30.0, 35.0])
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        self.assertListEqual(list(result.index), list(range(len(result))))

    def test_output_sorted_by_temperature(self):
        df = self._input_df([35.0, 27.0, 30.0])  # unsorted
        result = tts_frequency_to_temperature(df, self.OMEGA_REF, self.T_REF, self.C1, self.C2)
        T = result['Temperature'].values
        self.assertTrue(np.all(np.diff(T) >= 0))

    def test_round_trip_with_V2(self):
        # Scatter a master curve across temperatures with freq_to_temp, then
        # collapse back with V2. Frequencies must match the original master.
        master_freqs = np.array([0.1, 1.0, 10.0])
        df_master = pd.DataFrame({
            'Frequency': master_freqs,
            "E'": [100.0, 200.0, 300.0],
            "E''": [10.0, 20.0, 30.0],
        })
        scattered = tts_frequency_to_temperature(
            df_master, self.OMEGA_REF, self.T_REF, self.C1, self.C2,
        )
        recovered = tts_temperature_to_frequency_V2(
            scattered, 'WLF', Tg=self.T_REF, C1=self.C1, C2=self.C2,
        )
        np.testing.assert_allclose(
            np.sort(recovered['Frequency'].values), np.sort(master_freqs),
        )


class TestTtsFrequencyToTemperatureV2(unittest.TestCase):
    """
    The manual + WLF + hybrid frequency→temperature visualization inverse.
    Anything else — incomplete WLF/hybrid parameters, an uninvertible table —
    RAISES so the route's 400 snackbar tells the user their inputs were
    unusable (the old silent universal-WLF fallback is gone).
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

    def test_manual_differs_from_typed_wlf(self):
        # The shift table actually reaches the mapping — its temperatures are
        # not just a WLF evaluation at the same reference.
        df = self._master_df([0.1, 1.0, 10.0])
        manual = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        wlf = tts_frequency_to_temperature_V2(
            df, 'WLF', Tg=30.0, C1=17.44, C2=51.6,
        )
        self.assertFalse(np.allclose(
            np.sort(manual['Temperature'].values),
            np.sort(wlf['Temperature'].values),
        ))

    def test_mismatched_grid_interpolates(self):
        # 5-row shift table, 3-row master curve → 3 temperatures.
        df = self._master_df([0.1, 1.0, 10.0])
        result = tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        self.assertEqual(len(result), 3)

    # --- WLF path ---
    def test_WLF_path_matches_old_function(self):
        df = self._master_df([0.1, 1.0, 10.0])
        Tg, C1, C2 = 30.0, 17.44, 51.6
        got = tts_frequency_to_temperature_V2(df, 'WLF', Tg=Tg, C1=C1, C2=C2)
        exp = tts_frequency_to_temperature(df, self.OMEGA_REF, Tg, C1, C2)
        np.testing.assert_allclose(got['Temperature'].values, exp['Temperature'].values)

    def test_insufficient_WLF_params_raises_naming_the_gap(self):
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(df, 'WLF', Tg=30.0, C1=None, C2=51.6)
        self.assertIn('C1', str(ctx.exception))

    def test_WLF_without_Tg_raises_and_says_enter_it(self):
        # Tg cannot be estimated from a master curve, so the message must
        # steer the user to type it.
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(df, 'WLF', C1=17.44, C2=51.6)
        self.assertIn('Tg', str(ctx.exception))
        self.assertIn('enter it directly', str(ctx.exception))

    # --- hybrid path ---
    def test_hybrid_path_matches_dedicated_function(self):
        df = self._master_df([0.1, 1.0, 10.0])
        TC, C1, C2, Ea = 20.0, 17.44, 51.6, 200.0
        got = tts_frequency_to_temperature_V2(
            df, 'hybrid', TC=TC, C1=C1, C2=C2, Ea=Ea,
        )
        exp = tts_frequency_to_temperature_hybrid(
            df, self.OMEGA_REF, TC, C1, C2, Ea,
        )
        np.testing.assert_allclose(got['Temperature'].values,
                                   exp['Temperature'].values)

    def test_hybrid_round_trip_against_temp_V2(self):
        # Scatter a temp sweep spanning the crossover with the forward hybrid,
        # then invert with the V2 hybrid path → recover the temperatures.
        TC, C1, C2, Ea = 25.0, 17.44, 51.6, 200.0
        temps = [5.0, 25.0, 45.0]
        temp_df = pd.DataFrame(
            {'Temperature': temps, "E'": [1.0, 2.0, 3.0], "E''": [0.1, 0.2, 0.3]}
        )
        scattered = tts_temperature_to_frequency_V2(
            temp_df, 'hybrid', TC=TC, C1=C1, C2=C2, Ea=Ea,
        )
        recovered = tts_frequency_to_temperature_V2(
            scattered, 'hybrid', TC=TC, C1=C1, C2=C2, Ea=Ea,
        )
        np.testing.assert_allclose(
            np.sort(recovered['Temperature'].values), sorted(temps), atol=1e-9,
        )

    def test_insufficient_hybrid_params_raises_naming_the_gap(self):
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(
                df, 'hybrid', TC=20.0, C1=17.44, C2=51.6, Ea=None,
            )
        self.assertIn('Ea', str(ctx.exception))

    def test_hybrid_without_TC_raises_and_says_enter_it(self):
        # Same contract as WLF's Tg: the crossover cannot be estimated from a
        # master curve, so the message must steer the user to type it.
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(
                df, 'hybrid', C1=17.44, C2=51.6, Ea=200.0,
            )
        self.assertIn('Tc', str(ctx.exception))
        self.assertIn('enter it directly', str(ctx.exception))

    # --- error paths (the old silent universal-WLF fallback is gone) ---

    def test_manual_without_shiftData_raises(self):
        # Now mirrors tts_temperature_to_frequency_V2's manual contract.
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(df, 'manual', shiftData=None)
        self.assertIn('no shift-factor file', str(ctx.exception))

    def test_bt_without_a_table_raises_value_error(self):
        """'BT' needs a temperature sweep's own moduli, so a master curve
        with no shift table is a ValueError naming Booij-Thoone."""
        df = self._master_df([0.1, 1.0, 10.0])
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(df, 'BT', Tg=30.0)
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
        self.assertIn('could not be inverted', str(ctx.exception))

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
        # A shift table with no a_T trend (equal ends) is not invertible.
        df = self._master_df([0.1, 1.0, 10.0])
        flat = {'Temperature': [10.0, 20.0, 30.0], 'a_T': [5.0, 5.0, 5.0]}
        with self.assertRaises(ValueError):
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
        df = self._master_df([0.1, 1.0, 10.0])
        original_columns = list(df.columns)
        original_freq = df['Frequency'].to_numpy().copy()
        tts_frequency_to_temperature_V2(df, 'manual', shiftData=self._shift())
        self.assertListEqual(list(df.columns), original_columns)
        np.testing.assert_array_equal(df['Frequency'].values, original_freq)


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
        ('dgeba-ipd-wide-bar-170C_mastercurve.tsv',
         'dgeba-ipd-wide-bar-170C_shiftfactors.tsv', 517, (105.1, 194.7)),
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
        table's ends) and 1 are kept; 1e-3 and 1e3 leave the view."""
        np.testing.assert_allclose(
            self._temperatures([1e-3, 1e-2, 1.0, 1e2, 1e3], self.TABLE),
            [10.0, 30.0, 50.0], rtol=0, atol=1e-9)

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
        a different reference temperature and frequencies in Hz."""
        with self.assertRaises(ValueError) as ctx:
            tts_frequency_to_temperature_V2(
                self._master([1e5, 1e6]), 'manual', shiftData=self.TABLE)
        message = str(ctx.exception)
        self.assertIn('reference', message.lower())
        self.assertIn('Hz', message)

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
