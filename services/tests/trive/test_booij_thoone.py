"""
Unit tests for Booij-Thoone shift factors from a fixed-frequency temperature
sweep: booij_thoone_log10_shift turns neighbouring temperatures' change in
log10|E*| and mean loss angle into steps of log10 a_T (Booij & Thoone 1982,
Rheol. Acta, doi 10.1007/BF01520701, eq. 34), and booij_thoone_window keeps
the rows around the reference whose tan delta clears BT_MIN_TAN_DELTA.

Reads the bundled sweeps in app/public/docs/dynamfit; no Flask app.

    python -m unittest tests.trive.test_booij_thoone
"""
import unittest
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import sys
from unittest import mock

import numpy as np

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from app.config import Config
from app.trive import (
    BT_MIN_TAN_DELTA,
    booij_thoone_log10_shift,
    booij_thoone_window,
    estimate_tg,
)
from app.utils.util import upload_init

from ._paths import DYNAMFIT_DIR
from ._peakless_sweep import PEAKLESS_SLOPE, peakless_sweep

# Ascending-temperature row -> (T in C, log10 a_T with the rubber correction
# on every row, log10 a_T without it), referred to estimate_tg's tan delta
# peak.
ACCEPTANCE = {
    'VeroCyan-1Hz_temp.tsv': {
        0: (-9.99, 13.003023, 10.801126),
        61: (48.73, 4.757874, 4.595202),
        121: (99.39, -2.959703, -2.841940),
    },
    'PETMP-TATATO-OLD-wide-bar-1Hz_temp.tsv': {
        0: (31.381, 4.997165, 4.762090),
        37: (59.314, -0.799597, -0.788552),
        74: (89.374, -2.905858, -2.006415),
    },
    'PMMA-R09-1Hz_temp-sweep-clean.csv': {
        0: (91.3812, 12.423392, 11.348602),
        37: (145.4806, 2.889641, 2.844897),
        74: (184.4753, -4.061774, -3.836805),
    },
    'agilus30-1Hz_temp.tsv': {
        0: (-30.03, 9.771676, 9.214634),
        42: (3.67, 2.259346, 2.219147),
        84: (37.70, -1.869626, -1.806636),
    },
    'dgeba-ipda-wide-bar-1Hz_temp.tsv': {
        0: (99.97, 14.202621, 11.085078),
        47: (155.74, 3.533851, 3.469396),
        90: (195.98, -4.731013, -3.397973),
        94: (199.38, -17.673837, -14.566916),
    },
}

# File -> rows booij_thoone_window keeps at the estimate_tg reference.
WINDOW_KEPT = {
    'VeroCyan-1Hz_temp.tsv': 122,
    'PETMP-TATATO-OLD-wide-bar-1Hz_temp.tsv': 75,
    'PMMA-R09-1Hz_temp-sweep-clean.csv': 75,
    'agilus30-1Hz_temp.tsv': 85,
    'dgeba-ipda-wide-bar-1Hz_temp.tsv': 91,
}


def _load(name):
    """A bundled sweep as (T, E', E'', T_ref), rows ascending in T."""
    with mock.patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
        upload = upload_init(name, 'temperature')
    T = upload['Temperature']
    E_stor, E_loss = upload['E Storage'], upload['E Loss']
    return T, E_stor, E_loss, estimate_tg(T, E_stor, E_loss)[0]


def _moduli(log10_modulus, tan_delta):
    """E' and E'' for the given log10|E*| and tan delta."""
    delta = np.arctan(tan_delta)
    modulus = 10.0 ** np.asarray(log10_modulus, dtype=float)
    return modulus * np.cos(delta), modulus * np.sin(delta)


def _peaked_sweep():
    """A sweep from 0 to 100 C with one tan delta peak, at 50 C, and |E*|
    falling 0.05 decades per C."""
    T = np.arange(0.0, 101.0, 2.0)
    tan_delta = 0.2 + 0.5 * np.exp(-((T - 50.0) / 12.0) ** 2)
    E_stor, E_loss = _moduli(9.0 - 0.05 * T, tan_delta)
    return T, E_stor, E_loss


