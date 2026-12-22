"""
End-to-end route tests: real fixture files on disk + the real optimizer, with
NO mocking of upload_init, check_file_exists, or the Prony fit. These are
the slowest Tri-VE tests — they run the actual SciPy optimizer to
convergence and JSON-serialize the full response a client would receive.

They complement test_routes (which mocks everything and checks wiring) by
verifying that the optimizer converges and reconstructs the data to a
meaningful tolerance, and they guard the 'numpy not JSON serializable'
regression on the real response envelope.

Config.FILES_DIRECTORY is pointed at the checked-in files/ directory and
restored in tearDownClass.

    python -m unittest tests.trive.test_routes_e2e
"""
import unittest
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import sys
import json
import re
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
from app.trive.calibration import estimate_tg, peak_edge_warning
from app.trive.tts import tts_frequency_to_temperature_V2
from app.config import Config
from app.utils.util import upload_init

from ._paths import DYNAMFIT_DIR, TRIVE_FILES_DIR
from ._peakless_sweep import PEAKLESS_SLOPE, peakless_sweep
from ._route_helpers import make_app, make_token
from ._figure_lines import (
    facet_axes, names_number, trace_x, trace_y, vertical_lines,
)


def assert_rows_are_the_files(case, rows, path, columns, delimiter=None):
    """rows is every line of the headerless data file at path, each a dict
    of columns in that order, ascending in the first column."""
    lines = np.loadtxt(path, delimiter=delimiter).tolist()
    case.assertEqual({tuple(row) for row in rows}, {tuple(columns)})
    first = [row[columns[0]] for row in rows]
    case.assertEqual(first, sorted(first))
    # Whole rows sorted: a repeated first column leaves its order open.
    case.assertEqual(sorted([row[c] for c in columns] for row in rows),
                     sorted(lines))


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

    def test_request_without_a_valid_token_is_refused_with_401(self):
        """An extract that would succeed is a 401 saying what is wrong with
        its authorization when it carries no token, or one signed with
        another secret."""
        forged = make_token(secret='another-secret')
        for case, auth, want in (
                ('no token', {}, 'Authorization header is missing'),
                ('another secret', {'Authorization': f'Bearer {forged}'},
                 'Invalid token')):
            with self.subTest(case=case):
                resp = self.client.post(
                    '/tri-ve/extract/', data=json.dumps(self._freq_body()),
                    headers={'Content-Type': 'application/json', **auth})
                self.assertEqual(resp.status_code, 401, resp.data[:400])
                self.assertIn(want, json.loads(resp.data)['message'])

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
                    'mytable', 'upload-data', 'Tg', 'warnings'):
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
            self.assertIn('g_i_lower', row)
            self.assertIn('g_i_upper', row)
            self.assertLess(0.0, row['g_i_lower'])
            self.assertLessEqual(row['g_i_lower'], row['g_i'])
            self.assertLessEqual(row['g_i'], row['g_i_upper'])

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
        interval, and every row has the same keys, in the order the table
        and its CSV show them. The body is strict JSON."""
        for N, smoothness, keys in (
                (5, 0.0, ['i', 'tau_i', 'g_i']),
                (20, 0.3, ['i', 'tau_i', 'g_i', 'g_i_lower', 'g_i_upper'])):
            with self.subTest(smoothness=smoothness):
                resp = self._post(self._freq_body(number_of_prony=N,
                                                  smoothness=smoothness))
                self.assertEqual(resp.status_code, 200, resp.data[:400])
                mytable = self._load_strict(resp.data)['response']['mytable']
                plateau = [row for row in mytable if row['tau_i'] == 'inf']
                self.assertEqual(len(plateau), 1)
                self.assertIs(mytable[-1], plateau[0])
                self.assertEqual(plateau[0]['i'], N)
                self.assertGreater(plateau[0]['g_i'], 0.0)
                for row in mytable:
                    self.assertEqual(list(row), keys)
                if 'g_i_lower' in keys:
                    self.assertLess(0.0, plateau[0]['g_i_lower'])
                    self.assertLess(plateau[0]['g_i_lower'],
                                    plateau[0]['g_i'])
                    self.assertLess(plateau[0]['g_i'],
                                    plateau[0]['g_i_upper'])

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
        dict of columns. The columns name the modulus G, in the file's order,
        and the rows are all of the file's, each value under its own column.
        """
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        upload = json.loads(resp.data)['response']['upload-data']
        self.assertIsInstance(upload, list)
        assert_rows_are_the_files(
            self, upload, os.path.join(TRIVE_FILES_DIR, self._FREQ_FILE),
            ['Frequency', 'G Storage', 'G Loss'])

    def test_temperature_upload_data_names_the_modulus_g(self):
        """A sweep's Uploaded Data columns read Temperature, G Storage and
        G Loss, and hold every row of the file, coldest first."""
        name = 'agilus30 (8) Temperature Ramp clean.txt'
        resp = self._post({
            'file_name': name,
            'domain': 'temperature', 'number_of_prony': 5,
        })
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        upload = json.loads(resp.data)['response']['upload-data']
        assert_rows_are_the_files(
            self, upload, os.path.join(TRIVE_FILES_DIR, name),
            ['Temperature', 'G Storage', 'G Loss'])

    def test_every_chart_key_holds_its_own_figure(self):
        """Each chart key's axes and panels are those of the figure it is
        named for: the frequency charts name the modulus G Storage and
        G Loss, and the spectrum's y axis reads Prony Coefficient, g_i (Pa)."""
        resp = self._post(self._freq_body(
            transform_method='manual', shift_file_name=self._SHIFT_FILE))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        # x axis title, y axis title, panels
        figures = {
            'complex-chart': ('Frequency (rad/s)', 'Modulus (Pa)',
                              {'G Storage', 'G Loss'}),
            'complex-tand-chart': ('Frequency (rad/s)', 'Modulus (Pa)',
                                   {'G Storage', 'tan delta'}),
            'relaxation-chart': ('Time (s)', 'Relaxation Modulus (Pa)',
                                 set()),
            'relaxation-spectrum-chart': ('Relaxation Time, 𝜏 (s)',
                                          'Prony Coefficient, gᵢ (Pa)',
                                          set()),
            'complex-temp-chart': ('Temperature (C)', 'Modulus (Pa)',
                                   {"G'", "G''"}),
            'temp-tand-chart': ('Temperature (C)', 'Modulus (Pa)',
                                {"G'", 'tan delta'}),
            'shift-chart': ('Temperature (C)', 'Shift Factor, a<sub>T</sub>',
                            set()),
        }
        for key, want in figures.items():
            with self.subTest(key=key):
                layout = response[key]['layout']
                texts = [a.get('text') or '' for a in
                         layout.get('annotations', [])]
                panels = {t[len('Modulus='):] for t in texts
                          if t.startswith('Modulus=')}
                self.assertEqual((layout['xaxis']['title']['text'],
                                  layout['yaxis']['title']['text'],
                                  panels), want)

    def test_fit_settings_adds_the_coefficients_to_the_relaxation_chart(self):
        """fit_settings true draws the table's g_i against tau_i as markers
        on the relaxation chart; false or absent draws no markers there."""
        for extra, drawn in (({}, False), ({'fit_settings': False}, False),
                             ({'fit_settings': True}, True)):
            with self.subTest(**extra):
                resp = self._post(self._freq_body(**extra))
                self.assertEqual(resp.status_code, 200, resp.data[:400])
                response = json.loads(resp.data)['response']
                markers = [t for t in response['relaxation-chart']['data']
                           if t.get('mode') == 'markers']
                self.assertEqual(len(markers), int(drawn))
                if drawn:
                    terms = [row for row in response['mytable']
                             if row['tau_i'] != 'inf']
                    self.assertEqual(len(terms), 5)
                    np.testing.assert_allclose(
                        trace_x(markers[0]), [r['tau_i'] for r in terms])
                    np.testing.assert_allclose(
                        trace_y(markers[0]), [r['g_i'] for r in terms])

    def test_mytable_records_have_expected_keys(self):
        # An unsmoothed fit has no covariance, so no bounds columns.
        resp = self._post(self._freq_body(smoothness=0))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        mytable = json.loads(resp.data)['response']['mytable']
        self.assertIsInstance(mytable, list)
        self.assertTrue(mytable, 'expected at least one Prony coefficient record')
        self.assertEqual(set(mytable[0]), {'i', 'tau_i', 'g_i'})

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
        Tg estimation is temperature-domain only: a master curve's tan-δ
        peaks are frequencies, and reading one off as a °C value was a unit
        error. The client no longer offers the checkbox for frequency data;
        the route refuses it with a units message.
        """
        resp = self._post(self._freq_body(Tg_estimate=True))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('frequencies, not', json.loads(resp.data)['message'])

    def test_frequency_tg_estimate_refusal_names_only_tg(self):
        """The frequency-domain refusal of a Tg estimate is about Tg alone:
        it names no Tc and no shift model."""
        for method in ('none', 'manual'):
            with self.subTest(transform_method=method):
                resp = self._post(self._freq_body(
                    Tg_estimate=True, transform_method=method,
                    shift_file_name=self._SHIFT_FILE))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                message = json.loads(resp.data)['message']
                self.assertIn('frequencies, not', message)
                self.assertIn('Tg', message)
                for word in ('Tc', 'WLF', 'hybrid'):
                    self.assertNotIn(word, message)

    def test_frequency_tc_estimate_alone_is_ignored(self):
        """TC_estimate is not read: on a master curve it is a 200 with the
        same response as a request without it."""
        bare = self._post(self._freq_body())
        flagged = self._post(self._freq_body(TC_estimate=True))
        self.assertEqual(flagged.status_code, 200, flagged.data[:400])
        self.assertEqual(json.loads(flagged.data)['response'],
                         json.loads(bare.data)['response'])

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
        """A grid size that is not a whole number from 1 to 100 is a 400
        giving that range. A JSON true or false is not a number."""
        for N in (-1, 0, 5.0, 101, 999, True, False):
            with self.subTest(number_of_prony=N):
                resp = self._post(self._freq_body(number_of_prony=N))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn('between 1 and 100',
                              json.loads(resp.data)['message'])

    def test_a_grid_of_one_term_is_fitted(self):
        """1 is the smallest grid size accepted: the table has one term
        above the plateau row, and the response reports that size."""
        resp = self._post(self._freq_body(number_of_prony=1))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertEqual(response['number_of_prony'], 1)
        self.assertEqual([row['tau_i'] == 'inf' for row in response['mytable']],
                         [False, True])

    # ------------------------------------------------------------------
    # Frequency→temperature shift-file conversion (viz-only path)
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
        manual + shift file draws the Experiment markers
        and emits one table row per shift-file point.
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

    def test_frequency_no_transform_shift_chart_is_empty(self):
        resp = self._post(self._freq_body())
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertEqual(response['shift-chart'].get('data', []), [])
        self.assertEqual(response['shift-table'], [])

    def test_frequency_manual_temp_view_follows_the_shift_file(self):
        """The temperature view's points sit at the temperatures the shift
        file inverts the master curve's frequencies to at sweep_frequency,
        6.2832 rad/s when it is not sent."""
        upload = upload_init(self._FREQ_FILE, 'frequency')
        master = pd.DataFrame({'Frequency': upload['Frequency'],
                               "E'": upload['E Storage'],
                               "E''": upload['E Loss']})
        for sent, omega_ref in (({}, 6.2832),
                                ({'sweep_frequency': 20.0}, 20.0)):
            with self.subTest(**sent):
                response = json.loads(self._post(self._freq_body(
                    transform_method='manual',
                    shift_file_name=self._SHIFT_FILE, **sent,
                )).data)['response']
                expected = tts_frequency_to_temperature_V2(
                    master, 'manual', omega_ref=omega_ref,
                    shiftData=upload_init(self._SHIFT_FILE, 'shift'))
                (trace,) = [t for t in response['complex-temp-chart']['data']
                            if t.get('name') == 'Experiment'
                            and (t.get('xaxis') or 'x') == 'x']
                np.testing.assert_allclose(
                    np.sort(trace_x(trace)),
                    np.sort(expected['Temperature'].to_numpy()), rtol=1e-9)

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
        # a real model server-side, so a plain frequency upload came back with
        # temperature figures it never asked for.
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

    def test_invalid_transform_method_still_returns_400(self):
        resp = self._post(self._freq_body(transform_method='nope'))
        self.assertEqual(resp.status_code, 400)

    def test_wlf_and_hybrid_return_400_offering_a_shift_factor_file(self):
        """'WLF' and 'hybrid' are refused in either domain with a 400 that
        lists 'BT', 'manual' and 'none' and says a model's a_T can be
        uploaded as a shift-factor file."""
        bodies = {
            'frequency': self._freq_body(Tg=20.0),
            'temperature': {'file_name': 'VeroCyan (5) Temperature Ramp '
                            'clean.txt', 'domain': 'temperature',
                            'number_of_prony': 5, 'Tg': 78.22},
        }
        for method in ('WLF', 'hybrid'):
            for domain, body in bodies.items():
                with self.subTest(transform_method=method, domain=domain):
                    resp = self._post({**body, 'transform_method': method,
                                       'C1': 17.44, 'C2': 51.6,
                                       'TC': 80.0, 'Ea': 200.0})
                    self.assertEqual(resp.status_code, 400,
                                     resp.data[:400])
                    message = json.loads(resp.data)['message']
                    for name in ('BT', 'manual', 'none'):
                        self.assertRegex(message, rf'\b{name}\b')
                    self.assertIn('file', message.lower())


class TestExtractRouteGridSize(unittest.TestCase):
    """
    E2E: the response's number_of_prony is the grid size the fit ran with,
    len(tau_i). A request without number_of_prony (key absent or null) has
    the server size the grid from the fitted curve's span; one that carries
    it fits the size it was sent.
    """

    _orig_files_dir = None
    FILE = 'VeroCyan (5) Temperature Ramp clean.txt'
    # Booij–Thoone referred to the ramp's tan delta peak.
    BT = {'transform_method': 'BT'}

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
                'smoothness': 0.0, **self.BT}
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


class TestExtractRoutePlateauTest(unittest.TestCase):
    """
    E2E: the response carries the fit's plateau BIC verdict,
    plateau_indistinguishable, as a JSON boolean in both domains, and no
    plateau_z; the temperature preview, which runs no fit, carries the
    verdict null.
    """

    _orig_files_dir = None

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
        """(status, response dict or None, [fit quality] for each fit the
        request ran)."""
        qualities = []

        def fit(**kwargs):
            out = smooth_prony_fit(**kwargs)
            qualities.append(out[2])
            return out

        with patch('app.trive.chart.smooth_prony_fit', side_effect=fit):
            resp = self.client.post('/tri-ve/extract/',
                                    data=json.dumps(body),
                                    headers=self.headers)
        response = None
        if resp.status_code == 200:
            response = json.loads(resp.data)['response']
        return resp.status_code, response, qualities

    def _assert_reports_the_fit(self, body):
        status, response, qualities = self._post(body)
        self.assertEqual(status, 200)
        self.assertEqual(len(qualities), 1)
        quality, = qualities
        self.assertIsNotNone(quality.plateau_indistinguishable)
        self.assertNotIn('plateau_z', sorted(response))
        self.assertIn('plateau_indistinguishable', sorted(response))
        self.assertIs(type(response['plateau_indistinguishable']), bool)
        self.assertEqual(response['plateau_indistinguishable'],
                         quality.plateau_indistinguishable)

    def test_frequency_response_carries_the_plateau_test(self):
        self._assert_reports_the_fit({
            'file_name': 'agilus30 (8) master curve 20C.txt',
            'domain': 'frequency', 'number_of_prony': 5,
        })

    def test_temperature_response_carries_the_plateau_test(self):
        self._assert_reports_the_fit({
            'file_name': 'VeroCyan (5) Temperature Ramp clean.txt',
            'domain': 'temperature', 'smoothness': 0.0,
            # Booij-Thoone referred to the ramp's tan delta peak.
            'transform_method': 'BT',
        })

    def test_temperature_preview_reports_null(self):
        """No transform means no fit, so there is no test to report."""
        status, response, qualities = self._post({
            'file_name': 'VeroCyan (5) Temperature Ramp clean.txt',
            'domain': 'temperature', 'number_of_prony': 5,
        })
        self.assertEqual(status, 200)
        self.assertEqual(qualities, [])
        self.assertNotIn('plateau_z', sorted(response))
        self.assertIn('plateau_indistinguishable', sorted(response))
        self.assertIsNone(response['plateau_indistinguishable'])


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
        assert_rows_are_the_files(
            self, upload, os.path.join(self._tmpdir.name, name),
            ['Frequency', 'G Storage', 'G Loss', 'Error'], delimiter='\t')

    def test_per_modulus_error_columns_returns_200_and_are_echoed(self):
        name = self._write('per_modulus_err.tsv', self._rows(5))
        resp = self._post(self._body(name))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        upload = json.loads(resp.data)['response']['upload-data']
        assert_rows_are_the_files(
            self, upload, os.path.join(self._tmpdir.name, name),
            ['Frequency', 'G Storage', 'G Loss', 'G Storage Error',
             'G Loss Error'], delimiter='\t')

    def _misfit(self, file_name, **settings):
        """The misfit (chi^2/nu) captioned on an unsmoothed fit."""
        resp = self._post(self._body(file_name, smoothness=0, **settings))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        layout = json.loads(resp.data)['response']['complex-chart']['layout']
        (value,) = [m for a in layout['annotations'] for m in
                    re.findall(r'^misfit \([^)]*\) = (\S+)', a['text'])]
        return float(value)

    def test_misfit_follows_the_error_setting_of_the_uploads_shape(self):
        """Ten times the relative error, or with error columns ten times the
        error scale, divides the misfit by 100. The setting for the other
        shape leaves it alone."""
        # Unsmoothed, a uniform factor on sigma cannot move the fit, so
        # chi^2 goes exactly as its inverse square.
        settings = {'relative_error': 0.02, 'error_scale': 1.0}
        for n_cols, used, unused in (
                (3, 'relative_error', 'error_scale'),
                (4, 'error_scale', 'relative_error'),
                (5, 'error_scale', 'relative_error')):
            with self.subTest(n_cols=n_cols):
                name = self._write(f'misfit_{n_cols}.tsv', self._rows(n_cols))
                base = self._misfit(name, **settings)
                self.assertGreater(base, 0.0)
                raised = {k: self._misfit(name, **{**settings, k: 10 * v})
                          for k, v in settings.items()}
                np.testing.assert_allclose(raised[used], base / 100,
                                           rtol=0.01)
                self.assertEqual(raised[unused], base)

    def test_relative_error_zero_or_negative_returns_400(self):
        # The other route to the same division by zero: with no error columns
        # the synthesized sigma is |E*| * relative_error.
        name = self._write('plain.tsv', self._rows(3))
        for value in (0, -0.01):
            with self.subTest(relative_error=value):
                resp = self._post(self._body(name, relative_error=value))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn('relative error must be positive',
                              json.loads(resp.data)['message'])

    def test_error_scale_zero_or_negative_returns_400(self):
        # Same division by zero via the columns branch, where std_scale
        # multiplies the file's own sigmas.
        name = self._write('scaled_err.tsv', self._rows(4))
        for value in (0, -1.0):
            with self.subTest(error_scale=value):
                resp = self._post(self._body(name, error_scale=value))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn('error scale must be positive',
                              json.loads(resp.data)['message'])

    def test_sweep_frequency_not_a_positive_number_returns_400(self):
        """Refused for a master curve with no transform asked for, too."""
        name = self._write('plain.tsv', self._rows(3))
        positive = 'The measurement frequency must be positive'
        number = 'frequency must be a number'
        for value, want in ((0, positive), (-6.2832, positive),
                            (float('inf'), positive),
                            (float('nan'), positive),
                            ('', number), ('1 Hz', number)):
            with self.subTest(sweep_frequency=value):
                resp = self._post(self._body(name, sweep_frequency=value))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn(want, json.loads(resp.data)['message'])

    def test_negative_smoothness_returns_400(self):
        name = self._write('plain.tsv', self._rows(3))
        resp = self._post(self._body(name, smoothness=-0.1))
        self.assertEqual(resp.status_code, 400, resp.data[:400])
        self.assertIn('smoothness must be non-negative',
                      json.loads(resp.data)['message'])

    def test_fit_settings_that_is_not_a_boolean_returns_400(self):
        name = self._write('plain.tsv', self._rows(3))
        for value in ('x', None):
            with self.subTest(fit_settings=value):
                resp = self._post(self._body(name, fit_settings=value))
                self.assertEqual(resp.status_code, 400, resp.data[:400])
                self.assertIn('fit settings must be either True or False',
                              json.loads(resp.data)['message'])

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
    an estimated peak such as Tg. The threshold is strict — a peak exactly margin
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
    E2E: an estimated Tg peak near the temperature edge must ride back in
    the response's warnings array (and an interior peak must not), through
    the real route with real files.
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
        # Peak at 2 °C — within 5° of the cold edge. Without a transform the
        # request still estimates Tg, so it succeeds AND warns.
        name = self._write_ramp('edge_bump.tsv', 2)
        resp = self._post(self._temp_body(
            name, transform_method='none', Tg_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        warnings = json.loads(resp.data)['response']['warnings']
        self.assertEqual(len(warnings), 1)
        self.assertIn('Tg', warnings[0])

    def test_edge_estimate_warning_precedes_the_drop_warning(self):
        # Peak at 78 C: the estimated Tg warns, and a shift file covering
        # 30-80 C drops rows 0..28 (15 of 41).
        name = self._write_ramp('hot_edge_table.tsv', 78)
        table = 'hot_edge_table_shift.tsv'
        with open(os.path.join(self._tmpdir.name, table), 'w') as f:
            for T_row, log_a_T in zip(np.arange(30.0, 81.0, 10.0),
                                      np.linspace(2.0, -2.0, 6)):
                f.write(f'{T_row:.1f}\t{10.0 ** log_a_T:.6e}\n')
        resp = self._post(self._temp_body(
            name, transform_method='manual', shift_file_name=table,
            Tg_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        warnings = json.loads(resp.data)['response']['warnings']
        self.assertEqual(len(warnings), 2, warnings)
        self.assertTrue(warnings[0].startswith('Estimated Tg'), warnings)
        self.assertTrue(names_number(warnings[1], 15), warnings)
        self.assertTrue(names_number(warnings[1], 41), warnings)

    def test_estimated_tg_echo_serializes(self):
        # Tg filled by Tg_estimate is a numpy scalar read out of the data
        # array; the echoed response must still JSON-serialize and carry it
        # as a plain number (regression guard against numpy values in the
        # echoed Tg).
        name = self._write_ramp('echo_bump.tsv', 40)
        resp = self._post(self._temp_body(
            name, transform_method='none', Tg_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        response = json.loads(resp.data)['response']
        self.assertIsInstance(response['Tg'], (int, float))
        self.assertEqual(response['Tg'], 40.0)

    def test_interior_peak_estimates_do_not_warn(self):
        # Peak at 40 °C — comfortably interior.
        name = self._write_ramp('interior_bump.tsv', 40)
        resp = self._post(self._temp_body(
            name, transform_method='none', Tg_estimate=True,
        ))
        self.assertEqual(resp.status_code, 200, resp.data[:400])
        self.assertEqual(json.loads(resp.data)['response']['warnings'], [])

    def test_peakless_sweep_estimate_returns_400(self):
        """A sweep with no tan-delta peak cannot estimate Tg: the request is
        a 400 that says no peaks were found, with or without a transform."""
        lines = []
        for T in range(0, 81, 2):
            lines.append(f'{T:.1f}\t{1.0e9:.6e}\t{1.0e7 + T * 1.0e5:.6e}')
        name = 'peakless_ramp.tsv'
        with open(os.path.join(self._tmpdir.name, name), 'w') as f:
            f.write('\n'.join(lines) + '\n')
        for method in ('none', 'manual'):
            with self.subTest(transform_method=method):
                resp = self._post(self._temp_body(
                    name, transform_method=method, Tg_estimate=True))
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
    DGEBA = 'dgeba-ipda-wide-bar-1Hz_temp.tsv'
    DGEBA_TABLE = 'dgeba-ipda-wide-bar-170C_shiftfactors.tsv'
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
        cls._write(cls.PEAKLESS, T, *peakless_sweep(T))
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
        at 199.38 tan delta is below the floor. Each is a 400 saying so,
        naming the temperature in °C."""
        for Tg in (0, 250.0):
            with self.subTest(Tg=Tg):
                message = self._refused(self._post(self.DGEBA, Tg=Tg))
                self.assertIn('outside', message)
                self.assertIn(f'{Tg:g} °C', message)
        message = self._refused(self._post(self.DGEBA, Tg=199.38))
        self.assertIn('loss', message.lower())
        self.assertIn('199.38 °C', message)

    def test_peakless_sweep_without_a_typed_tg_returns_400(self):
        """With no tan delta peak an estimated reference is a 400 that
        points to a shift-factor file and does not mention prominence."""
        for case, extra in {'blank': {},
                            'Tg_estimate': {'Tg_estimate': True}}.items():
            with self.subTest(case=case):
                message = self._refused(self._post(self.PEAKLESS, **extra))
                self.assertIn('peak', message)
                self.assertIn('file', message.lower())
                self.assertNotIn('prominence', message)

    def test_typed_tg_shifts_a_sweep_without_a_tan_delta_peak(self):
        """With a typed Tg a sweep needs no tan delta peak: every row is
        shifted by its exact a_T, the rubber correction included."""
        response = self._ok(self._post(self.PEAKLESS, Tg=40.0))
        self.assertEqual(response['Tg'], 40.0)
        table = response['shift-table']
        T = np.arange(0.0, 81.0, 2.0)
        np.testing.assert_allclose([r['Temperature'] for r in table], T,
                                   rtol=0, atol=1e-9)
        # The file's seven digits of modulus limit the agreement.
        np.testing.assert_allclose(np.log10([r['a_T'] for r in table]),
                                   PEAKLESS_SLOPE * (T - 40.0),
                                   rtol=0, atol=1e-4)

    def test_sweep_frequency_multiplies_a_T_in_the_master_curve(self):
        """Each row's frequency is its a_T times sweep_frequency, 6.2832
        rad/s when it is not sent; a_T itself and the grid size the server
        picks do not depend on it."""
        T = np.arange(0.0, 81.0, 2.0)
        sizes = []
        for sent, frequency in (({}, 6.2832),
                                ({'sweep_frequency': 20.0}, 20.0)):
            with self.subTest(**sent):
                response = self._ok(self._post(
                    self.PEAKLESS, Tg=40.0, number_of_prony=None, **sent))
                sizes.append(response['number_of_prony'])
                a_T = np.array([r['a_T'] for r in response['shift-table']])
                np.testing.assert_allclose(np.log10(a_T),
                                           PEAKLESS_SLOPE * (T - 40.0),
                                           rtol=0, atol=1e-4)
                (trace,) = [t for t in response['complex-chart']['data']
                            if t.get('name') == 'Experiment'
                            and (t.get('xaxis') or 'x') == 'x']
                np.testing.assert_allclose(np.sort(trace_x(trace)),
                                           np.sort(frequency * a_T),
                                           rtol=1e-9)
        # Three terms for each of the 8 decades a_T spans.
        self.assertEqual(sizes, [24, 24])

    # The request fields a shift-coefficient fit once read; none is read now.
    RETIRED_FIELDS = {
        'C1': 5.0, 'C2': 10.0, 'Ea': 50.0, 'TC': 60.0,
        'C1_estimate': True, 'C2_estimate': True, 'Ea_estimate': True,
        'TC_estimate': True, 'a_T_ref': 100.0, 'chi2_reduced': 0.25,
    }

    def test_retired_shift_fields_leave_the_response_unchanged(self):
        """C1, C2, Ea, TC, their estimate flags, a_T_ref and chi2_reduced
        leave a 'BT' response exactly as it is without them; on the
        edge-peak ramp TC_estimate adds no Tc warning."""
        for name, Tg in ((self.DGEBA, self.TG_TYPED), (self.EDGE, 40.0)):
            with self.subTest(file=name):
                bare = self._ok(self._post(name, Tg=Tg))
                loaded = self._ok(self._post(name, Tg=Tg,
                                             **self.RETIRED_FIELDS))
                self.assertEqual(sorted(loaded), sorted(bare))
                for key in bare:
                    self.assertEqual(loaded[key], bare[key], key)

    def test_a_non_numeric_retired_field_is_not_read(self):
        """C1 'abc' is not parsed: the 'BT' request is the same 200 as
        without it."""
        bare = self._ok(self._post(self.DGEBA, Tg=self.TG_TYPED))
        garbage = self._ok(self._post(self.DGEBA, Tg=self.TG_TYPED,
                                      C1='abc'))
        self.assertEqual(garbage, bare)

    def test_response_carries_tg_but_no_shift_coefficients(self):
        """The response has a Tg key, typed or the tan delta peak, and no
        C1, C2, Ea or TC keys."""
        with patch.object(Config, 'FILES_DIRECTORY', self._tmpdir.name):
            upload = upload_init(self.DGEBA, 'temperature')
        peak = estimate_tg(upload['Temperature'], upload['E Storage'],
                           upload['E Loss'])[0]
        for case, extra, Tg in (('typed', {'Tg': self.TG_TYPED},
                                 self.TG_TYPED),
                                ('peak', {}, peak)):
            with self.subTest(case=case):
                response = self._ok(self._post(self.DGEBA, **extra))
                self.assertEqual(response['Tg'], Tg)
                for key in ('C1', 'C2', 'Ea', 'TC'):
                    self.assertNotIn(key, sorted(response))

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

    def test_missing_shift_reference_file_is_a_404_only_when_it_is_used(self):
        """A shift_reference_file that does not exist is a 404 naming it.
        Beside a shift_file_name the reference is not used, and the answer is
        the 200 given without it."""
        missing = 'no-such-reference.tsv'
        resp = self._post(self.EDGE, shift_reference_file=missing)
        self.assertEqual(resp.status_code, 404, resp.data[:400])
        self.assertIn(missing, json.loads(resp.data)['message'])
        table = {'shift_file_name': self.PEAKLESS_TABLE}
        self.assertEqual(
            self._ok(self._post(self.PEAKLESS, **table,
                                shift_reference_file=missing)),
            self._ok(self._post(self.PEAKLESS, **table)))

    def test_missing_shift_file_is_a_404_naming_only_the_file_sent(self):
        """A shift_file_name that does not exist is a 404 whose whole body is
        the message that this file was not found, in every transform method
        and domain that reads the file."""
        missing = 'no-such-table.tsv'
        for name, domain, method in (
                (self.EDGE, 'temperature', 'BT'),
                (self.EDGE, 'temperature', 'manual'),
                (self.EDGE, 'temperature', 'none'),
                (self.MASTER, 'frequency', 'manual'),
                (self.MASTER, 'frequency', 'none')):
            with self.subTest(domain=domain, transform_method=method):
                resp = self._post(name, domain=domain,
                                  transform_method=method,
                                  shift_file_name=missing)
                self.assertEqual(
                    (resp.status_code, json.loads(resp.data)),
                    (404, {'message': f"File '{missing}' not found"}))

    def test_non_numeric_tg_is_refused_as_the_reference_temperature(self):
        """A Tg that is not a number is a 400 calling it the reference
        temperature and quoting what was sent. A blank one is refused the
        same way where it does not stand for the tan delta peak."""
        for method, sent in (('BT', '12o'), ('manual', '12o'),
                             ('none', '12o'), ('manual', ''), ('none', '')):
            with self.subTest(transform_method=method, Tg=sent):
                message = self._refused(self._post(
                    self.EDGE, transform_method=method, Tg=sent))
                self.assertEqual(
                    message, 'The reference temperature must be a number; '
                             f"got '{sent}'")

    def test_tg_sent_as_text_is_read_as_its_number(self):
        """Tg '40' answers exactly as Tg 40 does."""
        for method in ('BT', 'manual', 'none'):
            with self.subTest(transform_method=method):
                typed = self._ok(self._post(
                    self.EDGE, transform_method=method, Tg='40'))
                self.assertEqual(typed['Tg'], 40.0)
                self.assertEqual(typed, self._ok(self._post(
                    self.EDGE, transform_method=method, Tg=40.0)))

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

    def _post(self, file_name, shift_file_name, domain, **overrides):
        body = {'file_name': file_name, 'domain': domain,
                'number_of_prony': 10, 'smoothness': 0.1,
                'transform_method': 'manual',
                'shift_file_name': shift_file_name, **overrides}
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
        low-frequency end at 1 rad/s; the temperature chart holds the other
        40."""
        response = self._ok(self._post(self.MASTER, self.TABLE,
                                       'frequency', sweep_frequency=1.0))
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
