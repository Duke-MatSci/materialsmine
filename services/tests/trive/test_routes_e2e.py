"""
End-to-end route tests: real fixture files on disk + the real optimizer, with
NO mocking of upload_init, check_file_exists, or the fit functions. These are
the slowest Tri-VE tests — they run the actual SciPy optimizer to
convergence and JSON-serialize the full response a client would receive.

They complement test_routes (which mocks everything and checks wiring) by
verifying that the optimizer converges and reconstructs the data to a
meaningful tolerance, and they guard the 'numpy not JSON serializable'
regression on the real response envelope.

Config.FILES_DIRECTORY is pointed at the checked-in files/ directory and
restored in tearDownClass.

    python -m unittest tests.trive.test_routes_e2e

WLF calibration (agilus30 20C): both C1 and C2 fitted freely from defaults.
The data spans T down to -30 °C (50 °C below T_ref=20), which previously
caused a 10**exponent overflow in the optimizer (ValueError → HTTP 400) with
the default UNIVERSAL_WLF_C2=51.6 initial guess. The pole-avoidance fix uses
an analytic log10(a_T) model so overflow can't propagate as an exception, and
enforces C2 >= c2_min throughout. a_T_ref is co-fitted here too and must be
applied when reconstructing: this file IS referenced to 20 °C, but the offset
is still free (a_T_ref ≈ 2.17), because the WLF form fits the whole table
better when it is not nailed to that one point. Observed log10-RMSE ≈ 0.364,
down from 0.437 when the curve was anchored (threshold: 0.45).

Hybrid calibration (VeroCyan 80C): all three parameters (C1, C2, Ea) fitted
freely from defaults; a_T_ref (the vertical reference offset) is co-fitted and
must be applied when reconstructing (the VeroCyan data is not referenced to TC,
a_T_ref ≈ 9.07). Observed log10-RMSE ≈ 0.704 (threshold: 1.0).
"""
import unittest
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import sys
import json
import shutil
import tempfile
import numpy as np
import pandas as pd
from unittest.mock import patch

# Append the directory above 'tests' to sys.path to find the 'app' module
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from app.trive import RELATIVE_ERROR_DEFAULT, SMOOTHNESS_DEFAULT
from app.trive.fit import smooth_prony_fit
from app.trive.prony import prony_terms_for_span
from app.trive.shift import wlf_shift, hybrid_shift
from app.trive.calibration import estimate_tg, peak_edge_warning
from app.trive.tts import tts_frequency_to_temperature_V2
from app.config import Config
from app.utils.util import upload_init

from ._paths import DYNAMFIT_DIR, TRIVE_FILES_DIR
from ._route_helpers import make_app, make_token
from ._figure_lines import (
    facet_axes, names_number, trace_x, vertical_lines,
)
from ._tc_scan import assert_search_properties