def _exact_sweep():
    """Unevenly spaced temperatures, a quadratic log10 a_T, a constant loss
    angle n*pi/2 and |E*| = G0 * a_T**n, for which BT is exact."""
    T = np.array([0.0, 3.0, 7.5, 10.0, 18.0, 25.0, 31.0, 40.0, 52.5, 60.0,
                  71.0, 80.0, 88.0, 100.0])
    log10_a_T = -0.15 * (T - 50.0) + 0.0005 * (T - 50.0) ** 2
    n = 0.3
    E_stor, E_loss = _moduli(9.0 + n * log10_a_T,
                             np.full(len(T), np.tan(n * np.pi / 2)))
    return T, E_stor, E_loss, log10_a_T


def _floor_sweep(tan_delta):
    """A sweep from 0 to 100 C in 5 C steps with the given tan delta."""
    T = np.arange(0.0, 101.0, 5.0)
    E_stor, E_loss = _moduli(np.full(len(T), 9.0), tan_delta)
    return T, E_stor, E_loss


class TestBooijThooneLog10Shift(unittest.TestCase):
    def test_bundled_sweeps_match_the_reference_values(self):
        """Each bundled sweep, referred to its tan delta peak, gives the
        tabulated log10 a_T with the rubber correction on every row and
        without it."""
        for name, rows in ACCEPTANCE.items():
            T, E_stor, E_loss, T_ref = _load(name)
            on = booij_thoone_log10_shift(T, E_stor, E_loss, T_ref)
            off = booij_thoone_log10_shift(T, E_stor, E_loss, T_ref,
                                           rubber_correction=False)
            for out in (on, off):
                self.assertIsInstance(out, np.ndarray)
                self.assertEqual(out.shape, T.shape)
            for row, (T_row, with_rc, without_rc) in rows.items():
                with self.subTest(file=name, row=row):
                    self.assertAlmostEqual(T[row], T_row, delta=5e-5)
                    self.assertAlmostEqual(on[row], with_rc, delta=1e-6)
                    self.assertAlmostEqual(off[row], without_rc, delta=1e-6)

    def test_rows_at_one_temperature_get_one_value(self):
        """VeroCyan's two rows at -9.99 C get the same log10 a_T."""
        T, E_stor, E_loss, T_ref = _load('VeroCyan-1Hz_temp.tsv')
        self.assertEqual(T[0], T[1])
        out = booij_thoone_log10_shift(T, E_stor, E_loss, T_ref)
        self.assertEqual(out[0], out[1])

    def test_constant_loss_angle_power_law_is_recovered_exactly(self):
        """With a constant loss angle and |E*| a power of a_T, BT without the
        rubber correction returns log10 a_T minus its value at T_ref."""
        T, E_stor, E_loss, log10_a_T = _exact_sweep()
        for k in (0, 6, len(T) - 1):
            with self.subTest(T_ref=T[k]):
                out = booij_thoone_log10_shift(T, E_stor, E_loss, T[k],
                                               rubber_correction=False)
                np.testing.assert_allclose(out, log10_a_T - log10_a_T[k],
                                           rtol=0, atol=1e-10)

    def test_reference_between_temperatures_is_interpolated_linearly(self):
        """A T_ref between two temperatures subtracts the linear interpolation
        of log10 a_T there, so the result interpolates to 0 at T_ref."""
        T, E_stor, E_loss, _ = _exact_sweep()
        at_node = booij_thoone_log10_shift(T, E_stor, E_loss, T[6],
                                           rubber_correction=False)
        T_ref = 0.3 * T[6] + 0.7 * T[7]
        between = booij_thoone_log10_shift(T, E_stor, E_loss, T_ref,
                                           rubber_correction=False)
        np.testing.assert_allclose(
            between, at_node - np.interp(T_ref, T, at_node),
            rtol=0, atol=1e-12,
        )

    def test_rubber_correction_divides_every_row_by_absolute_temperature(self):
        """With the correction on, |E*| proportional to absolute temperature
        adds nothing to a_T on any row, on either side of T_ref and with no
        tan delta peak in the sweep."""
        T = np.arange(0.0, 101.0, 2.0)
        E_stor, E_loss = _moduli(*peakless_sweep(T))
        for T_ref in (30.0, 50.0, 81.0):
            with self.subTest(T_ref=T_ref):
                out = booij_thoone_log10_shift(T, E_stor, E_loss, T_ref)
                np.testing.assert_allclose(out, PEAKLESS_SLOPE * (T - T_ref),
                                           rtol=0, atol=1e-10)

    def test_repeated_temperature_averages_log_modulus_and_loss_angle(self):
        """Rows sharing a temperature act as one row whose log10|E*| and loss
        angle are those rows' means, and each gets that row's value."""
        T, E_stor, E_loss = _peaked_sweep()
        k = 10  # 20 C
        modulus = np.hypot(E_stor[k], E_loss[k])
        delta = np.arctan2(E_loss[k], E_stor[k])
        extra_stor, extra_loss = (1.3 * modulus * np.cos(1.2 * delta),
                                  1.3 * modulus * np.sin(1.2 * delta))
        T_dup = np.insert(T, k + 1, T[k])
        stor_dup = np.insert(E_stor, k + 1, extra_stor)
        loss_dup = np.insert(E_loss, k + 1, extra_loss)

        mean_log = np.mean(np.log10([modulus, 1.3 * modulus]))
        mean_delta = 1.1 * delta
        stor_avg, loss_avg = E_stor.copy(), E_loss.copy()
        stor_avg[k] = 10.0 ** mean_log * np.cos(mean_delta)
        loss_avg[k] = 10.0 ** mean_log * np.sin(mean_delta)

        dup = booij_thoone_log10_shift(T_dup, stor_dup, loss_dup, 50.0,
                                       rubber_correction=False)
        avg = booij_thoone_log10_shift(T, stor_avg, loss_avg, 50.0,
                                       rubber_correction=False)
        np.testing.assert_allclose(dup, np.insert(avg, k + 1, avg[k]),
                                   rtol=0, atol=1e-10)

    def test_shuffled_rows_give_the_same_values_shuffled(self):
        """Row order in the input does not change any row's value."""
        for name in ('VeroCyan-1Hz_temp.tsv',
                     'PETMP-TATATO-OLD-wide-bar-1Hz_temp.tsv'):
            with self.subTest(file=name):
                T, E_stor, E_loss, T_ref = _load(name)
                perm = np.random.default_rng(7).permutation(len(T))
                ordered = booij_thoone_log10_shift(T, E_stor, E_loss, T_ref)
                shuffled = booij_thoone_log10_shift(
                    T[perm], E_stor[perm], E_loss[perm], T_ref)
                np.testing.assert_allclose(shuffled, ordered[perm],
                                           rtol=0, atol=1e-10)

    def test_scaling_both_moduli_changes_nothing(self):
        """E and G in any unit give the same a_T: one factor on both moduli
        leaves every value unchanged."""
        T, E_stor, E_loss, T_ref = _load(
            'PETMP-TATATO-OLD-wide-bar-1Hz_temp.tsv')
        for rubber in (True, False):
            with self.subTest(rubber_correction=rubber):
                base = booij_thoone_log10_shift(T, E_stor, E_loss, T_ref,
                                                rubber_correction=rubber)
                scaled = booij_thoone_log10_shift(
                    T, 1e-6 * E_stor, 1e-6 * E_loss, T_ref,
                    rubber_correction=rubber,
                )
                np.testing.assert_allclose(scaled, base, rtol=0, atol=1e-10)

    def test_accepts_lists_and_returns_one_float_per_row(self):
        """Plain lists are accepted; the result is a float array, one value
        per input row."""
        T, E_stor, E_loss, log10_a_T = _exact_sweep()
        out = booij_thoone_log10_shift(list(T), list(E_stor), list(E_loss),
                                       T[6], rubber_correction=False)
        self.assertIsInstance(out, np.ndarray)
        self.assertEqual(out.dtype.kind, 'f')
        self.assertEqual(out.shape, (len(T),))
        np.testing.assert_allclose(out, log10_a_T - log10_a_T[6],
                                   rtol=0, atol=1e-10)

    def test_does_not_mutate_inputs(self):
        """Neither function writes into the arrays it is given."""
        T, E_stor, E_loss = _peaked_sweep()
        perm = np.random.default_rng(3).permutation(len(T))
        T, E_stor, E_loss = T[perm], E_stor[perm], E_loss[perm]
        copies = (T.copy(), E_stor.copy(), E_loss.copy())
        booij_thoone_log10_shift(T, E_stor, E_loss, 40.0)
        booij_thoone_window(T, E_stor, E_loss, 40.0)
        for given, copy in zip((T, E_stor, E_loss), copies):
            np.testing.assert_array_equal(given, copy)

    def test_reference_outside_the_sweep_raises(self):
        """T_ref below the coldest or above the hottest temperature is a
        ValueError."""
        T, E_stor, E_loss = _peaked_sweep()
        for T_ref in (-0.5, 100.5):
            with self.subTest(T_ref=T_ref):
                with self.assertRaises(ValueError):
                    booij_thoone_log10_shift(T, E_stor, E_loss, T_ref)

    def test_non_positive_or_non_finite_modulus_raises(self):
        """A storage or loss modulus that is zero, negative, NaN or infinite
        is a ValueError."""
        T, E_stor, E_loss = _peaked_sweep()
        for column in ('storage', 'loss'):
            for bad in (0.0, -1.0e6, np.nan, np.inf):
                with self.subTest(column=column, value=bad):
                    stor, loss = E_stor.copy(), E_loss.copy()
                    (stor if column == 'storage' else loss)[5] = bad
                    with self.assertRaises(ValueError):
                        booij_thoone_log10_shift(T, stor, loss, 50.0,
                                                 rubber_correction=False)

    def test_fewer_than_two_distinct_temperatures_raises(self):
        """One row, or several at one temperature, is a ValueError."""
        for n in (1, 3):
            with self.subTest(rows=n):
                with self.assertRaises(ValueError):
                    booij_thoone_log10_shift(
                        np.full(n, 50.0), np.full(n, 1.0e9),
                        np.linspace(1.0e8, 2.0e8, n), 50.0,
                        rubber_correction=False,
                    )

    def test_non_finite_temperature_raises(self):
        """A NaN or infinite temperature is a ValueError."""
        T, E_stor, E_loss = _peaked_sweep()
        for bad in (np.nan, np.inf):
            with self.subTest(value=bad):
                T_bad = T.copy()
                T_bad[3] = bad
                with self.assertRaises(ValueError):
                    booij_thoone_log10_shift(T_bad, E_stor, E_loss, 50.0,
                                             rubber_correction=False)

    def test_temperature_at_or_below_absolute_zero_raises(self):
        """A temperature at or below -273.15 C is a ValueError naming it,
        with the rubber correction on or off; one just above is shifted."""
        T, E_stor, E_loss = _peaked_sweep()
        for rubber in (True, False):
            for bad in (-999.0, -273.15):
                with self.subTest(rubber_correction=rubber, value=bad):
                    T_bad = T.copy()
                    T_bad[3] = bad
                    with self.assertRaisesRegex(ValueError, f'{bad:g} °C'):
                        booij_thoone_log10_shift(T_bad, E_stor, E_loss, 50.0,
                                                 rubber_correction=rubber)

        # A constant loss angle n*pi/2 and |E*| proportional to T in kelvin:
        # a_T is 1 on every row once corrected, (T/T_ref)**(1/n) before.
        T = np.array([-273.0, 0.0, 50.0, 100.0])
        n = 0.3
        log10_T = np.log10(T + 273.15)
        E_stor, E_loss = _moduli(6.0 + log10_T,
                                 np.full(len(T), np.tan(n * np.pi / 2)))
        for rubber, expected in ((True, np.zeros(len(T))),
                                 (False, (log10_T - log10_T[2]) / n)):
            with self.subTest(rubber_correction=rubber, value=-273.0):
                out = booij_thoone_log10_shift(T, E_stor, E_loss, 50.0,
                                               rubber_correction=rubber)
                np.testing.assert_allclose(out, expected, rtol=0, atol=1e-10)

    def test_unequal_lengths_raise(self):
        """Inputs of different lengths are a ValueError."""
        T, E_stor, E_loss = _peaked_sweep()
        with self.assertRaises(ValueError):
            booij_thoone_log10_shift(T, E_stor, E_loss[:-1], 50.0,
                                     rubber_correction=False)


class TestBooijThooneWindow(unittest.TestCase):
    LOW = 0.5 * BT_MIN_TAN_DELTA
    HIGH = 4.0 * BT_MIN_TAN_DELTA

    def test_floor_is_half_a_percent(self):
        """The tan delta floor is 0.005."""
        self.assertEqual(BT_MIN_TAN_DELTA, 0.005)

    def test_bundled_sweeps_keep_the_stated_rows(self):
        """At the 0.005 floor and the tan delta peak reference, DGEBA-IPDA
        loses its four hottest rows and the other sweeps keep every row."""
        for name, kept in WINDOW_KEPT.items():
            with self.subTest(file=name):
                T, E_stor, E_loss, T_ref = _load(name)
                mask = booij_thoone_window(T, E_stor, E_loss, T_ref)
                self.assertIsInstance(mask, np.ndarray)
                self.assertEqual(mask.dtype, bool)
                np.testing.assert_array_equal(mask, np.arange(len(T)) < kept)

    def test_run_stops_before_the_first_sub_floor_temperature_each_side(self):
        """The kept run around T_ref ends just inside the first temperature
        under the floor on each side; rows beyond it stay out even where
        tan delta recovers."""
        T, E_stor, E_loss = _floor_sweep(
            np.where(np.isin(np.arange(0.0, 101.0, 5.0), [20.0, 80.0]),
                     self.LOW, self.HIGH))
        mask = booij_thoone_window(T, E_stor, E_loss, 50.0)
        np.testing.assert_array_equal(mask, (T > 20.0) & (T < 80.0))

    def test_every_row_at_a_kept_temperature_is_kept_in_input_order(self):
        """Repeated temperatures inside the run keep all their rows, and the
        mask follows the input's row order."""
        T, E_stor, E_loss = _floor_sweep(
            np.where(np.isin(np.arange(0.0, 101.0, 5.0), [20.0, 80.0]),
                     self.LOW, self.HIGH))
        repeat = np.isin(T, [50.0, 75.0])
        T = np.concatenate([T, T[repeat]])
        E_stor = np.concatenate([E_stor, 1.1 * E_stor[repeat]])
        E_loss = np.concatenate([E_loss, 1.1 * E_loss[repeat]])
        perm = np.random.default_rng(11).permutation(len(T))
        T, E_stor, E_loss = T[perm], E_stor[perm], E_loss[perm]
        mask = booij_thoone_window(T, E_stor, E_loss, 50.0)
        np.testing.assert_array_equal(mask, (T > 20.0) & (T < 80.0))

    def test_repeated_temperature_is_judged_on_its_mean_loss_angle(self):
        """Rows at one temperature, one under the floor and one over, stay in
        the run when the tangent of their mean loss angle clears it."""
        T, E_stor, E_loss = _floor_sweep(
            np.where(np.isin(np.arange(0.0, 101.0, 5.0), [20.0, 80.0]),
                     self.LOW, self.HIGH))
        k = int(np.flatnonzero(T == 60.0)[0])
        low_stor, low_loss = _moduli([9.0], [0.4 * BT_MIN_TAN_DELTA])
        high_stor, high_loss = _moduli([9.0], [1.7 * BT_MIN_TAN_DELTA])
        E_stor[k], E_loss[k] = low_stor[0], low_loss[0]
        T = np.append(T, 60.0)
        E_stor = np.append(E_stor, high_stor)
        E_loss = np.append(E_loss, high_loss)
        mask = booij_thoone_window(T, E_stor, E_loss, 50.0)
        np.testing.assert_array_equal(mask, (T > 20.0) & (T < 80.0))

    def test_all_false_when_tan_delta_at_the_reference_is_under_floor(self):
        """If the temperature nearest T_ref is itself under the floor, no row
        is kept."""
        T, E_stor, E_loss = _floor_sweep(
            np.where(np.arange(0.0, 101.0, 5.0) == 50.0, self.LOW, self.HIGH))
        mask = booij_thoone_window(T, E_stor, E_loss, 51.0)
        self.assertEqual(mask.dtype, bool)
        self.assertFalse(np.any(mask))
        self.assertEqual(len(mask), len(T))

    def test_tie_for_nearest_temperature_starts_from_the_colder(self):
        """With T_ref midway between two temperatures, the colder one is the
        start of the run."""
        grid = np.arange(0.0, 101.0, 5.0)
        T, E_stor, E_loss = _floor_sweep(
            np.where(grid == 25.0, self.LOW, self.HIGH))
        mask = booij_thoone_window(T, E_stor, E_loss, 22.5)
        np.testing.assert_array_equal(mask, T < 25.0)

        T, E_stor, E_loss = _floor_sweep(
            np.where(grid == 20.0, self.LOW, self.HIGH))
        mask = booij_thoone_window(T, E_stor, E_loss, 22.5)
        self.assertFalse(np.any(mask))

    def test_reference_outside_the_sweep_does_not_raise(self):
        """T_ref beyond either end of the sweep still gives a boolean mask,
        one entry per row."""
        T, E_stor, E_loss = _floor_sweep(np.full(21, self.HIGH))
        for T_ref in (-40.0, 140.0):
            with self.subTest(T_ref=T_ref):
                mask = booij_thoone_window(T, E_stor, E_loss, T_ref)
                self.assertEqual(mask.dtype, bool)
                self.assertEqual(mask.shape, T.shape)


if __name__ == '__main__':
    unittest.main()