class TestFitShiftCoefficientsEndToEnd(unittest.TestCase):
    """
    E2E tests for POST /tri-ve/fit-shift/.

    Real files on disk, real optimizer — no mocking of upload_init, check_file_exists,
    or the fit functions.  Config.FILES_DIRECTORY is pointed at the checked-in
    files/ directory and restored in tearDownClass.
    """

    _orig_files_dir = None

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        Config.SECRET_KEY = 'test-secret'
        cls.app = make_app()
        cls.client = cls.app.test_client()
        cls.token = make_token()
        cls.headers = {
            'Authorization': f'Bearer {cls.token}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir

    def _post(self, body):
        return self.client.post(
            '/tri-ve/fit-shift/',
            data=json.dumps(body),
            headers=self.headers,
        )

    def test_wlf_e2e_converges_and_fit_is_accurate(self):
        """
        WLF fit on agilus30 shift data (T_ref=20 °C), BOTH C1 and C2 free.

        This is the direct regression test for the pole-avoidance fix.  Before
        the fix, the default UNIVERSAL_WLF_C2=51.6 initial guess produced a
        10**exponent overflow on data spanning T down to -30 °C, causing a
        ValueError → HTTP 400.  The fix applies an analytic log10(a_T) model
        with a C2 lower bound, so the optimizer can start from the universal
        defaults and converge.  Observed log10-RMSE ≈ 0.437 (threshold: 0.55).
        """
        body = {
            'shift_file_name': 'agilus30 (8) shift factors 20C clean.txt',
            'transform_method': 'WLF',
            'Tg': 20.0,
            # No C1 or C2 — both are freely fitted from UNIVERSAL_WLF_* defaults
        }
        resp = self._post(body)
        self.assertEqual(resp.status_code, 200)

        result = json.loads(resp.data)
        self.assertEqual(result['transform_method'], 'WLF')
        self.assertIsNone(result['Ea'])
        self.assertIsNone(result['TC'])

        C1 = result['C1']
        C2 = result['C2']
        # Co-fitted vertical offset. Free even though this file is referenced
        # to T_ref, so it lands near 2.17 rather than exactly 1 — the fit
        # trades the anchor point for a better match across the whole table.
        a_T_ref = result['a_T_ref']
        self.assertTrue(np.isfinite(a_T_ref) and a_T_ref > 0,
                        f"Expected finite positive a_T_ref, got {a_T_ref}")
        self.assertTrue(np.isfinite(C1) and C1 > 0, f"Expected finite positive C1, got {C1}")
        self.assertTrue(np.isfinite(C2) and C2 > 0, f"Expected finite positive C2, got {C2}")

        # RMSE check: load real data and reconstruct with fitted coefficients,
        # applying the surfaced a_T_ref as a consumer would. Both-free observed
        # RMSE ≈ 0.364; threshold 0.45 allows optimizer variance without
        # masking a regression to a grossly wrong solution.
        shift_data = upload_init('agilus30 (8) shift factors 20C clean.txt', 'shift')
        T = np.asarray(shift_data['Temperature'], dtype=float)
        a_T = np.asarray(shift_data['a_T'], dtype=float)
        reconstructed = wlf_shift(T, 20.0, C1, C2, a_T_ref)
        log_rmse = np.sqrt(np.mean((np.log10(reconstructed) - np.log10(a_T)) ** 2))
        self.assertLess(log_rmse, 0.45,
                        f"WLF log10-RMSE {log_rmse:.4f} exceeds 0.45 — fit likely diverged")

        # chi2_reduced must agree with the reconstruction above: with no Error
        # column sigma is one decade, so chi2/nu == RMSE² · n/(n − 3) — three
        # free parameters now, C1, C2 and the offset. Observed ≈ 0.155.
        chi2 = result['chi2_reduced']
        n = len(T)
        self.assertAlmostEqual(chi2, log_rmse ** 2 * n / (n - 3), places=10)

    def test_hybrid_e2e_converges_and_fit_is_accurate(self):
        """
        Hybrid Arrhenius/WLF fit on VeroCyan shift data (T_C=80 °C).

        All three parameters (C1, C2, Ea) are fitted freely from default initial
        guesses — no body-level C1/C2/Ea, so the optimizer is fully exercised.
        The route must return 200 with finite positive C1, C2, and Ea; Tg must
        be null; reconstructed shift factors must agree with the data in log10 space.
        """
        body = {
            'shift_file_name': 'VeroCyan (5) shift factors 80C clean.txt',
            'transform_method': 'hybrid',
            'TC': 80.0,
            # No C1, C2, Ea — all three are freely fitted
        }
        resp = self._post(body)
        self.assertEqual(resp.status_code, 200)

        result = json.loads(resp.data)
        self.assertEqual(result['transform_method'], 'hybrid')
        self.assertIsNone(result['Tg'])

        C1 = result['C1']
        C2 = result['C2']
        Ea = result['Ea']
        for name, val in [('C1', C1), ('C2', C2), ('Ea', Ea)]:
            self.assertTrue(np.isfinite(val) and val > 0,
                            f"Expected finite positive {name}, got {val}")

        # The route now surfaces the co-fit vertical reference offset; the VeroCyan
        # data is not referenced to TC, so a_T_ref must be finite, positive, ≠ 1.
        a_T_ref = result['a_T_ref']
        self.assertTrue(np.isfinite(a_T_ref) and a_T_ref > 0,
                        f"Expected finite positive a_T_ref, got {a_T_ref}")

        # RMSE check: observed RMSE ≈ 0.844; threshold 1.0 is meaningful without
        # being so tight that minor optimizer variance causes flakiness.
        shift_data = upload_init('VeroCyan (5) shift factors 80C clean.txt', 'shift')
        T = np.asarray(shift_data['Temperature'], dtype=float)
        a_T = np.asarray(shift_data['a_T'], dtype=float)
        # Reconstruct using the surfaced a_T_ref a consumer would apply.
        unscaled = hybrid_shift(T, 80.0, C1, C2, Ea)
        reconstructed = a_T_ref * unscaled
        log_rmse = np.sqrt(np.mean((np.log10(reconstructed) - np.log10(a_T)) ** 2))
        self.assertLess(log_rmse, 1.0,
                        f"Hybrid log10-RMSE {log_rmse:.4f} exceeds 1.0 — fit likely diverged")

        # chi2_reduced consistency, as in the WLF test but with 4 free
        # parameters (C1, C2, Ea, and the always-free a_T_ref). Observed ≈ 0.59.
        chi2 = result['chi2_reduced']
        n = len(T)
        self.assertAlmostEqual(chi2, log_rmse ** 2 * n / (n - 4), places=10)

    def test_hybrid_e2e_in_range_free_Ea_result_does_not_move(self):
        """
        VeroCyan at T_C=80 °C has its free Ea optimum well inside
        [100, 400] kJ/mol, so the Ea bounds leave the stored result alone.
        """
        resp = self._post({
            'shift_file_name': 'VeroCyan (5) shift factors 80C clean.txt',
            'transform_method': 'hybrid',
            'TC': 80.0,
        })
        self.assertEqual(resp.status_code, 200)
        result = json.loads(resp.data)
        np.testing.assert_allclose(
            [result[k] for k in ('C1', 'C2', 'Ea', 'a_T_ref', 'chi2_reduced')],
            [6.52281, 17.67855, 268.37107, 9.06991, 0.58959],
            rtol=1e-4,
        )

    def test_hybrid_e2e_out_of_range_Ea_in_body_is_held_exactly(self):
        """An Ea in the body is fixed, not optimized, so the bounds pass it."""
        resp = self._post({
            'shift_file_name': 'VeroCyan (5) shift factors 80C clean.txt',
            'transform_method': 'hybrid',
            'TC': 80.0,
            'Ea': 80.0,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(json.loads(resp.data)['Ea'], 80.0)

    def _real_table(self, file_name):
        shift_data = upload_init(file_name, 'shift')
        return (np.asarray(shift_data['Temperature'], dtype=float),
                np.asarray(shift_data['a_T'], dtype=float))

    def _post_without_tc(self, file_name, **body):
        return self._post({
            'shift_file_name': file_name,
            'transform_method': 'hybrid',
            **body,
        })

    @staticmethod
    def _searched(result):
        return tuple(result[k] for k in (
            'TC', 'C1', 'C2', 'Ea', 'a_T_ref', 'chi2_reduced'))

    def _write_table(self, name, rows):
        path = os.path.join(TRIVE_FILES_DIR, name)
        np.savetxt(path, rows, delimiter='\t')
        self.addCleanup(os.remove, path)

    def test_hybrid_e2e_without_tc_searches_the_real_tables(self):
        """
        Hybrid with no TC on either real table answers with a chosen TC: no
        exact value is pinned, since chi-squared against Tc on real data is
        not known to have a single minimum, only that the choice lies between
        the best candidate's grid neighbours and scores no worse than it.
        """
        for name in ('VeroCyan (5) shift factors 80C clean.txt',
                     'agilus30 (8) shift factors 20C clean.txt'):
            with self.subTest(file=name):
                resp = self._post_without_tc(name)
                self.assertEqual(resp.status_code, 200)
                result = json.loads(resp.data)
                self.assertEqual(set(result), {
                    'transform_method', 'Tg', 'C1', 'C2', 'Ea', 'TC',
                    'a_T_ref', 'chi2_reduced'})
                self.assertEqual(result['transform_method'], 'hybrid')
                self.assertIsNone(result['Tg'])
                T, a_T = self._real_table(name)
                assert_search_properties(self, T, a_T, self._searched(result))

    def test_hybrid_e2e_without_tc_holds_values_in_the_body(self):
        """A value in the body is held through the search, an Ea outside the
        free-Ea range included, and takes a free parameter off chi2_reduced."""
        name = 'agilus30 (8) shift factors 20C clean.txt'
        T, a_T = self._real_table(name)
        for body, hold in (
                ({'Ea': 60.0}, {'Ea': 60.0, 'fix_Ea': True}),
                ({'C1': 14.0, 'C2': 45.0},
                 {'C1': 14.0, 'C2': 45.0, 'fix_C1': True, 'fix_C2': True})):
            with self.subTest(body=body):
                resp = self._post_without_tc(name, **body)
                self.assertEqual(resp.status_code, 200)
                assert_search_properties(
                    self, T, a_T, self._searched(json.loads(resp.data)), **hold)

    def test_hybrid_e2e_without_tc_refines_away_from_the_second_best(self):
        """A noiseless true Tc of 27.3 sits below the best temperature, 28,
        whose second best, 30, is above it: the answer is the true Tc."""
        name = '_tmp_shift_tc_below_best.txt'
        T = np.array([-20.0, -10.0, 0.0, 15.0, 28.0, 30.0, 40.0, 50.0, 60.0,
                      70.0, 80.0, 90.0])
        a_T = hybrid_shift(T, 27.3, 14.0, 45.0, 120.0)
        self._write_table(name, np.column_stack((T, a_T)))
        resp = self._post_without_tc(name)
        self.assertEqual(resp.status_code, 200)
        result = json.loads(resp.data)
        self.assertAlmostEqual(result['TC'], 27.3, delta=0.1)
        assert_search_properties(self, T, a_T, self._searched(result))

    def test_hybrid_e2e_without_tc_on_four_rows_fits_at_the_only_candidate(self):
        name = '_tmp_shift_four_rows.txt'
        self._write_table(name, [[0.0, 3.0], [10.0, 2.0], [20.0, 1.0],
                                 [30.0, 0.5]])
        resp = self._post_without_tc(name)
        self.assertEqual(resp.status_code, 200)
        result = json.loads(resp.data)
        self.assertEqual(result['TC'], 10.0)
        self.assertIsNone(result['chi2_reduced'])

    def test_hybrid_e2e_without_tc_on_three_rows_returns_400_for_the_search(self):
        """The refusal is the search's: Tc is no longer a required input."""
        name = '_tmp_shift_three_rows.txt'
        self._write_table(name, [[0.0, 3.0], [10.0, 1.0], [20.0, 0.5]])
        resp = self._post_without_tc(name)
        self.assertEqual(resp.status_code, 400)
        message = json.loads(resp.data)['message']
        self.assertTrue(message)
        self.assertNotIn('Tc is required', message)

    def test_hybrid_e2e_without_tc_on_one_row_keeps_the_upload_400(self):
        name = '_tmp_shift_one_row.txt'
        self._write_table(name, [[0.0, 3.0]])
        self.assertEqual(self._post_without_tc(name).status_code, 400)

    def test_hybrid_e2e_without_tc_on_duplicate_temperatures_stays_500(self):
        """An assertion in the fit is not a failed candidate; tied tables stay
        the 500 they are when a TC is supplied."""
        name = '_tmp_shift_duplicate_T.txt'
        rows = [[0.0, 9.0], [0.0, 8.0], [10.0, 4.0], [20.0, 1.0],
                [30.0, 0.5], [40.0, 0.25], [50.0, 0.1]]
        self._write_table(name, rows)
        self.assertEqual(
            self._post_without_tc(name, TC=20.0).status_code, 500)
        self.assertEqual(self._post_without_tc(name).status_code, 500)

    def test_wlf_e2e_error_column_weights_fit_and_chi2(self):
        """
        A 3-column shift file (Temperature, a_T, Error) must reach the fit as
        sigma weights: scaling every Error by 2 leaves the coefficients
        untouched (uniform weights can't move the optimum) but divides
        chi2_reduced by 4. No 3-column fixture is checked in, so write
        tempfiles beside the real ones (pattern: TestExtractRouteErrorColumns).
        """
        shift_data = upload_init('agilus30 (8) shift factors 20C clean.txt', 'shift')
        T = np.asarray(shift_data['Temperature'], dtype=float)
        a_T = np.asarray(shift_data['a_T'], dtype=float)
        results = {}
        for scale in (1.0, 2.0):
            err = 0.1 * a_T * scale  # 10% (then 20%) relative error on a_T
            name = f'_tmp_shift_with_error_x{scale:g}.txt'
            path = os.path.join(TRIVE_FILES_DIR, name)
            np.savetxt(path, np.column_stack([T, a_T, err]), delimiter='\t')
            self.addCleanup(os.remove, path)
            resp = self._post({
                'shift_file_name': name,
                'transform_method': 'WLF',
                'Tg': 20.0,
            })
            self.assertEqual(resp.status_code, 200)
            results[scale] = json.loads(resp.data)
        self.assertAlmostEqual(results[1.0]['C1'], results[2.0]['C1'], places=6)
        self.assertAlmostEqual(results[1.0]['C2'], results[2.0]['C2'], places=6)
        self.assertAlmostEqual(
            results[1.0]['chi2_reduced'] / results[2.0]['chi2_reduced'],
            4.0, places=6)


class TestExtractRoute(unittest.TestCase):
    """
    Route-level tests for POST /tri-ve/extract/ (the Prony fit + charts route).

    Real files on disk + real fit, no mocking, so the full response envelope is
    JSON-serialized exactly as a client receives it. This covers what the
    pure-function TestUpdateLineChart* classes cannot: request parsing,
    validation short-circuits, and JSON serialization of the response — in
    particular the regression guard for numpy values reaching stdlib json.dumps.
    """

    _orig_files_dir = None
    _FREQ_FILE = 'agilus30 (8) master curve 20C.txt'

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        Config.SECRET_KEY = 'test-secret'
        cls.app = make_app()
        cls.client = cls.app.test_client()
        cls.token = make_token()
        cls.headers = {
            'Authorization': f'Bearer {cls.token}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir

    def _post(self, body):
        return self.client.post(
            '/tri-ve/extract/',
            data=json.dumps(body),
            headers=self.headers,
        )

    def _freq_body(self, **overrides):
        body = {'file_name': self._FREQ_FILE, 'domain': 'frequency', 'number_of_prony': 5}
        body.update(overrides)
        return body

    # ------------------------------------------------------------------
    # Happy path — full response envelope, fully JSON-serialized
    # ------------------------------------------------------------------

    def test_frequency_happy_path_returns_200(self):
        """
        Regression guard for 'Object of type ndarray is not JSON serializable':
        a real frequency-domain extract must serialize the whole response
        (upload-data + mytable contain numpy values) and return 200, not 500.
        """
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])

    def test_frequency_response_has_all_chart_and_coef_keys(self):
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        data = json.loads(resp.data)
        self.assertTrue(data['multi'])
        response = data['response']
        for key in ('complex-chart', 'complex-tand-chart', 'relaxation-chart',
                    'relaxation-spectrum-chart', 'complex-temp-chart',
                    'temp-tand-chart', 'shift-chart', 'shift-table',
                    'mytable', 'upload-data',
                    'C1', 'C2', 'Tg', 'Ea', 'TC', 'warnings'):
            self.assertIn(key, response)

    def test_max_prony_is_a_json_integer(self):
        """
        max_prony must arrive as a JSON integer: the route uses stdlib
        json.dumps, which raises on numpy scalars. No noise_prony is sent.
        """
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertIs(type(response['max_prony']), int)
        self.assertGreaterEqual(response['max_prony'], 1)
        self.assertLessEqual(response['max_prony'], 100)
        self.assertNotIn('noise_prony', response)

    def test_coarse_grid_extract_suggests_a_finer_grid(self):
        """A coarse grid's complex-modulus chart JSON carries the grid-size
        suggestion; the noise ceiling behind it stays server-side."""
        resp = self._post(self._freq_body(
            number_of_prony=6, smoothness=0.3, relative_error=0.01))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        texts = [a.get('text', '') for a in
                 response['complex-chart']['layout'].get('annotations', [])]
        self.assertTrue(any(
            t.startswith('if the error profile is accurate, the data can '
                         'support more terms; try a relaxation grid size of ')
            for t in texts), texts)
        self.assertEqual([k for k in response if 'noise' in k], [])

    def test_smoothed_extract_carries_credible_ribbons(self):
        """A smoothed fit's chart JSON carries the +-1 sigma ribbons."""
        resp = self._post(self._freq_body(number_of_prony=20, smoothness=0.3))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        for key, traces in (('complex-chart', 4), ('complex-tand-chart', 4),
                            ('relaxation-chart', 2)):
            names = [t.get('name') for t in response[key]['data']]
            self.assertEqual(names.count('±1σ credible'), traces, key)

    def test_smoothed_extract_carries_prediction_ribbons(self):
        """Prediction ribbons ride on the measured-quantity charts only."""
        resp = self._post(self._freq_body(number_of_prony=20, smoothness=0.3))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        for key, traces in (('complex-chart', 4), ('complex-tand-chart', 4),
                            ('relaxation-chart', 0),
                            ('relaxation-spectrum-chart', 0)):
            names = [t.get('name') for t in response[key]['data']]
            self.assertEqual(names.count('±1σ prediction'), traces, key)

    def test_smoothed_extract_table_carries_coefficient_bounds(self):
        """Each mytable row of a smoothed fit carries its +-1 sigma in Pa."""
        resp = self._post(self._freq_body(number_of_prony=20, smoothness=0.3))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        mytable = json.loads(resp.data)['response']['mytable']
        self.assertTrue(mytable)
        for row in mytable:
            self.assertIn('E_i_lower', row)
            self.assertIn('E_i_upper', row)
            self.assertLess(0.0, row['E_i_lower'])
            self.assertLessEqual(row['E_i_lower'], row['E_i'])
            self.assertLessEqual(row['E_i'], row['E_i_upper'])

    @staticmethod
    def _load_strict(body):
        """json.loads that fails on a bare NaN / Infinity token, which
        browsers' JSON.parse rejects. A substring search would also hit
        those letters inside base64 figure data."""
        def reject(token):
            raise AssertionError(f'non-finite {token} in the response body')
        return json.loads(body, parse_constant=reject)

    def test_extract_table_ends_with_the_plateau_row(self):
        """The equilibrium modulus is the last mytable row, i = N and
        tau_i the string 'inf'; with a smoothed fit it carries its +-1 sigma
        interval, and every row has the same keys. The body is strict
        JSON."""
        for N, smoothness, keys in (
                (5, 0.0, {'i', 'tau_i', 'E_i'}),
                (20, 0.3, {'i', 'tau_i', 'E_i', 'E_i_lower', 'E_i_upper'})):
            with self.subTest(smoothness=smoothness):
                resp = self._post(self._freq_body(number_of_prony=N,
                                                  smoothness=smoothness))
                self.assertEqual(resp.status_code, 200, resp.data[:400])
                mytable = self._load_strict(resp.data)['response']['mytable']
                plateau = [row for row in mytable if row['tau_i'] == 'inf']
                self.assertEqual(len(plateau), 1)
                self.assertIs(mytable[-1], plateau[0])
                self.assertEqual(plateau[0]['i'], N)
                self.assertGreater(plateau[0]['E_i'], 0.0)
                for row in mytable:
                    self.assertSetEqual(set(row), keys)
                if 'E_i_lower' in keys:
                    self.assertLess(0.0, plateau[0]['E_i_lower'])
                    self.assertLess(plateau[0]['E_i_lower'],
                                    plateau[0]['E_i'])
                    self.assertLess(plateau[0]['E_i'],
                                    plateau[0]['E_i_upper'])

    def test_request_above_max_prony_still_fits(self):
        """The cap is advisory: any N in the route's 1..100 range fits."""
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        max_prony = json.loads(resp.data)['response']['max_prony']
        self.assertLess(max_prony, 100)  # precondition: there is room above
        resp = self._post(self._freq_body(number_of_prony=100))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        self.assertTrue(json.loads(resp.data)['response']['mytable'])

    def test_temperature_preview_max_prony_is_null(self):
        """No transform means no master curve, so nothing to measure."""
        resp = self._post({
            'file_name': 'agilus30 (8) Temperature Ramp clean.txt',
            'domain': 'temperature', 'number_of_prony': 5,
        })
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertIn('max_prony', sorted(response))
        self.assertIsNone(response['max_prony'])

    def test_upload_data_is_array_of_row_objects(self):
        """
        upload-data must be an array of row-objects (one dict per data row),
        matching mytable's shape, the contract doc, and the frontend
        TableComponent (which derives columns from Object.keys(rows[0])) — not a
        dict of columns.
        """
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        upload = json.loads(resp.data)['response']['upload-data']
        self.assertIsInstance(upload, list)
        self.assertTrue(upload, 'expected at least one data row')
        self.assertEqual(set(upload[0]), {'Frequency', 'E Storage', 'E Loss'})
        self.assertIsInstance(upload[0]['Frequency'], (int, float))

    def test_mytable_records_have_expected_keys(self):
        # An unsmoothed fit has no covariance, so no bounds columns.
        resp = self._post(self._freq_body(smoothness=0))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        mytable = json.loads(resp.data)['response']['mytable']
        self.assertIsInstance(mytable, list)
        self.assertTrue(mytable, 'expected at least one Prony coefficient record')
        self.assertEqual(set(mytable[0]), {'i', 'tau_i', 'E_i'})

    def _mytable(self, **overrides):
        resp = self._post(self._freq_body(**overrides))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        return json.loads(resp.data)['response']['mytable']

    def test_omitted_smoothness_and_relative_error_take_the_defaults(self):
        """A body without smoothness or relative_error fits exactly as one
        that sends the frontend's defaults."""
        self.assertEqual(
            self._mytable(),
            self._mytable(smoothness=SMOOTHNESS_DEFAULT,
                          relative_error=RELATIVE_ERROR_DEFAULT),
        )

    def test_omitted_smoothness_alone_takes_the_default(self):
        """Leaving out smoothness defaults it and keeps the relative error
        that was sent."""
        self.assertEqual(
            self._mytable(relative_error=0.05),
            self._mytable(smoothness=SMOOTHNESS_DEFAULT, relative_error=0.05),
        )

    def test_omitted_relative_error_alone_takes_the_default(self):
        """Leaving out relative_error defaults it and keeps the smoothness
        that was sent."""
        # Nonzero smoothness: an unsmoothed fit ignores a uniform sigma.
        self.assertEqual(
            self._mytable(smoothness=0.1),
            self._mytable(smoothness=0.1,
                          relative_error=RELATIVE_ERROR_DEFAULT),
        )

    def test_frequency_peak_estimation_returns_400(self):
        """
        Tg/TC estimation is temperature-domain only: a master curve's tan-δ
        and E-loss peaks are frequencies, and reading one off as a °C value
        was a unit error. The client no longer offers the checkboxes for
        frequency data; the route refuses them with a units message.
        """
        resp = self._post(self._freq_body(Tg_estimate=True, TC_estimate=True))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('frequencies, not', json.loads(resp.data)['message'])

    # ------------------------------------------------------------------
    # Validation short-circuits (do not reach response serialization)
    # ------------------------------------------------------------------

    def test_missing_file_name_returns_400(self):
        resp = self._post({'domain': 'frequency'})
        self.assertEqual(resp.status_code, 400)

    def test_file_not_found_returns_404(self):
        resp = self._post(self._freq_body(file_name='does-not-exist.txt'))
        self.assertEqual(resp.status_code, 404)

    def test_number_of_prony_out_of_range_returns_400(self):
        resp = self._post(self._freq_body(number_of_prony=999))
        self.assertEqual(resp.status_code, 400)

    # ------------------------------------------------------------------
    # Frequency→temperature manual / WLF shift conversion (viz-only path)
    # ------------------------------------------------------------------

    _SHIFT_FILE = 'agilus30 (8) shift factors 20C clean.txt'

    def test_frequency_manual_with_shift_file_returns_200(self):
        resp = self._post(self._freq_body(
            transform_method='manual', shift_file_name=self._SHIFT_FILE,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertTrue(response['complex-temp-chart'])  # temp view built
        self.assertTrue(response['upload-data'])         # Prony fit still ran

    def test_frequency_manual_shift_chart_has_markers_and_table(self):
        """
        The shift figure and table must serialize through the real route:
        manual + shift file draws the Experiment markers (no model curve —
        'manual' has none) and emits one table row per shift-file point.
        """
        resp = self._post(self._freq_body(
            transform_method='manual', shift_file_name=self._SHIFT_FILE,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        names = [t.get('name') for t in response['shift-chart']['data']]
        self.assertEqual(names, ['Experiment'])
        table = response['shift-table']
        shift_rows = upload_init(self._SHIFT_FILE, 'shift')
        self.assertEqual(len(table), len(shift_rows['a_T']))
        self.assertEqual(list(table[0]), ['Temperature', 'a_T'])

    def test_frequency_wlf_with_shift_file_draws_fit_curve_and_stamp(self):
        """
        WLF + shift file + a passed-through chi2 must yield both traces and
        the misfit stamp — the full display path a client exercises after
        /fit-shift/.
        """
        resp = self._post(self._freq_body(
            transform_method='WLF', Tg=20, C1=17.44, C2=51.6,
            shift_file_name=self._SHIFT_FILE, chi2_reduced=0.25,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        names = {t.get('name') for t in response['shift-chart']['data']}
        self.assertEqual(names, {'Experiment', 'WLF fit'})
        notices = [a['text'] for a
                   in response['shift-chart']['layout'].get('annotations', [])
                   if a.get('name') == 'figure-notice']
        self.assertEqual(notices, ['misfit (χ²/ν) = 0.25 | lower is better'])

    def test_wlf_estimated_with_shift_reference_draws_markers(self):
        """
        The WLF/hybrid comparison case: shift_reference_file puts the measured
        points on the shift figure while the transform still runs from the
        model (the temp view must match the same request without the
        reference, byte for byte).
        """
        base = self._freq_body(transform_method='WLF', Tg=20, C1=17.44, C2=51.6)
        with_ref = self._post({**base, 'shift_reference_file': self._SHIFT_FILE})
        without = self._post(base)
        self.assertEqual(with_ref.status_code, 200, with_ref.data[:400])
        response = json.loads(with_ref.data)['response']
        names = {t.get('name') for t in response['shift-chart']['data']}
        self.assertEqual(names, {'Experiment', 'WLF fit'})
        self.assertEqual(
            response['complex-temp-chart'],
            json.loads(without.data)['response']['complex-temp-chart'])

    def test_frequency_no_transform_shift_chart_is_empty(self):
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertEqual(response['shift-chart'].get('data', []), [])
        self.assertEqual(response['shift-table'], [])

    def test_frequency_WLF_with_shift_params_returns_200(self):
        resp = self._post(self._freq_body(
            transform_method='WLF', Tg=20, C1=17.44, C2=51.6,
            shift_file_name=self._SHIFT_FILE,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])

    def test_frequency_manual_temp_view_differs_from_typed_wlf(self):
        manual = json.loads(self._post(self._freq_body(
            transform_method='manual', shift_file_name=self._SHIFT_FILE,
        )).data)['response']['complex-temp-chart']
        wlf = json.loads(self._post(self._freq_body(
            transform_method='WLF', Tg=20.0, C1=17.44, C2=51.6,
        )).data)['response']['complex-temp-chart']
        # A real shift file must move the temperature axis off a plain WLF
        # evaluation (i.e. the manual mapping actually reached the figure).
        self.assertNotEqual(
            json.dumps(manual, sort_keys=True), json.dumps(wlf, sort_keys=True),
        )

    # ------------------------------------------------------------------
    # Transform is opt-in: no request → no temperature figures
    # ------------------------------------------------------------------

    def _temp_chart_traces(self, body):
        resp = self._post(body)
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        return response['complex-temp-chart']['data'], response['temp-tand-chart']['data']

    def test_frequency_without_transform_method_returns_empty_temp_charts(self):
        # The bug this guards: an omitted transform_method used to default to
        # 'hybrid' server-side, so a plain frequency upload came back with
        # temperature figures built from UNIVERSAL_WLF_* at VIS_REF_TEMPERATURE_C.
        temp, tand = self._temp_chart_traces(self._freq_body())
        self.assertEqual(temp, [])
        self.assertEqual(tand, [])

    def test_frequency_transform_method_none_returns_empty_temp_charts(self):
        # 'none' is what the UI sends when the ω-T box is unchecked; it must be
        # accepted (not a 400) and must suppress the temperature figures.
        temp, tand = self._temp_chart_traces(self._freq_body(transform_method='none'))
        self.assertEqual(temp, [])
        self.assertEqual(tand, [])

    def test_frequency_without_transform_still_fits(self):
        # Suppressing the temperature view must not touch the Prony fit, which
        # runs on the frequency data directly.
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertTrue(response['mytable'])
        self.assertTrue(response['complex-chart']['data'])

    def test_frequency_hybrid_returns_200_with_temp_charts(self):
        # The inverse hybrid: a typed TC plus estimated C1/C2/Ea builds the
        # temperature view from a frequency-domain master curve.
        temp, tand = self._temp_chart_traces(self._freq_body(
            transform_method='hybrid', TC=20.0,
            C1_estimate=True, C2_estimate=True, Ea_estimate=True,
        ))
        self.assertTrue(temp)
        self.assertTrue(tand)

    def test_frequency_hybrid_without_TC_returns_400(self):
        # TC cannot be estimated from a master curve (its E″ peak is a
        # frequency); the route names the missing anchor.
        resp = self._post(self._freq_body(
            transform_method='hybrid',
            C1_estimate=True, C2_estimate=True, Ea_estimate=True,
        ))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('Tc', json.loads(resp.data)['message'])

    def test_frequency_wlf_without_Tg_returns_400(self):
        resp = self._post(self._freq_body(
            transform_method='WLF', C1_estimate=True, C2_estimate=True,
        ))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('Tg', json.loads(resp.data)['message'])

    def test_invalid_transform_method_still_returns_400(self):
        resp = self._post(self._freq_body(transform_method='nope'))
        self.assertEqual(resp.status_code, 400)


class TestExtractRouteWlfPoleDrop(unittest.TestCase):
    """
    E2E: the bundled VeroCyan ramp at Tg 78.22 with universal WLF constants
    puts its pole (26.62 C) inside the data. The extract drops the rows past
    the cold edge (54.36 C), fits the rest, warns, and marks the cutoff.
    """

    _orig_files_dir = None
    FILE = 'VeroCyan (5) Temperature Ramp clean.txt'
    TG, C1, C2 = 78.22, 17.44, 51.6
    COLD_EDGE = TG - 15.0 * C2 / (C1 + 15.0)
    N_ROWS = 122
    N_DROPPED = 68

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        Config.SECRET_KEY = 'test-secret'
        client = make_app().test_client()
        headers = {
            'Authorization': f'Bearer {make_token()}',
            'Content-Type': 'application/json',
        }
        body = {
            'file_name': cls.FILE, 'domain': 'temperature',
            'number_of_prony': 20, 'smoothness': 0.1,
            'transform_method': 'WLF',
            'Tg': cls.TG, 'C1': cls.C1, 'C2': cls.C2,
        }
        cls.resp = client.post('/tri-ve/extract/', data=json.dumps(body),
                               headers=headers)

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir

    def _response(self):
        self.assertEqual(self.resp.status_code, 200, self.resp.data[:400])
        return json.loads(self.resp.data)['response']

    def test_ramp_through_the_pole_fits_and_warns(self):
        """A 200 whose warnings carry one entry naming 68 of 122 rows, the
        cutoff and the pole Tg - C2."""
        warnings = self._response()['warnings']
        self.assertEqual(len(warnings), 1, warnings)
        text = warnings[0]
        for value in (self.N_DROPPED, self.N_ROWS, self.COLD_EDGE,
                      self.TG - self.C2):
            self.assertTrue(names_number(text, value), (value, text))

    def test_every_chart_marks_the_cutoff_on_every_facet(self):
        """Temperature and shift charts at the cold edge, frequency charts
        at 1e15 rad/s, relaxation charts at 1e-15 s."""
        response = self._response()
        expected = {
            'complex-temp-chart': (self.COLD_EDGE, dict(rtol=0, atol=1e-6)),
            'temp-tand-chart': (self.COLD_EDGE, dict(rtol=0, atol=1e-6)),
            'shift-chart': (self.COLD_EDGE, dict(rtol=0, atol=1e-6)),
            'complex-chart': (1e15, dict(rtol=1e-6)),
            'complex-tand-chart': (1e15, dict(rtol=1e-6)),
            'relaxation-chart': (1e-15, dict(rtol=1e-6)),
            'relaxation-spectrum-chart': (1e-15, dict(rtol=1e-6)),
        }
        for key, (x, tol) in expected.items():
            fig = response[key]
            lines = vertical_lines(fig)
            for axis in sorted(facet_axes(fig)):
                with self.subTest(chart=key, axis=axis):
                    got = [v for a, v in lines if a == axis]
                    self.assertEqual(len(got), 1, lines)
                    np.testing.assert_allclose(got, [x], **tol)


class TestExtractRouteGridSize(unittest.TestCase):
    """
    E2E: the response's number_of_prony is the grid size the fit ran with,
    len(tau_i). A request without number_of_prony (key absent or null) has
    the server size the grid from the fitted curve's span; one that carries
    it fits the size it was sent.
    """

    _orig_files_dir = None
    FILE = 'VeroCyan (5) Temperature Ramp clean.txt'
    WLF = {'transform_method': 'WLF', 'Tg': 78.22, 'C1': 17.44, 'C2': 51.6}

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        Config.SECRET_KEY = 'test-secret'
        cls.client = make_app().test_client()
        cls.headers = {
            'Authorization': f'Bearer {make_token()}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir

    def _post(self, body):
        """(status, response dict or None, [(N, len(tau_i), omega)] for
        each fit the request ran)."""
        fits = []

        def fit(**kwargs):
            out = smooth_prony_fit(**kwargs)
            fits.append((kwargs['N'], len(out[0]), kwargs['omega']))
            return out

        with patch('app.trive.chart.smooth_prony_fit', side_effect=fit):
            resp = self.client.post('/tri-ve/extract/',
                                    data=json.dumps(body),
                                    headers=self.headers)
        response = None
        if resp.status_code == 200:
            response = json.loads(resp.data)['response']
        return resp.status_code, response, fits

    def _temperature(self, **overrides):
        body = {'file_name': self.FILE, 'domain': 'temperature',
                'smoothness': 0.0, **self.WLF}
        body.update(overrides)
        return body

    def test_temperature_fit_without_a_size_reports_the_span_sized_grid(self):
        """A temperature fit sent no grid size fits the span-sized grid of
        the master curve and reports that size as a JSON integer."""
        for extra in ({}, {'number_of_prony': None}):
            with self.subTest(**extra):
                status, response, fits = self._post(
                    self._temperature(**extra))
                self.assertEqual(status, 200)
                self.assertEqual(len(fits), 1)
                N, n_tau, omega = fits[0]
                self.assertLess(N, 100)
                self.assertEqual(N, prony_terms_for_span(omega))
                self.assertIs(type(response['number_of_prony']), int)
                self.assertEqual(response['number_of_prony'], n_tau)
                self.assertEqual(response['number_of_prony'], N)

    def test_temperature_fit_uses_the_size_sent(self):
        """A temperature fit sent a grid size runs it, above the span-sized
        count, and reports it."""
        status, _, first = self._post(self._temperature())
        self.assertEqual(status, 200)
        sent = first[0][0] + 10
        self.assertLessEqual(sent, 100)
        status, response, fits = self._post(self._temperature(
            number_of_prony=sent))
        self.assertEqual(status, 200)
        self.assertEqual([N for N, _, _ in fits], [sent])
        self.assertEqual(response['number_of_prony'], sent)

    def test_frequency_fit_without_a_size_reports_the_span_sized_grid(self):
        """A frequency fit sent no grid size fits the span-sized grid of
        the file's own frequencies and reports that size."""
        for extra in ({}, {'number_of_prony': None}):
            with self.subTest(**extra):
                status, response, fits = self._post({
                    'file_name': 'agilus30 (8) master curve 20C.txt',
                    'domain': 'frequency', 'smoothness': 0.0, **extra,
                })
                self.assertEqual(status, 200)
                self.assertEqual(len(fits), 1)
                N, n_tau, omega = fits[0]
                self.assertNotEqual(N, 100)
                self.assertEqual(N, prony_terms_for_span(omega))
                self.assertIs(type(response['number_of_prony']), int)
                self.assertEqual(response['number_of_prony'], n_tau)
                self.assertEqual(response['number_of_prony'], N)

    def test_frequency_fit_reports_the_size_sent(self):
        status, response, fits = self._post({
            'file_name': 'agilus30 (8) master curve 20C.txt',
            'domain': 'frequency', 'number_of_prony': 5,
        })
        self.assertEqual(status, 200)
        self.assertEqual([n_tau for _, n_tau, _ in fits], [5])
        self.assertIs(type(response['number_of_prony']), int)
        self.assertEqual(response['number_of_prony'], 5)

    def test_temperature_preview_reports_null(self):
        """No transform means no fit, so there is no grid size to report."""
        for extra in ({}, {'number_of_prony': None}):
            with self.subTest(**extra):
                status, response, fits = self._post({
                    'file_name': self.FILE, 'domain': 'temperature',
                    **extra,
                })
                self.assertEqual(status, 200)
                self.assertEqual(fits, [])
                self.assertIn('number_of_prony', sorted(response))
                self.assertIsNone(response['number_of_prony'])


class TestExtractRouteErrorColumns(unittest.TestCase):
    """
    Route-level coverage for the optional error columns.

    Every fixture in TRIVE_FILES_DIR is 3-column, so this class writes its own
    4- and 5-column files into a temporary FILES_DIRECTORY.
    """

    _orig_files_dir = None
    _tmpdir = None

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        cls._tmpdir = tempfile.TemporaryDirectory()
        Config.FILES_DIRECTORY = cls._tmpdir.name
        Config.SECRET_KEY = 'test-secret'
        cls.app = make_app()
        cls.client = cls.app.test_client()
        cls.headers = {
            'Authorization': f'Bearer {make_token()}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir
        cls._tmpdir.cleanup()

    def _write(self, name, text):
        with open(os.path.join(self._tmpdir.name, name), 'w') as f:
            f.write(text)
        return name

    def _post(self, body):
        return self.client.post(
            '/tri-ve/extract/', data=json.dumps(body), headers=self.headers,
        )

    def _body(self, file_name, **overrides):
        body = {'file_name': file_name, 'domain': 'frequency', 'number_of_prony': 5}
        body.update(overrides)
        return body

    @staticmethod
    def _rows(n_cols):
        """Decade-spaced frequencies with well-conditioned moduli and errors."""
        lines = []
        for i in range(12):
            f = 10.0 ** (i - 6)
            stor, loss = 1.0e9 - i * 1.0e7, 1.0e8 - i * 1.0e6
            cols = [f, stor, loss]
            if n_cols == 4:
                cols.append(0.05 * stor)
            elif n_cols == 5:
                cols += [0.05 * stor, 0.15 * loss]
            lines.append('\t'.join(f'{c:.6e}' for c in cols))
        return '\n'.join(lines) + '\n'

    def test_zero_error_column_returns_400_with_message(self):
        # A zero divides by zero in the weighted design matrix. It must surface
        # as a ValueError -> 400, not fall through to the bare-Exception 500.
        bad = self._rows(4).split('\n')
        parts = bad[3].split('\t')
        parts[3] = '0.000000e+00'
        bad[3] = '\t'.join(parts)
        name = self._write('zero_err.tsv', '\n'.join(bad))
        resp = self._post(self._body(name))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('must be positive', json.loads(resp.data)['message'])

    def test_shared_error_column_returns_200_and_is_echoed(self):
        # Guards the contract the frontend's error-column detection relies on:
        # upload-data must echo the error keys, or the error widget silently
        # stays in Relative Error mode with no other signal.
        name = self._write('shared_err.tsv', self._rows(4))
        resp = self._post(self._body(name))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        upload = json.loads(resp.data)['response']['upload-data']
        self.assertEqual(
            set(upload[0]), {'Frequency', 'E Storage', 'E Loss', 'Error'},
        )

    def test_per_modulus_error_columns_returns_200_and_are_echoed(self):
        name = self._write('per_modulus_err.tsv', self._rows(5))
        resp = self._post(self._body(name))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        upload = json.loads(resp.data)['response']['upload-data']
        self.assertEqual(
            set(upload[0]),
            {'Frequency', 'E Storage', 'E Loss', 'E Storage Error', 'E Loss Error'},
        )

    def test_relative_error_zero_returns_400(self):
        # The other route to the same division by zero: with no error columns
        # the synthesized sigma is |E*| * relative_error.
        name = self._write('plain.tsv', self._rows(3))
        resp = self._post(self._body(name, relative_error=0))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('relative error must be positive', json.loads(resp.data)['message'])

    def test_error_scale_zero_returns_400(self):
        # Same division by zero via the columns branch, where std_scale
        # multiplies the file's own sigmas.
        name = self._write('scaled_err.tsv', self._rows(4))
        resp = self._post(self._body(name, error_scale=0))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('error scale must be positive', json.loads(resp.data)['message'])

    def test_blank_numeric_fields_return_400(self):
        # An emptied number input travels as '' (v-model.number cannot coerce
        # it). Before coercion the range guards compared str to int and the
        # TypeError surfaced as a 500; each field must be a readable 400.
        name = self._write('plain.tsv', self._rows(3))
        for field in ('smoothness', 'relative_error', 'error_scale'):
            with self.subTest(field=field):
                resp = self._post(self._body(name, **{field: ''}))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn(f'{field} must be a number', json.loads(resp.data)['message'])

    def test_null_smoothness_or_relative_error_returns_400(self):
        """An explicit null is not an omitted field: only an absent key
        takes the default, so null stays a readable 400."""
        name = self._write('plain.tsv', self._rows(3))
        for field in ('smoothness', 'relative_error'):
            with self.subTest(field=field):
                resp = self._post(self._body(name, **{field: None}))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn(f'{field} must be a number',
                              json.loads(resp.data)['message'])


class TestPeakEdgeWarning(unittest.TestCase):
    """
    Unit tests for peak_edge_warning: the edge-proximity caution attached to
    estimated Tg/TC peaks. The threshold is strict — a peak exactly margin
    degrees from the edge is trusted.
    """

    T = np.arange(0.0, 81.0, 2.0)  # 0..80 °C

    def test_interior_peak_returns_none(self):
        self.assertIsNone(peak_edge_warning(40.0, self.T, 'Tg'))

    def test_peak_near_cold_edge_warns(self):
        msg = peak_edge_warning(2.0, self.T, 'Tg')
        self.assertIsNotNone(msg)
        self.assertIn('Tg', msg)
        self.assertIn('manually', msg)

    def test_peak_near_hot_edge_warns(self):
        msg = peak_edge_warning(79.0, self.T, 'Tc')
        self.assertIsNotNone(msg)
        self.assertIn('Tc', msg)

    def test_peak_exactly_at_margin_is_trusted(self):
        self.assertIsNone(peak_edge_warning(5.0, self.T, 'Tg'))
        self.assertIsNone(peak_edge_warning(75.0, self.T, 'Tg'))

    def test_margin_is_configurable(self):
        self.assertIsNone(peak_edge_warning(2.0, self.T, 'Tg', margin=1.0))
        self.assertIsNotNone(peak_edge_warning(40.0, self.T, 'Tg', margin=45.0))


class TestExtractRouteEstimateWarnings(unittest.TestCase):
    """
    E2E: estimated Tg/TC peaks near the temperature edge must ride back in
    the response's warnings array (and interior peaks must not), through the
    real route with real files.
    """

    _orig_files_dir = None
    _tmpdir = None

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        cls._tmpdir = tempfile.TemporaryDirectory()
        Config.FILES_DIRECTORY = cls._tmpdir.name
        Config.SECRET_KEY = 'test-secret'
        cls.app = make_app()
        cls.client = cls.app.test_client()
        cls.headers = {
            'Authorization': f'Bearer {make_token()}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir
        cls._tmpdir.cleanup()

    def _post(self, body):
        return self.client.post(
            '/tri-ve/extract/', data=json.dumps(body), headers=self.headers,
        )

    def _write_ramp(self, name, bump_T):
        """
        Temperature ramp 0..80 °C in 2° steps with flat-ish moduli and a
        single loss bump at bump_T, so both the tan-δ and E-loss peaks land
        exactly there.
        """
        lines = []
        for T in range(0, 81, 2):
            stor = 1.0e9 - T * 1.0e6
            loss = 1.0e8 if T == bump_T else 1.0e7
            lines.append(f'{T:.1f}\t{stor:.6e}\t{loss:.6e}')
        with open(os.path.join(self._tmpdir.name, name), 'w') as f:
            f.write('\n'.join(lines) + '\n')
        return name

    def _temp_body(self, file_name, **overrides):
        body = {
            'file_name': file_name, 'domain': 'temperature',
            'number_of_prony': 5,
        }
        body.update(overrides)
        return body

    def test_edge_peak_estimates_warn(self):
        # Peak at 2 °C — within 5° of the cold edge. WLF with estimated Tg
        # still transforms fine (the pole Tg - C2 sits below the data), so the
        # request succeeds AND warns.
        name = self._write_ramp('edge_bump.tsv', 2)
        resp = self._post(self._temp_body(
            name, transform_method='WLF',
            Tg_estimate=True, C1_estimate=True, C2_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        warnings = json.loads(resp.data)['response']['warnings']
        self.assertEqual(len(warnings), 1)
        self.assertIn('Tg', warnings[0])

    def test_edge_estimate_warning_precedes_the_wlf_drop_warning(self):
        # Peak at 78 C: the estimated Tg warns, and with universal C1/C2 the
        # cold edge sits at 54.1 C, so rows 0..54 (28 of 41) are dropped.
        name = self._write_ramp('hot_edge_wlf.tsv', 78)
        resp = self._post(self._temp_body(
            name, transform_method='WLF',
            Tg_estimate=True, C1_estimate=True, C2_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        warnings = json.loads(resp.data)['response']['warnings']
        self.assertEqual(len(warnings), 2, warnings)
        self.assertTrue(warnings[0].startswith('Estimated Tg'), warnings)
        self.assertTrue(names_number(warnings[1], 28), warnings)
        self.assertTrue(names_number(warnings[1], 41), warnings)

    def test_both_estimates_near_edge_warn_twice(self):
        # Peak at 78 °C — within 5° of the hot edge; Tg and TC both estimate
        # to it. Hybrid keeps the transform well-defined at that TC.
        name = self._write_ramp('hot_edge_bump.tsv', 78)
        resp = self._post(self._temp_body(
            name, transform_method='hybrid', Ea=200.0,
            Tg_estimate=True, TC_estimate=True,
            C1_estimate=True, C2_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        warnings = json.loads(resp.data)['response']['warnings']
        self.assertEqual(len(warnings), 2)
        self.assertIn('Tg', warnings[0])
        self.assertIn('Tc', warnings[1])

    def test_estimated_shift_params_echo_serializes(self):
        # Tg/TC filled by *_estimate are numpy scalars read out of the data
        # array; the echoed response must still JSON-serialize and carry them
        # as plain numbers (regression guard against numpy values in the
        # echoed C1/C2/Tg/Ea/TC).
        name = self._write_ramp('echo_bump.tsv', 40)
        resp = self._post(self._temp_body(
            name, transform_method='hybrid', Ea=200.0,
            Tg_estimate=True, TC_estimate=True,
            C1_estimate=True, C2_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertIsInstance(response['Tg'], (int, float))
        self.assertIsInstance(response['TC'], (int, float))

    def test_interior_peak_estimates_do_not_warn(self):
        # Peak at 40 °C — comfortably interior. Hybrid with a typed TC keeps
        # the estimated Tg out of the transform, isolating the warning logic.
        name = self._write_ramp('interior_bump.tsv', 40)
        resp = self._post(self._temp_body(
            name, transform_method='hybrid',
            TC=40.0, Ea=200.0, C1_estimate=True, C2_estimate=True,
            Tg_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        self.assertEqual(json.loads(resp.data)['response']['warnings'], [])

    def test_ea_estimate_echoes_200_even_over_a_supplied_ea(self):
        """Ea_estimate fits and echoes Ea = 200 kJ/mol, whether or not the
        body also supplies an Ea."""
        name = self._write_ramp('ea_estimate_bump.tsv', 40)
        for extra in ({}, {'Ea': 80.0}):
            with self.subTest(**extra):
                resp = self._post(self._temp_body(
                    name, transform_method='hybrid', TC=40.0,
                    C1_estimate=True, C2_estimate=True, Ea_estimate=True,
                    **extra,
                ))
                self.assertEqual(resp.status_code, 200, resp.data[:400])
                self.assertEqual(json.loads(resp.data)['response']['Ea'], 200)

    def test_peakless_sweep_estimate_returns_400(self):
        """A sweep with no tan-delta or E-loss peak cannot estimate Tg or
        Tc: the request is a 400 that says no peaks were found."""
        lines = []
        for T in range(0, 81, 2):
            lines.append(f'{T:.1f}\t{1.0e9:.6e}\t{1.0e7 + T * 1.0e5:.6e}')
        name = 'peakless_ramp.tsv'
        with open(os.path.join(self._tmpdir.name, name), 'w') as f:
            f.write('\n'.join(lines) + '\n')
        cases = {
            'Tg_estimate': dict(transform_method='WLF', Tg_estimate=True,
                                C1_estimate=True, C2_estimate=True),
            'TC_estimate': dict(transform_method='hybrid', TC_estimate=True,
                                Ea=200.0, C1_estimate=True,
                                C2_estimate=True),
        }
        for flag, overrides in cases.items():
            with self.subTest(flag=flag):
                resp = self._post(self._temp_body(name, **overrides))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn('No peaks found',
                              json.loads(resp.data)['message'])


class TestExtractRouteBooijThoone(unittest.TestCase):
    """
    E2E: transform_method 'BT' through POST /tri-ve/extract/. The bundled
    DGEBA-IPDA sweep and synthetic ramps are copied or written to a temporary
    files directory; the frequency-domain cases use the agilus30 master
    curve and its shift factors.
    """

    _orig_files_dir = None
    _tmpdir = None
    DGEBA = 'dgeba-ipd-wide-bar-1Hz_temp.tsv'
    DGEBA_TABLE = 'dgeba-ipd-wide-bar-170C_shiftfactors.tsv'
    MASTER = 'agilus30 (8) master curve 20C.txt'
    MASTER_TABLE = 'agilus30 (8) shift factors 20C clean.txt'
    EDGE = 'bt_edge_peak.tsv'
    PEAKLESS = 'bt_peakless.tsv'
    PEAKLESS_TABLE = 'bt_peakless_shift.tsv'
    # DGEBA-IPDA at its tan delta peak drops its 4 hottest of 95 rows.
    N_ROWS, N_KEPT, HOT_EDGE = 95, 91, 195.98
    TG_TYPED = 155.74

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        cls._tmpdir = tempfile.TemporaryDirectory()
        tmp = cls._tmpdir.name
        for name in (cls.DGEBA, cls.DGEBA_TABLE):
            shutil.copy(os.path.join(DYNAMFIT_DIR, name), tmp)
        for name in (cls.MASTER, cls.MASTER_TABLE):
            shutil.copy(os.path.join(TRIVE_FILES_DIR, name), tmp)
        T = np.arange(0.0, 81.0, 2.0)
        # tan delta peaks at 78 C, inside the 5 C edge margin.
        cls._write(cls.EDGE, T, 9.0 - 0.004 * T,
                   0.1 + 0.3 * np.exp(-((T - 78.0) / 4.0) ** 2))
        # tan delta only rises with T: no peak.
        cls._write(cls.PEAKLESS, T, 9.0 - 0.01 * T, 0.01 + 0.0001 * T)
        with open(os.path.join(tmp, cls.PEAKLESS_TABLE), 'w') as f:
            for T_row, log_a_T in zip(np.arange(0.0, 81.0, 10.0),
                                      np.linspace(2.0, -2.0, 9)):
                f.write(f'{T_row:.1f}\t{10.0 ** log_a_T:.6e}\n')
        Config.FILES_DIRECTORY = tmp
        Config.SECRET_KEY = 'test-secret'
        cls.client = make_app().test_client()
        cls.headers = {
            'Authorization': f'Bearer {make_token()}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir
        cls._tmpdir.cleanup()

    @classmethod
    def _write(cls, name, T, log10_modulus, tan_delta):
        delta = np.arctan(tan_delta)
        modulus = 10.0 ** log10_modulus
        with open(os.path.join(cls._tmpdir.name, name), 'w') as f:
            for row in zip(T, modulus * np.cos(delta),
                           modulus * np.sin(delta)):
                f.write('{:.1f}\t{:.6e}\t{:.6e}\n'.format(*row))

    def _post(self, file_name, **overrides):
        body = {'file_name': file_name, 'domain': 'temperature',
                'number_of_prony': 10, 'smoothness': 0.1,
                'transform_method': 'BT'}
        body.update(overrides)
        return self.client.post('/tri-ve/extract/', data=json.dumps(body),
                                headers=self.headers)

    def _ok(self, resp):
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        return json.loads(resp.data)['response']

    def _refused(self, resp):
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        return json.loads(resp.data)['message']

    def test_unknown_transform_method_message_lists_bt(self):
        """The 400 for an unknown transform method names 'BT'."""
        message = self._refused(self._post(self.DGEBA,
                                           transform_method='nope'))
        self.assertRegex(message, r'\bBT\b')

    def test_frequency_domain_bt_returns_400_pointing_to_a_shift_file(self):
        """A master curve under 'BT' is a 400 saying Booij-Thoone needs the
        temperature sweep and pointing to a shift-factor file, with or
        without one sent; V2's refusal carries the same text."""
        try:
            tts_frequency_to_temperature_V2(pd.DataFrame({
                'Frequency': [0.1, 1.0, 10.0], "E'": [100.0] * 3,
                "E''": [10.0] * 3}), 'BT')
            v2_message = None
        except Exception as exc:
            v2_message = str(exc)
        cases = {
            'bare': {},
            'shift_file_name': {'shift_file_name': self.MASTER_TABLE},
            'shift_reference_file': {
                'shift_reference_file': self.MASTER_TABLE},
        }
        for case, extra in cases.items():
            with self.subTest(case=case):
                message = self._refused(self._post(
                    self.MASTER, domain='frequency', Tg=20.0, **extra))
                self.assertIn('Thoone', message)
                self.assertIn('temperature', message.lower())
                self.assertIn('file', message.lower())
                self.assertEqual(message, v2_message)

    def test_typed_tg_is_the_reference_and_the_drop_is_reported(self):
        """A typed Tg is echoed as the reference; the warnings name the 4 of
        95 rows dropped above 195.98 C; the table is 91 two-key rows."""
        response = self._ok(self._post(self.DGEBA, Tg=self.TG_TYPED))
        self.assertEqual(response['Tg'], self.TG_TYPED)
        warnings = response['warnings']
        self.assertEqual(len(warnings), 1, warnings)
        for value in (self.N_ROWS - self.N_KEPT, self.N_ROWS,
                      self.HOT_EDGE):
            self.assertTrue(names_number(warnings[0], value),
                            (value, warnings[0]))
        table = response['shift-table']
        self.assertEqual(len(table), self.N_KEPT)
        self.assertTrue(all(list(r) == ['Temperature', 'a_T']
                            for r in table), table[:2])

    def test_blank_tg_takes_the_tan_delta_peak_as_tg_estimate_does(self):
        """Tg absent, null or '' (and Tg_estimate over a typed Tg) answer
        exactly as Tg_estimate does, the peak-edge warning included."""
        with patch.object(Config, 'FILES_DIRECTORY', self._tmpdir.name):
            upload = upload_init(self.EDGE, 'temperature')
        peak, edge_warning = estimate_tg(
            upload['Temperature'], upload['E Storage'], upload['E Loss'])
        self.assertIsNotNone(edge_warning)
        estimated = self._ok(self._post(self.EDGE, Tg_estimate=True))
        self.assertEqual(estimated['Tg'], peak)
        self.assertEqual(estimated['warnings'][0], edge_warning)
        cases = {
            'absent': {},
            'null': {'Tg': None},
            'empty': {'Tg': ''},
            'estimate over typed': {'Tg': 30.0, 'Tg_estimate': True},
        }
        for case, extra in cases.items():
            with self.subTest(case=case):
                response = self._ok(self._post(self.EDGE, **extra))
                self.assertEqual(response['Tg'], peak)
                self.assertEqual(response['warnings'],
                                 estimated['warnings'])
                self.assertEqual(response['shift-table'],
                                 estimated['shift-table'])

    def test_typed_tg_outside_the_sweep_or_where_the_loss_is_low_is_400(
            self):
        """Tg 0 (typed, not blank) and 250 lie outside DGEBA-IPDA's sweep;
        at 199.38 tan delta is below the floor. Each is a 400 saying so."""
        for Tg in (0, 250.0):
            with self.subTest(Tg=Tg):
                message = self._refused(self._post(self.DGEBA, Tg=Tg))
                self.assertIn('outside', message)
        message = self._refused(self._post(self.DGEBA, Tg=199.38))
        self.assertIn('loss', message.lower())

    def test_peakless_sweep_returns_400_about_the_missing_peak(self):
        """With no tan delta peak an estimated reference is a 400 that
        points to typing one or to a shift-factor file; a typed one is a
        400 about the peak too. Neither mentions prominence."""
        for case, extra in {'blank': {},
                            'Tg_estimate': {'Tg_estimate': True}}.items():
            with self.subTest(case=case):
                message = self._refused(self._post(self.PEAKLESS, **extra))
                self.assertIn('peak', message)
                self.assertIn('file', message.lower())
                self.assertNotIn('prominence', message)
        message = self._refused(self._post(self.PEAKLESS, Tg=40.0))
        self.assertIn('peak', message)
        self.assertNotIn('prominence', message)

    def test_wlf_and_hybrid_parameters_are_ignored(self):
        """C1, C2, Ea, TC and their estimate flags leave a 'BT' answer
        unchanged; on the edge-peak ramp TC_estimate adds no Tc warning."""
        for name, Tg in ((self.DGEBA, self.TG_TYPED), (self.EDGE, 40.0)):
            bare = self._ok(self._post(name, Tg=Tg))
            loaded = self._ok(self._post(
                name, Tg=Tg, C1=5.0, C2=10.0, Ea=50.0, TC=60.0,
                C1_estimate=True, C2_estimate=True, Ea_estimate=True,
                TC_estimate=True))
            for key in ('complex-chart', 'shift-chart', 'shift-table',
                        'mytable', 'Tg', 'warnings'):
                with self.subTest(file=name, key=key):
                    self.assertEqual(loaded[key], bare[key])

    def test_shift_reference_file_leaves_bt_on_the_default_reference(self):
        """A display-only shift-factor file does not stop BT: a blank Tg
        still takes the tan delta peak, the table is drawn beside BT's
        markers, and the records stay BT's 91 two-key rows."""
        with patch.object(Config, 'FILES_DIRECTORY', self._tmpdir.name):
            upload = upload_init(self.DGEBA, 'temperature')
        peak = estimate_tg(upload['Temperature'], upload['E Storage'],
                           upload['E Loss'])[0]
        response = self._ok(self._post(
            self.DGEBA, shift_reference_file=self.DGEBA_TABLE))
        self.assertEqual(response['Tg'], peak)
        names = [t.get('name') or '' for t in response['shift-chart']['data']]
        self.assertEqual(len([n for n in names if 'Thoone' in n]), 1, names)
        self.assertGreaterEqual(len(names), 2, names)
        table = response['shift-table']
        self.assertEqual(len(table), self.N_KEPT)
        self.assertTrue(all(list(r) == ['Temperature', 'a_T']
                            for r in table), table[:2])

    def test_shift_file_drives_bt_without_estimating_a_reference(self):
        """With shift_file_name the table drives the transform: a peakless
        sweep with no Tg is a 200 echoing Tg null, and the table's records
        are its own Temperature and a_T."""
        response = self._ok(self._post(
            self.PEAKLESS, shift_file_name=self.PEAKLESS_TABLE))
        self.assertIsNone(response['Tg'])
        with patch.object(Config, 'FILES_DIRECTORY', self._tmpdir.name):
            table = upload_init(self.PEAKLESS_TABLE, 'shift')
        records = response['shift-table']
        self.assertEqual([list(r) for r in records],
                         [['Temperature', 'a_T']] * len(table['a_T']))
        np.testing.assert_allclose([r['a_T'] for r in records],
                                   table['a_T'])


class TestExtractRouteShiftTable(unittest.TestCase):
    """
    E2E: a shift-factor file applied through POST /tri-ve/extract/ in both
    domains. The bundled PMMA sweep, table and master curve are copied, and
    synthetic files written, to a temporary files directory.
    """

    _orig_files_dir = None
    _tmpdir = None
    SWEEP = 'PMMA-R09-1Hz_temp-sweep-clean.csv'
    TABLE = 'PMMA-R09-shift-factors-148C.csv'
    MASTER = 'PMMA-R09-master-clean-148C.csv'
    COOL_SWEEP = 'table_cool_sweep.tsv'
    HOT_TABLE = 'table_200_300.tsv'
    FAR_TABLE = 'table_far_a_T.tsv'
    # PMMA: 16 of 75 sweep rows past the table's 97.53-169.35 C by more
    # than 1 C, last kept at 97.19 and 170.15 C; 5 of the master curve's
    # 45 points lie beyond its a_T range at the low-frequency end.
    N_ROWS, N_DROPPED = 75, 16
    COLD_KEPT, HOT_KEPT = 97.19, 170.15
    N_POINTS, N_LOW = 45, 5

    @classmethod
    def setUpClass(cls):
        cls._orig_files_dir = Config.FILES_DIRECTORY
        cls._tmpdir = tempfile.TemporaryDirectory()
        tmp = cls._tmpdir.name
        for name in (cls.SWEEP, cls.TABLE, cls.MASTER):
            shutil.copy(os.path.join(DYNAMFIT_DIR, name), tmp)
        with open(os.path.join(tmp, cls.COOL_SWEEP), 'w') as f:
            for T in np.arange(0.0, 81.0, 4.0):
                f.write(f'{T:.1f}\t{10.0 ** (9.0 - T / 40.0):.6e}\t'
                        f'{10.0 ** (8.0 - T / 40.0):.6e}\n')
        tables = {cls.HOT_TABLE: ((200.0, 250.0, 300.0), (1.0, 0.0, -1.0)),
                  cls.FAR_TABLE: ((10.0, 20.0), (20.0, 19.0))}
        for name, (T_rows, log_a_T) in tables.items():
            with open(os.path.join(tmp, name), 'w') as f:
                for T, log_a in zip(T_rows, log_a_T):
                    f.write(f'{T:.1f}\t{10.0 ** log_a:.6e}\n')
        Config.FILES_DIRECTORY = tmp
        Config.SECRET_KEY = 'test-secret'
        cls.client = make_app().test_client()
        cls.headers = {
            'Authorization': f'Bearer {make_token()}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def tearDownClass(cls):
        Config.FILES_DIRECTORY = cls._orig_files_dir
        cls._tmpdir.cleanup()

    def _post(self, file_name, shift_file_name, domain):
        body = {'file_name': file_name, 'domain': domain,
                'number_of_prony': 10, 'smoothness': 0.1,
                'transform_method': 'manual',
                'shift_file_name': shift_file_name}
        return self.client.post('/tri-ve/extract/', data=json.dumps(body),
                                headers=self.headers)

    def _ok(self, resp):
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        return json.loads(resp.data)['response']

    def _refused(self, resp):
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        return json.loads(resp.data)['message']

    def test_sweep_rows_past_the_table_are_warned_and_marked(self):
        """A 200 whose one warning names 16 of 75 rows, below 97.19 and
        above 170.15 C; the temperature chart marks both on every facet."""
        response = self._ok(self._post(self.SWEEP, self.TABLE,
                                       'temperature'))
        warnings = response['warnings']
        self.assertEqual(len(warnings), 1, warnings)
        for value in (self.N_DROPPED, self.N_ROWS, self.COLD_KEPT,
                      self.HOT_KEPT):
            self.assertTrue(names_number(warnings[0], value),
                            (value, warnings[0]))
        fig = response['complex-temp-chart']
        lines = vertical_lines(fig)
        for axis in sorted(facet_axes(fig)):
            with self.subTest(axis=axis):
                got = sorted(x for a, x in lines if a == axis)
                np.testing.assert_allclose(
                    got, [self.COLD_KEPT, self.HOT_KEPT], rtol=0, atol=0.01)

    def test_sweep_sharing_no_temperature_range_with_the_table_is_400(self):
        """A 0-80 C sweep against a 200-300 C table is a 400 saying the two
        share no temperature range."""
        message = self._refused(self._post(self.COOL_SWEEP, self.HOT_TABLE,
                                           'temperature'))
        self.assertIn('shift-factor file', message)
        self.assertIn('temperature range', message)

    def test_master_points_past_the_a_T_range_are_warned(self):
        """A 200 whose one warning names 5 of 45 points at the
        low-frequency end; the temperature chart holds the other 40."""
        response = self._ok(self._post(self.MASTER, self.TABLE,
                                       'frequency'))
        warnings = response['warnings']
        self.assertEqual(len(warnings), 1, warnings)
        for value in (self.N_LOW, self.N_POINTS):
            self.assertTrue(names_number(warnings[0], value),
                            (value, warnings[0]))
        self.assertIn('low', warnings[0])
        (trace,) = [t for t in response['complex-temp-chart']['data']
                    if t.get('name') == 'Experiment'
                    and (t.get('xaxis') or 'x') == 'x']
        self.assertEqual(len(trace_x(trace)), self.N_POINTS - self.N_LOW)

    def test_master_curve_wholly_past_the_a_T_range_is_400(self):
        """A table whose a_T (1e19 to 1e20) no point of the master curve
        reaches is a 400 naming another reference temperature and Hz."""
        message = self._refused(self._post(self.MASTER, self.FAR_TABLE,
                                           'frequency'))
        self.assertIn('reference', message.lower())
        self.assertIn('Hz', message)

if __name__ == '__main__':
    unittest.main()
