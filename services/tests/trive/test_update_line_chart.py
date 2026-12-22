"""
`update_line_chart` — the orchestration layer that turns uploaded data into the
chart figures + coefficient table. Covers the frequency and temperature
domains, the validation / contract-assertion paths, and the std error-column
wiring into smooth_prony_fit.

Some tests load real fixture files from app/trive/files/ (via upload_init),
so this subset touches disk and is slower than the pure-math suites. It does
NOT spin up a Flask app — that's test_routes / test_routes_e2e.

    python -m unittest tests.trive.test_update_line_chart
"""
import unittest
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import sys
import base64
import json
import re
import numpy as np
import pandas as pd
from unittest.mock import patch

# Append the directory above 'tests' to sys.path to find the 'app' module
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from app.trive.prony import compute_complex, prony_basis, prony_terms_for_span
from app.trive.quality import _FitQuality
from app.trive.fit import smooth_prony_fit
from app.trive.tts import tts_temperature_to_frequency_V2
from app.trive.figures import (
    _PLOT_MAX_POINTS, _build_coef_records, _build_complex_figures,
    _build_relaxation_figures,
)
from app.trive import (
    RELATIVE_ERROR_DEFAULT, booij_thoone_log10_shift, booij_thoone_window,
    estimate_tg,
)
from app.trive.chart import update_line_chart
from app.trive.uncertainty import (
    _SIGMA_DISPLAY_CAP, complex_modulus_sigma,
    sigma_log_coefficients, spectrum_error_bars,
)
import app.trive.reduction as reduction
import app.trive.figures as figures
import plotly.graph_objects as go
from app.config import Config
from app.utils.util import upload_init

from ._figure_lines import (
    facet_axes, figure_json, names_number, notices, panel_values,
    states_count, trace_x, trace_y, vertical_lines,
)
from ._paths import DYNAMFIT_DIR, TRIVE_FILES_DIR
from ._resolution_oracle import (
    SUGGESTION, exact_probe_terms, fires, run_chart, suggestions,
)


def _shift_table():
    """A shift-factor table for tests that need a transform but not a
    particular one: log10 a_T falls from 6 at -20 C to -6 at 80 C."""
    T = np.linspace(-20.0, 80.0, 21)
    return {'Temperature': T, 'a_T': 10.0 ** np.linspace(6.0, -6.0, len(T))}


def _series_moduli(coef_records, omega):
    """(storage, loss) at omega of the Prony series a coefficient table
    states: g_eq + sum g_i (w tau_i)^2 / (1 + (w tau_i)^2) and
    sum g_i w tau_i / (1 + (w tau_i)^2)."""
    terms = [r for r in coef_records if r['tau_i'] != 'inf']
    g_eq = sum(r['g_i'] for r in coef_records if r['tau_i'] == 'inf')
    g = np.array([r['g_i'] for r in terms])
    wt = np.outer(omega, [r['tau_i'] for r in terms])
    return g_eq + (wt ** 2 / (1 + wt ** 2)) @ g, (wt / (1 + wt ** 2)) @ g


# The spectrum's y label: absolute Prony coefficients g_i, in Pa.
_SPECTRUM_LABEL = 'Prony Coefficient, gᵢ (Pa)'


def _facet_titles(fig):
    """The panel titles plotly express writes, 'Modulus=<value>'."""
    return {a.get('text') for a in
            figure_json(fig)['layout'].get('annotations', None) or []
            if (a.get('text') or '').startswith('Modulus=')}


def _hover_facets(fig):
    """The 'Modulus=<value>' line of every trace's hover text."""
    found = set()
    for t in figure_json(fig)['data']:
        m = re.search(r'Modulus=([^<]*)', t.get('hovertemplate') or '')
        if m:
            found.add('Modulus=' + m.group(1))
    return found


class TestUpdateLineChartFrequency(unittest.TestCase):
    """Characterization tests for the frequency-domain branch of update_line_chart."""

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        cls.uploadData = upload_init(
            'agilus30 (8) master curve 20C.txt', 'frequency',
        )
        cls.N = 10
        cls.result = update_line_chart(
            cls.uploadData,
            number_of_prony=cls.N,
            smoothness=0.1,
            fit_settings=True,
            domain='frequency',
        )

    def test_returns_11_tuple(self):
        self.assertEqual(len(self.result), 11)

    def test_coef_df_schema(self):
        coef_df = self.result[6]
        self.assertIsInstance(coef_df, list)
        self.assertGreater(len(coef_df), 0)
        for row in coef_df:
            self.assertLessEqual({'i', 'tau_i', 'g_i'}, set(row))
            self.assertLessEqual(set(row) - {'i', 'tau_i', 'g_i'},
                                 {'g_i_lower', 'g_i_upper'})
            self.assertNotEqual(row['g_i'], 0.0)
        # 'i' values are the original DataFrame indices, all nonnegative
        self.assertTrue(all(row['i'] >= 0 for row in coef_df))

    def test_coefficient_columns_read_i_tau_i_g_i_in_order(self):
        """The table and its CSV take their headers from the record keys,
        in order: i, tau_i, g_i, then the g_i bounds; the plateau row too."""
        for row in self.result[6]:
            self.assertEqual(
                list(row), ['i', 'tau_i', 'g_i', 'g_i_lower', 'g_i_upper'])

    def test_complex_panels_name_the_modulus_g(self):
        """The storage and loss panels read G Storage and G Loss, in their
        titles and in every trace's hover; the axis stays Modulus (Pa)."""
        fig1, fig11 = self.result[0], self.result[1]
        for fig, want in (
                (fig1, {'Modulus=G Storage', 'Modulus=G Loss'}),
                (fig11, {'Modulus=G Storage', 'Modulus=tan delta'})):
            self.assertSetEqual(_facet_titles(fig), want)
            self.assertSetEqual(_hover_facets(fig), want)
            self.assertEqual(
                figure_json(fig)['layout']['yaxis']['title']['text'],
                'Modulus (Pa)')

    def test_spectrum_axis_names_the_coefficients_g_i(self):
        """The spectrum's y axis and its dots' hover read Prony Coefficient,
        g_i (Pa); the relaxation axis keeps Relaxation Modulus (Pa)."""
        fig3 = figure_json(self.result[3])
        self.assertEqual(fig3['layout']['yaxis']['title']['text'],
                         _SPECTRUM_LABEL)
        dots = next(t for t in fig3['data']
                    if 'Term Prony' in (t.get('name') or ''))
        self.assertIn(_SPECTRUM_LABEL + '=%{y}', dots['hovertemplate'])
        fig2 = figure_json(self.result[2])
        self.assertEqual(fig2['layout']['yaxis']['title']['text'],
                         'Relaxation Modulus (Pa)')

    def test_fig1_trace_names(self):
        fig1 = self.result[0]
        names = [t.name for t in fig1.data]
        # Two facets (G Storage, G Loss) × two colors (Experiment + N-Term Prony)
        self.assertEqual(names.count('Experiment'), 2)
        self.assertEqual(sum(1 for n in names if 'Term Prony' in n), 2)

    def test_complex_panels_draw_the_uploads_moduli_and_tan_delta(self):
        """The Experiment traces are the upload's storage, its loss and
        their ratio loss / storage, each on the panel titled for it."""
        fig1, fig11 = (figure_json(f) for f in self.result[:2])
        storage = self.uploadData['E Storage']
        loss = self.uploadData['E Loss']
        for fig, panel, want in ((fig1, 'G Storage', storage),
                                 (fig1, 'G Loss', loss),
                                 (fig11, 'G Storage', storage),
                                 (fig11, 'tan delta', loss / storage)):
            with self.subTest(panel=panel):
                x, y = panel_values(fig, panel, 'Experiment')
                np.testing.assert_array_equal(x, self.uploadData['Frequency'])
                np.testing.assert_allclose(y, want, rtol=1e-12)

    def test_prony_curves_are_the_coefficient_tables_series(self):
        """The fitted curves are the storage, loss and loss / storage of the
        series the coefficient table states."""
        fig1, fig11 = (figure_json(f) for f in self.result[:2])
        for fig, panel, value in (
                (fig1, 'G Storage', lambda stor, loss: stor),
                (fig1, 'G Loss', lambda stor, loss: loss),
                (fig11, 'G Storage', lambda stor, loss: stor),
                (fig11, 'tan delta', lambda stor, loss: loss / stor)):
            with self.subTest(panel=panel):
                x, y = panel_values(fig, panel, 'Term Prony')
                want = value(*_series_moduli(self.result[6], x))
                np.testing.assert_allclose(y, want, rtol=1e-9)

    def test_frequency_axes_read_rad_per_second(self):
        """Both panels of fig1 and fig11 label the axis Frequency (rad/s)."""
        for fig in self.result[:2]:
            layout = figure_json(fig)['layout']
            self.assertEqual([layout[axis]['title']['text']
                              for axis in ('xaxis', 'xaxis2')],
                             ['Frequency (rad/s)'] * 2)

    def test_term_dots_sit_at_the_tables_tau_i_and_g_i(self):
        """The dots over the relaxation modulus and the spectrum's dots are
        the coefficient table's (tau_i, g_i), term for term."""
        terms = [r for r in self.result[6] if r['tau_i'] != 'inf']
        self.assertEqual(len(terms), self.N)
        for index, name in ((2, 'Term Basis'), (3, 'Term Prony')):
            with self.subTest(figure=index):
                (dots,) = [t for t in figure_json(self.result[index])['data']
                           if name in (t.get('name') or '')]
                np.testing.assert_allclose(
                    trace_x(dots), [r['tau_i'] for r in terms], rtol=1e-12)
                np.testing.assert_allclose(
                    trace_y(dots), [r['g_i'] for r in terms], rtol=1e-12)

    def test_fig2_trace_counts_with_fit_settings_true(self):
        # fit_settings=True → fig2 is an overlay fig (line + basis scatter).
        fig2 = self.result[2]
        self.assertEqual(
            sum(1 for t in fig2.data if t.name != '±1σ credible'), 2)
        names2 = {t.name for t in fig2.data}
        self.assertTrue(any('Basis' in n for n in names2))

    def test_fig3_is_discrete_spectrum_dot_plot(self):
        # fig3 is the discrete relaxation spectrum: the Prony coefficients as
        # a marker trace at (tau_i, E_i), plus a horizontal dashed line at the
        # long-term (equilibrium) modulus. No Alfrey-style continuous spectrum.
        # A +-1 sigma band around the long-term line is not a trace of its
        # own kind; TestUpdateLineChartCredibleBands covers it.
        fig3 = self.result[3]
        self.assertEqual(
            sum(1 for t in fig3.data if t.name != '±1σ credible'), 2)
        names3 = [t.name for t in fig3.data]
        self.assertFalse(any('Basis' in n for n in names3))
        dots = next(t for t in fig3.data if 'Term Prony' in t.name)
        self.assertEqual(dots.mode, 'markers')
        self.assertEqual(len(dots.x), self.N)
        # Every figure labels the decaying terms only — the equilibrium
        # coefficient is a separate parameter, drawn here as its own trace — so
        # this label matches the one on the E(t) figure exactly.
        curve = next(t for t in self.result[2].data if 'Term Prony' in t.name)
        decaying = int(curve.name.split('-')[0])
        self.assertEqual(dots.name, f'{decaying}-Term Prony')
        hline = next(t for t in fig3.data if t.name == 'Long-Term Modulus')
        self.assertEqual(hline.mode, 'lines')
        self.assertEqual(len(hline.y), 2)
        self.assertEqual(hline.y[0], hline.y[1])
        self.assertGreater(hline.y[0], 0)

    def test_fig11_tan_delta_ticks_sit_on_the_outside_edge(self):
        # tan delta cannot share the modulus panel's scale, so its facet keeps
        # its own tick labels; on the default left side they overlap the plot
        # to their left. fig1's facets DO share a scale, so its second axis
        # draws no labels and needs no such treatment.
        fig1, fig11 = self.result[0], self.result[1]
        self.assertTrue(fig11.layout.yaxis2.showticklabels)
        self.assertEqual(fig11.layout.yaxis2.side, 'right')
        self.assertFalse(fig1.layout.yaxis2.showticklabels)
        # Those labels land in the legend's lane — automargin reserves room for
        # the legend but not for them — so the legend clears its 1.02 default.
        self.assertGreater(fig11.layout.legend.x, 1.02)
        self.assertIsNone(fig1.layout.legend.x)

    def test_fig4_fig41_empty_without_a_transform_request(self):
        # The class fixture asks for no shift model, so the temperature axis —
        # a transform of the upload rather than the upload itself — is not
        # drawn. Previously it was synthesized from universal-WLF constants.
        fig4, fig41 = self.result[4], self.result[5]
        for fig in (fig4, fig41):
            self.assertEqual(len(fig.data), 0)

    def test_fig4_fig41_have_only_experiment_traces(self):
        # In frequency domain, fig4/fig41 visualize the shift table's
        # temperature conversion of the input — no Prony fit is overlaid there.
        result = update_line_chart(
            self.uploadData, number_of_prony=self.N, smoothness=0.1,
            fit_settings=True, domain='frequency',
            shift_model='manual', shiftData=_shift_table(),
        )
        fig4, fig41 = result[4], result[5]
        for fig in (fig4, fig41):
            names = {t.name for t in fig.data}
            self.assertEqual(names, {'Experiment'})

    def test_temperature_view_draws_each_point_at_its_table_temperature(self):
        """A point at frequency w is drawn where the table's log10 a_T,
        6 - 0.12 (T + 20), is log10 (w / 6.2832), the default measurement
        frequency: its storage under G', its loss under G'' and
        loss / storage under tan delta."""
        result = update_line_chart(
            self.uploadData, number_of_prony=self.N, smoothness=0.1,
            fit_settings=True, domain='frequency',
            shift_model='manual', shiftData=_shift_table(),
        )
        log_w = np.log10(self.uploadData['Frequency'] / 6.2832)
        inside = np.abs(log_w) <= 6.0
        T = (6.0 - log_w[inside]) / 0.12 - 20.0
        storage = self.uploadData['E Storage'][inside]
        loss = self.uploadData['E Loss'][inside]
        for index, panel, want in ((4, "G'", storage), (4, "G''", loss),
                                   (5, "G'", storage),
                                   (5, 'tan delta', loss / storage)):
            with self.subTest(figure=index, panel=panel):
                x, y = panel_values(figure_json(result[index]), panel,
                                    'Experiment')
                order = np.argsort(T)
                np.testing.assert_allclose(x, T[order], rtol=0, atol=1e-9)
                np.testing.assert_allclose(y, want[order], rtol=1e-12)

    def test_fit_settings_false_drops_fig2_basis_overlay_only(self):
        result = update_line_chart(
            self.uploadData, number_of_prony=self.N, smoothness=0.1,
            fit_settings=False, domain='frequency',
        )
        fig2, fig3 = result[2], result[3]
        self.assertEqual(
            sum(1 for t in fig2.data if t.name != '±1σ credible'), 1)
        self.assertNotIn('Basis', {t.name for t in fig2.data})
        # fig3 is the discrete-spectrum dot plot regardless of fit_settings.
        self.assertEqual(
            [t.name for t in fig3.data],
            [t.name for t in self.result[3].data],
        )


class TestUpdateLineChartFrequencyShift(unittest.TestCase):
    """
    Frequency-domain shift-factor tables that drive the temperature-axis
    visualization (fig4/fig41). Unusable inputs RAISE out of
    tts_frequency_to_temperature_V2, so a requested-but-broken transform
    blocks the response like any other input error; only an unrequested
    transform leaves the fit standing alone.
    """

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        cls.uploadData = upload_init(
            'agilus30 (8) master curve 20C.txt', 'frequency',
        )
        # Monotonic synthetic shift table; a_T decreasing through 1.0 at T = 30.
        T = np.linspace(-20.0, 80.0, 21)
        cls.shiftData = {'Temperature': T, 'a_T': 10.0 ** np.linspace(6.0, -6.0, len(T))}

    def _run(self, **kw):
        return update_line_chart(
            self.uploadData, number_of_prony=8, smoothness=0.1,
            fit_settings=True, domain='frequency', **kw,
        )

    @staticmethod
    def _fig4_temps(result):
        # fig4 is px.line(x="Temperature", facet_col='Modulus'); both facets carry
        # the same temperature axis, so dedupe to the underlying sorted set.
        fig4 = result[4]
        return np.unique(np.concatenate([np.asarray(t.x, float) for t in fig4.data]))

    def test_frequency_manual_uses_shiftData(self):
        manual = self._run(shift_model='manual', shiftData=self.shiftData)
        hotter_table = {**self.shiftData,
                        'Temperature': self.shiftData['Temperature'] + 10.0}
        hotter = self._run(shift_model='manual', shiftData=hotter_table)
        self.assertEqual(len(manual), 11)
        # The manual mapping reached fig4: moving the table's temperatures
        # 10 C hotter moves the temperature axis with it.
        np.testing.assert_allclose(self._fig4_temps(hotter),
                                   self._fig4_temps(manual) + 10.0)

    def test_frequency_manual_without_shiftData_raises(self):
        # Same contract as the temperature branch's forward transform: manual
        # without a file is a user error, not a silent degradation.
        with self.assertRaises(ValueError) as ctx:
            self._run(shift_model='manual', shiftData=None)
        self.assertIn('no shift-factor file', str(ctx.exception))

    def test_frequency_temp_view_carries_provenance_caption(self):
        # The "labeled" half of the contract: the synthesized temperature axis
        # names the shift factors that produced it.
        manual = self._run(shift_model='manual', shiftData=self.shiftData)
        needle = 'uploaded shift factors'
        for fig in (manual[4], manual[5]):
            texts = [a.text for a in fig.layout.annotations if a.text]
            self.assertTrue(any(needle in t for t in texts),
                            f'missing "{needle}" in {texts}')

    def test_frequency_none_suppresses_temp_figs_but_not_the_fit(self):
        # 'none' means the caller did not ask for a transform, so the
        # temperature axis is not drawn — but the Prony fit runs on the
        # frequency data directly and is unaffected.
        result = self._run(shift_model='none')
        self.assertEqual(len(result[4].data), 0)
        self.assertEqual(len(result[5].data), 0)
        self.assertGreater(len(result[0].data), 0)  # fig1 still built
        self.assertGreater(len(result[6]), 0)       # coef_df non-empty

    def test_frequency_unspecified_shift_model_matches_none(self):
        # The Python default (None) and the wire value ('none') mean the same
        # thing: nothing was requested.
        omitted, explicit = self._run(), self._run(shift_model='none')
        for fig_idx in (4, 5):
            self.assertEqual(len(omitted[fig_idx].data), 0)
            self.assertEqual(len(explicit[fig_idx].data), 0)

    def test_frequency_none_with_shiftData_still_builds_temp_figs(self):
        # A shift table is itself a request for a transform, so it wins over
        # a 'none' model rather than being silently discarded.
        result = self._run(shift_model='none', shiftData=self.shiftData)
        self.assertGreater(len(result[4].data), 0)
        self.assertGreater(len(result[5].data), 0)

    def test_prony_fit_unaffected_by_shift_params(self):
        """A temperature view, here one that leaves points out, changes
        nothing of the fit: same coefficients, rank limit, grid size, and
        same curves and captions on the figures that show the fit."""
        with_shift = self._run(shift_model='manual', shiftData=self.shiftData)
        without = self._run()
        self.assertLess(len(with_shift[4].data[0].x),
                        len(self.uploadData['Frequency']))
        self.assertGreater(len(without[6]), 0)
        self.assertEqual(with_shift[6], without[6])
        self.assertEqual(with_shift[9], without[9])
        self.assertEqual(with_shift.number_of_prony, without.number_of_prony)
        for index in (0, 1, 2, 3):
            with self.subTest(figure=index):
                got, want = (figure_json(r[index])
                             for r in (with_shift, without))
                self.assertEqual(got['data'], want['data'])
                self.assertEqual(notices(got), notices(want))


class TestUpdateLineChartShiftFigure(unittest.TestCase):
    """
    The shift-factor figure and table (elements 7 and 8 of the return):
    measured markers and the empty-figure conventions.
    """

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        T = np.linspace(0.0, 80.0, 30)
        cls.temp_data = {
            'Temperature': T,
            'E Storage': np.linspace(1000.0, 10.0, len(T)),
            'E Loss': np.full(len(T), 50.0),
        }
        Ts = np.linspace(0.0, 80.0, 9)
        cls.shiftData = {
            'Temperature': Ts,
            'a_T': 10.0 ** np.linspace(3.0, -3.0, len(Ts)),
        }

    def _run(self, **kw):
        return update_line_chart(
            self.temp_data, number_of_prony=8, smoothness=0.1,
            fit_settings=True, domain='temperature', **kw,
        )

    @staticmethod
    def _trace(fig, name):
        matches = [t for t in fig.data if t.name == name]
        assert len(matches) == 1, [t.name for t in fig.data]
        return matches[0]

    def test_no_transform_yields_empty_figure_and_table(self):
        # Temperature early-exit (no shift params) — nothing to draw.
        *_, shift_fig, shift_records, _, _ = self._run()
        self.assertEqual(len(shift_fig.data), 0)
        self.assertEqual(shift_records, [])

    def test_frequency_none_yields_empty_figure_and_table(self):
        freq_data = upload_init(
            'agilus30 (8) master curve 20C.txt', 'frequency')
        *_, shift_fig, shift_records, _, _ = update_line_chart(
            freq_data, number_of_prony=8, smoothness=0.1,
            fit_settings=True, domain='frequency', shift_model='none',
        )
        self.assertEqual(len(shift_fig.data), 0)
        self.assertEqual(shift_records, [])

    def test_manual_draws_markers_only(self):
        # 'manual' draws the file's Experiment markers only.
        *_, shift_fig, shift_records, _, _ = self._run(
            shift_model='manual', shiftData=self.shiftData)
        self.assertEqual([t.name for t in shift_fig.data], ['Experiment'])
        self.assertEqual(self._trace(shift_fig, 'Experiment').mode, 'markers')
        # Table rows are the uploaded table's two columns, nothing more, so
        # a downloaded table reads back as a shift-factor file.
        self.assertEqual(len(shift_records), len(self.shiftData['a_T']))
        self.assertTrue(all(list(r) == ['Temperature', 'a_T']
                            for r in shift_records), shift_records[:2])
        self.assertEqual(shift_records[0]['a_T'],
                         float(self.shiftData['a_T'][0]))

    def test_table_driven_bt_and_none_draw_the_table_with_two_columns(self):
        """With a table driving the transform, 'BT' and 'none' draw only
        the table's markers and return its Temperature and a_T as records."""
        for model in ('BT', 'none'):
            with self.subTest(shift_model=model):
                *_, shift_fig, shift_records, _, _ = self._run(
                    shift_model=model, shiftData=self.shiftData)
                self.assertEqual(len(shift_fig.data), 1,
                                 [t.name for t in shift_fig.data])
                np.testing.assert_allclose(
                    np.sort(trace_x(figure_json(shift_fig)['data'][0])),
                    self.shiftData['Temperature'])
                self.assertEqual(
                    [list(r) for r in shift_records],
                    [['Temperature', 'a_T']] * len(self.shiftData['a_T']))
                np.testing.assert_allclose(
                    [r['a_T'] for r in shift_records], self.shiftData['a_T'])

    def test_shiftdata_wins_over_shift_reference_for_markers(self):
        # When both are present the applied table is the honest marker source.
        ref = {'Temperature': np.array([10.0, 20.0]),
               'a_T': np.array([123.0, 1.0])}
        *_, shift_fig, shift_records, _, _ = self._run(
            shift_model='manual', shiftData=self.shiftData,
            shift_reference=ref)
        self.assertEqual(len(shift_records), len(self.shiftData['a_T']))

    def test_figure_and_table_survive_json_round_trip(self):
        """Written with the standard json module and read back, the figure's
        markers and the table's rows are the uploaded shift factors."""
        *_, shift_fig, shift_records, _, _ = self._run(
            shift_model='manual', shiftData=self.shiftData)
        blob = json.dumps({'shift-chart': json.loads(shift_fig.to_json()),
                           'shift-table': shift_records}, allow_nan=False)
        received = json.loads(blob)
        T, a_T = self.shiftData['Temperature'], self.shiftData['a_T']
        self.assertEqual(received['shift-table'],
                         [{'Temperature': t, 'a_T': a}
                          for t, a in zip(T.tolist(), a_T.tolist())])
        (markers,) = received['shift-chart']['data']
        np.testing.assert_array_equal(trace_x(markers), T)
        np.testing.assert_array_equal(trace_y(markers), a_T)


class TestUpdateLineChartTemperature(unittest.TestCase):
    """Characterization tests for the temperature-domain branches."""

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        # Real temperature ramp for the early-exit path.
        cls.real_temp_data = upload_init(
            'agilus30 (8) Temperature Ramp clean.txt', 'temperature',
        )
        # Synthetic temperature ramp for the shift-table path.
        T = np.linspace(0.0, 80.0, 30)
        cls.synthetic_temp_data = {
            'Temperature': T,
            'E Storage': np.linspace(1000.0, 10.0, len(T)),
            'E Loss': np.full(len(T), 50.0),
        }

    def test_early_exit_with_no_shift_params(self):
        (fig1, fig11, fig2, fig3, fig4, fig41, coef_df,
         shift_fig, shift_records, _, _) = update_line_chart(
            self.real_temp_data, number_of_prony=10, smoothness=0.1,
            fit_settings=True, domain='temperature',
        )
        for empty in (fig1, fig11, fig2, fig3):
            self.assertEqual(len(empty.data), 0)
        self.assertEqual(coef_df, [])
        self.assertGreater(len(fig4.data), 0)
        self.assertGreater(len(fig41.data), 0)
        # Same unshared-tan-delta axis as the frequency figure: outside edge,
        # with the legend moved off it.
        self.assertTrue(fig41.layout.yaxis2.showticklabels)
        self.assertEqual(fig41.layout.yaxis2.side, 'right')
        self.assertGreater(fig41.layout.legend.x, 1.02)
        self.assertFalse(fig4.layout.yaxis2.showticklabels)
        self.assertIsNone(fig4.layout.legend.x)

    def test_temperature_panels_name_the_modulus_g_prime(self):
        """The sweep's panels read G' and G'', in their titles and in every
        trace's hover; the axis stays Modulus (Pa)."""
        result = update_line_chart(
            self.real_temp_data, number_of_prony=10, smoothness=0.1,
            fit_settings=True, domain='temperature',
        )
        for fig, want in ((result[4], {"Modulus=G'", "Modulus=G''"}),
                          (result[5], {"Modulus=G'", 'Modulus=tan delta'})):
            self.assertSetEqual(_facet_titles(fig), want)
            self.assertSetEqual(_hover_facets(fig), want)
            self.assertEqual(
                figure_json(fig)['layout']['yaxis']['title']['text'],
                'Modulus (Pa)')

    def test_temperature_panels_draw_the_sweeps_moduli_and_tan_delta(self):
        """The sweep's storage is drawn under G', its loss under G'' and
        loss / storage under tan delta, each at its own temperature. The
        moduli are on log axes; tan delta is on a linear one of its own."""
        result = update_line_chart(
            self.real_temp_data, number_of_prony=10, smoothness=0.1,
            fit_settings=True, domain='temperature',
        )
        fig4, fig41 = figure_json(result[4]), figure_json(result[5])
        storage = self.real_temp_data['E Storage']
        loss = self.real_temp_data['E Loss']
        for fig, panel, want in ((fig4, "G'", storage), (fig4, "G''", loss),
                                 (fig41, "G'", storage),
                                 (fig41, 'tan delta', loss / storage)):
            with self.subTest(panel=panel):
                x, y = panel_values(fig, panel, 'Experiment')
                np.testing.assert_array_equal(
                    x, self.real_temp_data['Temperature'])
                np.testing.assert_allclose(y, want, rtol=1e-12)
        for layout, axis in ((fig4['layout'], 'yaxis'),
                             (fig4['layout'], 'yaxis2'),
                             (fig41['layout'], 'yaxis')):
            self.assertEqual(layout[axis].get('type'), 'log', axis)
        self.assertIn(fig41['layout']['yaxis2'].get('type'), (None, 'linear'))
        for axis in ('yaxis', 'yaxis2'):
            self.assertIsNone(fig41['layout'][axis].get('matches'), axis)

    def test_Tg_zero_does_not_falsely_trigger_early_exit(self):
        # Regression: a truthy check on Tg treated Tg = 0 °C as missing and
        # dropped users into the empty-figures branch. A Booij–Thoone sweep
        # with its tan delta peak at 0 °C, referred to Tg = 0.
        T = np.arange(-50.0, 51.0, 2.0)
        tan_delta = 0.2 + 0.5 * np.exp(-(T / 12.0) ** 2)
        modulus = 10.0 ** (9.0 - 0.05 * T)
        delta = np.arctan(tan_delta)
        data = {'Temperature': T,
                'E Storage': modulus * np.cos(delta),
                'E Loss': modulus * np.sin(delta)}
        result = update_line_chart(
            data, number_of_prony=8, smoothness=0.1,
            fit_settings=True, domain='temperature',
            Tg=0.0, shift_model='BT',
        )
        fig1, fig11, fig2, fig3, fig4, fig41, coef_df, _, _, _, _ = result
        for fig in (fig1, fig11, fig2, fig3, fig4, fig41):
            self.assertGreater(len(fig.data), 0)
        self.assertGreater(len(coef_df), 0)

    def test_shiftData_override_triggers_shift_path(self):
        # Even without Tg or shift_model, supplying shiftData should drive
        # the shift branch (b is true via the shiftData term). The table is
        # log10 a_T = -17.44 (T - 25) / (51.6 + T - 25).
        T = self.synthetic_temp_data['Temperature']
        a_T = 10.0 ** (-17.44 * (T - 25.0) / (51.6 + T - 25.0))
        shiftData = {'Temperature': T, 'a_T': a_T}
        result = update_line_chart(
            self.synthetic_temp_data, number_of_prony=8, smoothness=0.1,
            fit_settings=True, domain='temperature',
            shiftData=shiftData,
        )
        fig1, fig11, fig2, fig3, fig4, fig41, coef_df, _, _, _, _ = result
        for fig in (fig1, fig11, fig2, fig3, fig4, fig41):
            self.assertGreater(len(fig.data), 0)
        self.assertGreater(len(coef_df), 0)


class TestUpdateLineChartBooijThoone(unittest.TestCase):
    """
    A temperature-domain 'BT' transform shifts the sweep by its own
    Booij-Thoone a_T, referred to Tg, fits the rows booij_thoone_window
    keeps, reports any rows it drops, and draws a_T as markers at the
    sweep's kept temperatures. The sweep is measured at 1 rad/s unless a
    test says otherwise.
    """

    DGEBA = 'dgeba-ipda-wide-bar-1Hz_temp.tsv'
    VEROCYAN = 'VeroCyan-1Hz_temp.tsv'
    TABLE = 'dgeba-ipda-wide-bar-170C_shiftfactors.tsv'
    # DGEBA-IPDA at its tan delta peak keeps rows 0-90 of 95; the hottest
    # kept row sits at 195.98 C.
    N_ROWS = 95
    N_KEPT = 91
    HOT_EDGE = 195.98
    # A typed reference between the table's 155 and 160 C rows, where its
    # a_T is about 10**4.1.
    TG_TYPED = 155.74
    # fig1, fig11, fig2, fig3, fig4, fig41 and the shift figure.
    LINED = (0, 1, 2, 3, 4, 5, 7)
    _cache = {}

    @classmethod
    def setUpClass(cls):
        with patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
            cls.dgeba = upload_init(cls.DGEBA, 'temperature')
            cls.verocyan = upload_init(cls.VEROCYAN, 'temperature')
            cls.table = upload_init(cls.TABLE, 'shift')
        cls.tg_peak = cls._peak(cls.dgeba)

    @staticmethod
    def _peak(data):
        return estimate_tg(data['Temperature'], data['E Storage'],
                           data['E Loss'])[0]

    @staticmethod
    def _bt(data, Tg, sweep_frequency=1.0, **kw):
        return update_line_chart(
            data, number_of_prony=8, smoothness=0.1, fit_settings=True,
            domain='temperature', shift_model='BT', Tg=Tg,
            sweep_frequency=sweep_frequency, **kw)

    @classmethod
    def _main(cls):
        if 'main' not in cls._cache:
            cls._cache['main'] = cls._bt(cls.dgeba, cls.tg_peak)
        return cls._cache['main']

    @classmethod
    def _verocyan(cls):
        if 'verocyan' not in cls._cache:
            cls._cache['verocyan'] = cls._bt(cls.verocyan,
                                             cls._peak(cls.verocyan))
        return cls._cache['verocyan']

    @classmethod
    def _typed(cls):
        if 'typed' not in cls._cache:
            cls._cache['typed'] = cls._bt(cls.dgeba, cls.TG_TYPED)
        return cls._cache['typed']

    def test_shifted_sweep_panels_name_the_modulus_g(self):
        """A shifted sweep's master-curve panels read G Storage and G Loss,
        its temperature panels G' and G'', in titles and hovers alike."""
        result = self._main()
        for k, want in (
                (0, {'Modulus=G Storage', 'Modulus=G Loss'}),
                (1, {'Modulus=G Storage', 'Modulus=tan delta'}),
                (4, {"Modulus=G'", "Modulus=G''"}),
                (5, {"Modulus=G'", 'Modulus=tan delta'})):
            with self.subTest(figure=k):
                self.assertSetEqual(_facet_titles(result[k]), want)
                self.assertSetEqual(_hover_facets(result[k]), want)

    @staticmethod
    def _expected(data, Tg):
        """The distinct temperatures booij_thoone_window keeps, ascending,
        and booij_thoone_log10_shift's a_T at each."""
        T = np.asarray(data['Temperature'], dtype=float)
        keep = booij_thoone_window(T, data['E Storage'], data['E Loss'], Tg)
        log_a_T = booij_thoone_log10_shift(T, data['E Storage'],
                                           data['E Loss'], Tg)
        T_kept, first = np.unique(T[keep], return_index=True)
        return T_kept, 10.0 ** log_a_T[keep][first]

    def _experiment_count(self, fig):
        """Points on the first facet's Experiment trace."""
        j = figure_json(fig)
        traces = [t for t in j['data'] if t.get('name') == 'Experiment'
                  and (t.get('xaxis') or 'x') == 'x']
        self.assertEqual(len(traces), 1, [t.get('name') for t in j['data']])
        return len(trace_x(traces[0]))

    def _bt_trace(self, fig):
        """The shift figure's one Booij-Thoone trace."""
        j = figure_json(fig)
        traces = [t for t in j['data'] if 'Thoone' in (t.get('name') or '')]
        self.assertEqual(len(traces), 1,
                         [t.get('name') for t in j['data']])
        return traces[0]

    def _assert_lines(self, fig, expected, **tol):
        """One line per expected position on every facet, and no other."""
        j = figure_json(fig)
        self.assertGreater(len(j['data']), 0)
        lines = vertical_lines(j)
        for axis in sorted(facet_axes(j)):
            with self.subTest(axis=axis):
                got = sorted(x for a, x in lines if a == axis)
                self.assertEqual(len(got), len(expected), lines)
                np.testing.assert_allclose(got, sorted(expected), **tol)

    def _edge_a_T(self):
        T_kept, a_T = self._expected(self.dgeba, self.tg_peak)
        self.assertAlmostEqual(T_kept[-1], self.HOT_EDGE, places=6)
        return a_T[-1]

    def test_bt_fits_the_rows_its_window_keeps(self):
        """The master curve holds the 91 kept rows and the fit runs."""
        result = self._main()
        self.assertEqual(len(result), 11)
        self.assertEqual(self._experiment_count(result[0]), self.N_KEPT)
        self.assertGreater(len(result[6]), 0)

    def test_bt_without_a_reference_raises(self):
        """'BT' with Tg None is a ValueError, not the no-fit preview."""
        with self.assertRaises(ValueError):
            self._bt(self.dgeba, None)

    def test_drop_warning_names_rows_side_and_floor(self):
        """One warning names 4 of 95 rows, above 195.98 C, and the 0.005
        tan delta floor, with no WLF wording."""
        warnings = self._main()[10]
        self.assertEqual(len(warnings), 1, warnings)
        text = warnings[0]
        self.assertTrue(states_count(text, 4, 95), text)
        self.assertIn('above 195.98 °C', text)
        self.assertNotIn('below 195.98', text)
        self.assertIn('0.005', text)
        self.assertIn('tan', text)
        self.assertNotIn('WLF', text)
        self.assertNotIn('pole', text)

    def test_temperature_and_shift_figures_mark_the_last_kept_temperature(
            self):
        """fig4, fig41 and the shift figure carry one line at 195.98 C on
        every facet."""
        result = self._main()
        for index in (4, 5, 7):
            with self.subTest(figure=index):
                self._assert_lines(result[index], [self.HOT_EDGE],
                                   rtol=0, atol=1e-6)

    def test_frequency_figures_mark_the_kept_rows_master_frequency(self):
        """fig1/fig11 carry the line at the last kept row's a_T (source
        omega 1 with no Frequency column); fig2/fig3 at its reciprocal."""
        result = self._main()
        omega = self._edge_a_T()
        for index in (0, 1):
            with self.subTest(figure=index):
                self._assert_lines(result[index], [omega], rtol=1e-6)
        for index in (2, 3):
            with self.subTest(figure=index):
                self._assert_lines(result[index], [1.0 / omega], rtol=1e-6)

    def test_line_frequency_scales_with_a_constant_source_frequency(self):
        """With a constant Frequency column the line sits at that frequency
        times the kept row's a_T."""
        source = 2.0 * np.pi
        data = {**self.dgeba,
                'Frequency': np.full(len(self.dgeba['Temperature']), source)}
        result = self._bt(data, self.tg_peak)
        omega = source * self._edge_a_T()
        self._assert_lines(result[0], [omega], rtol=1e-6)
        self._assert_lines(result[2], [1.0 / omega], rtol=1e-6)

    def test_sweep_frequency_scales_the_master_curve_and_not_a_T(self):
        """Measured at 20 rad/s, each kept row and the cutoff line sit at
        20 a_T and every tau_i is a twentieth of its value at 1 rad/s; a_T,
        the g_i and the rows dropped do not change."""
        at_1 = self._main()
        at_20 = self._bt(self.dgeba, self.tg_peak, sweep_frequency=20.0)
        _, a_T = self._expected(self.dgeba, self.tg_peak)
        x, _ = panel_values(figure_json(at_20[0]), 'G Storage', 'Experiment')
        np.testing.assert_allclose(np.sort(x), 20.0 * np.sort(a_T),
                                   rtol=1e-9)
        omega = 20.0 * self._edge_a_T()
        self._assert_lines(at_20[0], [omega], rtol=1e-6)
        self._assert_lines(at_20[2], [1.0 / omega], rtol=1e-6)
        self.assertEqual(at_20[6][-1]['tau_i'], 'inf')
        np.testing.assert_allclose(
            [20.0 * r['tau_i'] for r in at_20[6][:-1]],
            [r['tau_i'] for r in at_1[6][:-1]], rtol=1e-9)
        np.testing.assert_allclose([r['g_i'] for r in at_20[6]],
                                   [r['g_i'] for r in at_1[6]], rtol=1e-4)
        self.assertEqual(at_20[8], at_1[8])
        self.assertEqual(figure_json(at_20[7])['data'],
                         figure_json(at_1[7])['data'])
        self.assertEqual(at_20[10], at_1[10])

    def test_every_lined_figure_is_stamped_with_the_drop(self):
        """Each lined figure carries a caption naming the 4 rows dropped and
        the 195.98 C edge."""
        result = self._main()
        for index in self.LINED:
            with self.subTest(figure=index):
                texts = notices(figure_json(result[index]))
                self.assertTrue(any(
                    states_count(t, 4, 95)
                    and names_number(t, self.HOT_EDGE) for t in texts),
                    texts)

    def test_rows_dropped_on_both_sides_mark_each_kept_edge(self):
        """A sweep whose loss falls below the floor at both ends drops 12 of
        51 rows; the warning and lines name the kept edges, 8 and 84 C."""
        T = np.arange(0.0, 101.0, 2.0)
        tan_delta = 0.2 + 0.3 * np.exp(-((T - 50.0) / 12.0) ** 2)
        tan_delta = np.where((T <= 6.0) | (T >= 86.0), 0.002, tan_delta)
        delta = np.arctan(tan_delta)
        modulus = 10.0 ** (9.0 - 0.01 * T)
        data = {'Temperature': T,
                'E Storage': modulus * np.cos(delta),
                'E Loss': modulus * np.sin(delta)}
        Tg = self._peak(data)
        T_kept, a_T = self._expected(data, Tg)
        self.assertEqual((T_kept[0], T_kept[-1], len(T_kept)), (8.0, 84.0, 39))
        result = self._bt(data, Tg)
        self.assertEqual(self._experiment_count(result[0]), 39)
        self.assertEqual(len(result[10]), 1, result[10])
        (text,) = result[10]
        self.assertTrue(states_count(text, 12, 51), text)
        self.assertIn('below 8 °C and above 84 °C', text)
        for index in (4, 5, 7):
            with self.subTest(figure=index):
                self._assert_lines(result[index], [8.0, 84.0],
                                   rtol=0, atol=1e-6)
        omegas = [a_T[0], a_T[-1]]
        for index in (0, 1):
            with self.subTest(figure=index):
                self._assert_lines(result[index], omegas, rtol=1e-6)
        for index in (2, 3):
            with self.subTest(figure=index):
                self._assert_lines(result[index],
                                   [1.0 / w for w in omegas], rtol=1e-6)

    def test_sweep_inside_the_window_is_unmarked(self):
        """VeroCyan keeps all 122 rows: no warning, line or drop caption."""
        result = self._verocyan()
        self.assertEqual(self._experiment_count(result[0]), 122)
        self.assertEqual(result[10], [])
        for index in self.LINED:
            with self.subTest(figure=index):
                self.assertEqual(
                    vertical_lines(figure_json(result[index])), [])
        for index in (2, 3, 4, 5, 7):
            with self.subTest(figure=index):
                self.assertEqual(notices(figure_json(result[index])), [])

    def test_shift_figure_draws_bt_markers_at_the_kept_temperatures(self):
        """One log-y marker trace named for Booij-Thoone, at the 91 kept
        temperatures with booij_thoone_log10_shift's a_T; nothing at the
        dropped rows."""
        shift_fig = self._main()[7]
        T_kept, a_T = self._expected(self.dgeba, self.tg_peak)
        trace = self._bt_trace(shift_fig)
        self.assertEqual(trace.get('mode'), 'markers')
        x, y = trace_x(trace), trace_y(trace)
        order = np.argsort(x)
        np.testing.assert_allclose(x[order], T_kept, rtol=0, atol=1e-9)
        np.testing.assert_allclose(y[order], a_T, rtol=1e-6)
        j = figure_json(shift_fig)
        self.assertEqual(j['layout']['yaxis'].get('type'), 'log')
        for t in j['data']:
            self.assertTrue(np.all(trace_x(t) <= self.HOT_EDGE + 1e-6),
                            t.get('name'))

    def test_shift_table_has_temperature_and_a_T_per_kept_temperature(self):
        """91 records, keys exactly Temperature then a_T, ascending, not
        thinned, holding the markers' values."""
        records = self._main()[8]
        T_kept, a_T = self._expected(self.dgeba, self.tg_peak)
        self.assertEqual(len(records), self.N_KEPT)
        self.assertTrue(all(list(r) == ['Temperature', 'a_T']
                            for r in records), records[:2])
        np.testing.assert_allclose([r['Temperature'] for r in records],
                                   T_kept, rtol=0, atol=1e-9)
        np.testing.assert_allclose([r['a_T'] for r in records], a_T,
                                   rtol=1e-6)
        json.dumps(records)

    def test_shift_table_has_one_row_per_distinct_temperature(self):
        """VeroCyan repeats one of its 122 temperatures: 121 records,
        strictly ascending."""
        result = self._verocyan()
        records = result[8]
        T_unique = np.unique(self.verocyan['Temperature'])
        self.assertEqual(len(T_unique), 121)
        self.assertEqual(len(records), len(T_unique))
        np.testing.assert_allclose([r['Temperature'] for r in records],
                                   T_unique, rtol=0, atol=1e-9)

    def test_shift_table_reapplied_as_a_shift_file_reproduces_the_master_curve(
            self):
        """The table applied to the kept rows as a shift file gives the
        frequencies BT's own transform gives them."""
        records = self._main()[8]
        self.assertEqual(len(records), self.N_KEPT)
        table = {'Temperature': [r['Temperature'] for r in records],
                 'a_T': [r['a_T'] for r in records]}
        df = pd.DataFrame({'Temperature': self.dgeba['Temperature'],
                           "E'": self.dgeba['E Storage'],
                           "E''": self.dgeba['E Loss']})
        bt = tts_temperature_to_frequency_V2(df, 'BT', Tg=self.tg_peak)
        kept = df[df['Temperature'] <= self.HOT_EDGE + 1e-6]
        manual = tts_temperature_to_frequency_V2(kept, 'manual',
                                                 shiftData=table)
        np.testing.assert_allclose(np.sort(manual['Frequency'].to_numpy()),
                                   np.sort(bt['Frequency'].to_numpy()),
                                   rtol=1e-6)

    def test_reference_table_rescales_bt_to_the_tables_reference(self):
        """With a measured table for comparison, BT's markers are multiplied
        by the table's a_T at Tg, interpolated in log10 a_T, and the table
        is drawn too; transform, records and captions are unchanged."""
        bare = self._typed()
        with_ref = self._bt(self.dgeba, self.TG_TYPED,
                            shift_reference=self.table)
        T_tab = np.asarray(self.table['Temperature'], dtype=float)
        a_tab = np.asarray(self.table['a_T'], dtype=float)
        factor = 10.0 ** np.interp(self.TG_TYPED, T_tab, np.log10(a_tab))
        y_bare = trace_y(self._bt_trace(bare[7]))
        y_ref = trace_y(self._bt_trace(with_ref[7]))
        np.testing.assert_allclose(y_ref, factor * y_bare, rtol=1e-9)
        j = figure_json(with_ref[7])
        self.assertTrue(any(
            len(trace_x(t)) == len(T_tab)
            and np.allclose(np.sort(trace_x(t)), T_tab)
            for t in j['data'] if 'Thoone' not in (t.get('name') or '')),
            [t.get('name') for t in j['data']])
        self.assertEqual(with_ref[8], bare[8])
        self.assertEqual(figure_json(with_ref[0])['data'],
                         figure_json(bare[0])['data'])
        self.assertEqual(notices(j), notices(figure_json(bare[7])))

    def test_reference_table_short_of_tg_draws_bt_unscaled_with_a_notice(
            self):
        """A table that stops below Tg, or starts above it, cannot align the
        two: BT is drawn unscaled and the shift figure gains one caption
        naming the reference temperature the table does not reach."""
        bare = self._typed()
        T_tab = np.asarray(self.table['Temperature'])
        for side, rows in (('stops below', T_tab < 150.0),
                           ('starts above', T_tab > 158.0)):
            with self.subTest(table=side):
                part = {k: np.asarray(v)[rows] for k, v in self.table.items()}
                self.assertGreater(len(part['a_T']), 2)
                result = self._bt(self.dgeba, self.TG_TYPED,
                                  shift_reference=part)
                np.testing.assert_allclose(
                    trace_y(self._bt_trace(result[7])),
                    trace_y(self._bt_trace(bare[7])), rtol=1e-12)
                before = notices(figure_json(bare[7]))
                after = notices(figure_json(result[7]))
                self.assertEqual(len(after), len(before) + 1, after)
                extra = [t for t in after if t not in before]
                self.assertEqual(len(extra), 1, after)
                self.assertIn('does not reach the reference temperature '
                              '155.74 °C', extra[0])


class TestUpdateLineChartShiftTableEdges(unittest.TestCase):
    """
    A shift-factor table driving the transform. In the temperature domain,
    sweep rows more than 1 C past the table's temperature range are
    dropped, reported and marked at the last kept row on each side; in the
    frequency domain, master-curve points beyond its a_T range leave the
    temperature view and are reported there. The measurement frequency is
    1 rad/s unless a test says otherwise.
    """

    PMMA_SWEEP = 'PMMA-R09-1Hz_temp-sweep-clean.csv'
    PMMA_TABLE = 'PMMA-R09-shift-factors-148C.csv'
    PMMA_MASTER = 'PMMA-R09-master-clean-148C.csv'
    DGEBA_SWEEP = 'dgeba-ipda-wide-bar-1Hz_temp.tsv'
    DGEBA_TABLE = 'dgeba-ipda-wide-bar-170C_shiftfactors.tsv'
    VEROCYAN_MASTER = 'VeroCyan-80C_mastercurve.tsv'
    VEROCYAN_TABLE = 'VeroCyan-80C_shiftfactors.tsv'
    # PMMA's table spans 97.53-169.35 C: 16 of its 75 sweep rows lie more
    # than 1 C past it, and the last kept rows sit at 97.19 and 170.15 C.
    N_ROWS, N_DROPPED = 75, 16
    COLD_KEPT, HOT_KEPT = 97.19, 170.15
    # PMMA's 45-point master curve keeps 40 points, 122.8 to 167.7 C.
    N_POINTS, N_LOW = 45, 5
    # fig1, fig11, fig2, fig3, fig4, fig41 and the shift figure.
    LINED = (0, 1, 2, 3, 4, 5, 7)
    _cache = {}

    @classmethod
    def setUpClass(cls):
        with patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
            cls.pmma = upload_init(cls.PMMA_SWEEP, 'temperature')
            cls.pmma_table = upload_init(cls.PMMA_TABLE, 'shift')
            cls.pmma_master = upload_init(cls.PMMA_MASTER, 'frequency')
            cls.dgeba = upload_init(cls.DGEBA_SWEEP, 'temperature')
            cls.dgeba_table = upload_init(cls.DGEBA_TABLE, 'shift')
            cls.verocyan_master = upload_init(cls.VEROCYAN_MASTER,
                                              'frequency')
            cls.verocyan_table = upload_init(cls.VEROCYAN_TABLE, 'shift')

    @staticmethod
    def _run(data, domain, sweep_frequency=1.0, **kw):
        return update_line_chart(
            data, number_of_prony=8, smoothness=0.1, fit_settings=True,
            domain=domain, sweep_frequency=sweep_frequency, **kw)

    @classmethod
    def _cached(cls, key, data, domain, **kw):
        if key not in cls._cache:
            cls._cache[key] = cls._run(data, domain, **kw)
        return cls._cache[key]

    @classmethod
    def _pmma(cls):
        return cls._cached('pmma', cls.pmma, 'temperature',
                           shift_model='manual', shiftData=cls.pmma_table)

    @classmethod
    def _pmma_view(cls):
        return cls._cached('pmma view', cls.pmma_master, 'frequency',
                           shift_model='manual', shiftData=cls.pmma_table)

    def _sweep_row(self, data, value):
        """The sweep's temperature nearest value, which it rounds to."""
        T = np.asarray(data['Temperature'], dtype=float)
        nearest = float(T[np.argmin(np.abs(T - value))])
        self.assertAlmostEqual(nearest, value, delta=0.01)
        return nearest

    @staticmethod
    def _end_segment_a_T(table, T):
        """a_T at T past an end of the table, along that end's segment in
        log10 a_T."""
        T_tab = np.asarray(table['Temperature'], dtype=float)
        order = np.argsort(T_tab)
        T_tab = T_tab[order]
        log_a = np.log10(np.asarray(table['a_T'], dtype=float)[order])
        i, j = (0, 1) if T < T_tab[0] else (-2, -1)
        slope = (log_a[j] - log_a[i]) / (T_tab[j] - T_tab[i])
        return 10.0 ** (log_a[i] + slope * (T - T_tab[i]))

    @staticmethod
    def _experiment_x(fig):
        """x of the first facet's Experiment trace."""
        j = figure_json(fig)
        (trace,) = [t for t in j['data'] if t.get('name') == 'Experiment'
                    and (t.get('xaxis') or 'x') == 'x']
        return trace_x(trace)

    def _assert_lines(self, fig, expected, **tol):
        """One line per expected position on every facet, and no other."""
        j = figure_json(fig)
        self.assertGreater(len(j['data']), 0)
        lines = vertical_lines(j)
        for axis in sorted(facet_axes(j)):
            with self.subTest(axis=axis):
                got = sorted(x for a, x in lines if a == axis)
                self.assertEqual(len(got), len(expected), lines)
                np.testing.assert_allclose(got, sorted(expected), **tol)

    # --- temperature domain: sweep rows past the table ---

    def test_rows_past_the_table_drop_and_the_rest_fit(self):
        """PMMA's master curve holds the 59 rows within 1 C of its table,
        and the fit runs."""
        result = self._pmma()
        self.assertEqual(len(self._experiment_x(result[0])),
                         self.N_ROWS - self.N_DROPPED)
        self.assertGreater(len(result[6]), 0)

    def test_drop_warning_names_rows_sides_and_the_shift_factor_file(self):
        """One warning names 16 of 75 rows, below 97.19 and above 170.15 C,
        and the shift-factor file's temperature range, 97.53 to 169.35 C,
        as the reason."""
        warnings = self._pmma()[10]
        self.assertEqual(len(warnings), 1, warnings)
        text = warnings[0]
        self.assertTrue(states_count(text, 16, 75), text)
        cold = self._sweep_row(self.pmma, self.COLD_KEPT)
        hot = self._sweep_row(self.pmma, self.HOT_KEPT)
        self.assertIn(f'below {cold:g} °C and above {hot:g} °C', text)
        self.assertIn('shift-factor file', text)
        self.assertIn('97.53 to 169.35 °C', text)

    def test_temperature_and_shift_figures_mark_the_last_kept_rows(self):
        """fig4, fig41 and the shift figure carry lines at the last kept
        temperatures, 97.19 and 170.15 C, on every facet."""
        result = self._pmma()
        edges = [self._sweep_row(self.pmma, self.COLD_KEPT),
                 self._sweep_row(self.pmma, self.HOT_KEPT)]
        for index in (4, 5, 7):
            with self.subTest(figure=index):
                self._assert_lines(result[index], edges, rtol=0, atol=1e-6)

    def test_frequency_figures_mark_the_kept_rows_master_frequencies(self):
        """fig1/fig11 carry lines at each last kept row's a_T, read along
        the table's end segment (source omega 1); fig2/fig3 at 1/a_T."""
        result = self._pmma()
        omegas = [self._end_segment_a_T(self.pmma_table,
                                        self._sweep_row(self.pmma, T))
                  for T in (self.COLD_KEPT, self.HOT_KEPT)]
        for index in (0, 1):
            with self.subTest(figure=index):
                self._assert_lines(result[index], omegas, rtol=1e-6)
        for index in (2, 3):
            with self.subTest(figure=index):
                self._assert_lines(result[index],
                                   [1.0 / w for w in omegas], rtol=1e-6)

    def test_every_lined_figure_is_stamped_with_the_drop(self):
        """Each lined figure carries a caption naming the 16 rows dropped
        and both last kept temperatures."""
        result = self._pmma()
        for index in self.LINED:
            with self.subTest(figure=index):
                texts = notices(figure_json(result[index]))
                self.assertTrue(any(
                    states_count(t, 16, 75)
                    and names_number(t, self.COLD_KEPT)
                    and names_number(t, self.HOT_KEPT) for t in texts),
                    texts)

    def test_drop_past_one_end_names_and_marks_that_side_only(self):
        """DGEBA-IPDA drops 4 of 95 rows above 195.98 C; its 99.97 C row,
        0.03 C past the table's cold end, is kept and gets no line."""
        result = self._cached('dgeba', self.dgeba, 'temperature',
                              shift_model='manual',
                              shiftData=self.dgeba_table)
        self.assertEqual(len(self._experiment_x(result[0])), 91)
        self.assertEqual(len(result[10]), 1, result[10])
        (text,) = result[10]
        self.assertTrue(states_count(text, 4, 95), text)
        self.assertTrue(names_number(text, 195.98), text)
        self.assertIn('above', text)
        self.assertNotIn('below', text)
        self._assert_lines(result[4], [self._sweep_row(self.dgeba, 195.98)],
                           rtol=0, atol=1e-6)

    def test_rows_past_fifteen_decades_are_kept_and_the_end_drop_counted(
            self):
        """The 7 cold rows past 15 decades are kept; only the 3 rows past
        the table's hot end drop and are reported, of 33, above 80 C, at
        a_T 1e-3."""
        T = np.append(np.linspace(0.0, 80.0, 30), [83.0, 85.0, 87.0])
        data = {'Temperature': T, 'E Storage': 10.0 ** (3.0 - T / 40.0),
                'E Loss': np.full(len(T), 50.0)}
        table = {'Temperature': np.linspace(0.0, 80.0, 9),
                 'a_T': 10.0 ** np.linspace(20, -3, 9)}
        result = self._run(data, 'temperature', shift_model='manual',
                           shiftData=table)
        self.assertEqual(len(self._experiment_x(result[0])), 30)
        self.assertEqual(len(result[10]), 1, result[10])
        (text,) = result[10]
        self.assertTrue(states_count(text, 3, 33), text)
        self.assertIn('above 80 °C', text)
        self.assertNotIn('below', text)
        self._assert_lines(result[4], [80.0], rtol=0, atol=1e-6)
        self._assert_lines(result[0], [1e-3], rtol=1e-6)

    def test_table_reaching_every_row_keeps_them_all_unmarked(self):
        """A table reaching every row of a 0-80 C ramp keeps all 30, even
        the cold rows it shifts past 15 decades, with no warning, line or
        drop caption."""
        T = np.linspace(0.0, 80.0, 30)
        data = {'Temperature': T, 'E Storage': 10.0 ** (3.0 - T / 40.0),
                'E Loss': np.full(len(T), 50.0)}
        table = {'Temperature': np.linspace(0.0, 80.0, 9),
                 'a_T': 10.0 ** np.linspace(20, -3, 9)}
        result = self._run(data, 'temperature', shift_model='manual',
                           shiftData=table)
        self.assertEqual(len(self._experiment_x(result[0])), len(T))
        self.assertEqual(result[10], [])
        for index in self.LINED:
            with self.subTest(figure=index):
                self.assertEqual(
                    vertical_lines(figure_json(result[index])), [])
        # fig1 and fig11 carry the fit-quality readout; the rest no caption.
        for index in (2, 3, 4, 5, 7):
            with self.subTest(figure=index):
                self.assertEqual(notices(figure_json(result[index])), [])

    def test_line_frequency_follows_the_kept_rows_source_frequency(self):
        """With a Frequency column the line on fig1 sits at the last kept
        row's own frequency times its a_T (100 x 0.1 at 40 C), and on fig2
        at the reciprocal."""
        T = np.append(np.arange(20.0, 41.0, 1.0), [43.0, 45.0])
        data = {'Temperature': T, 'E Storage': 10.0 ** (3.0 - T / 40.0),
                'E Loss': np.full(len(T), 50.0),
                'Frequency': 10.0 ** (T / 20.0)}
        table = {'Temperature': [20.0, 30.0, 40.0], 'a_T': [10.0, 1.0, 0.1]}
        result = self._run(data, 'temperature', shift_model='manual',
                           shiftData=table)
        self._assert_lines(result[0], [10.0], rtol=1e-6)
        self._assert_lines(result[2], [0.1], rtol=1e-6)

    def test_a_sweep_viewed_back_at_its_frequency_has_its_own_temperatures(
            self):
        """Measured at 20 rad/s, the 15 rows the table reaches are shifted
        to 20 a_T, with cutoff lines there, and that master curve viewed at
        20 rad/s through the same table is the 15 rows again, none left
        out."""
        # The table's log10 a_T is 4 - 0.2 (T - 10) from 10 to 50 C.
        kept = np.linspace(12.0, 47.0, 15)
        T = np.concatenate([[0.0, 4.0], kept, [56.0]])
        storage, loss = 10.0 ** (9.0 - T / 40.0), 10.0 ** (8.0 - T / 50.0)
        table = {'Temperature': [10.0, 20.0, 50.0], 'a_T': [1e4, 1e2, 1e-4]}
        shift = dict(shift_model='manual', shiftData=table,
                     sweep_frequency=20.0)
        shifted = self._run({'Temperature': T, 'E Storage': storage,
                             'E Loss': loss}, 'temperature', **shift)
        fig1 = figure_json(shifted[0])
        w, master_storage = panel_values(fig1, 'G Storage', 'Experiment')
        _, master_loss = panel_values(fig1, 'G Loss', 'Experiment')
        want = 20.0 * 10.0 ** (4.0 - 0.2 * (kept - 10.0))
        np.testing.assert_allclose(np.sort(w), want[::-1], rtol=1e-9)
        self._assert_lines(shifted[0], [want[0], want[-1]], rtol=1e-6)
        self._assert_lines(shifted[2], [1.0 / want[0], 1.0 / want[-1]],
                           rtol=1e-6)
        back = self._run({'Frequency': w, 'E Storage': master_storage,
                          'E Loss': master_loss}, 'frequency', **shift)
        self.assertEqual(back[10], [])
        for panel, values in (("G'", storage[2:-1]), ("G''", loss[2:-1])):
            with self.subTest(panel=panel):
                x, y = panel_values(figure_json(back[4]), panel,
                                    'Experiment')
                order = np.argsort(x)
                np.testing.assert_allclose(x[order], kept, rtol=0, atol=1e-6)
                np.testing.assert_allclose(y[order], values, rtol=1e-9)

    # --- frequency domain: master-curve points past the table ---

    def test_points_past_the_a_T_range_leave_the_temperature_view(self):
        """PMMA's temperature view keeps 40 of 45 points, 122.8 to 167.7 C,
        none stacked at the table's 169.35 C; the fit keeps all 45."""
        result = self._pmma_view()
        for index in (4, 5):
            with self.subTest(figure=index):
                x = self._experiment_x(result[index])
                self.assertEqual(len(x), self.N_POINTS - self.N_LOW)
                self.assertAlmostEqual(x.min(), 122.8, delta=0.06)
                self.assertAlmostEqual(x.max(), 167.7, delta=0.06)
        self.assertEqual(len(self._experiment_x(result[0])), self.N_POINTS)

    def test_view_warning_names_only_the_end_that_dropped(self):
        """One warning names 5 of 45 points at the low-frequency end, and
        no high-frequency end."""
        warnings = self._pmma_view()[10]
        self.assertEqual(len(warnings), 1, warnings)
        text = warnings[0]
        self.assertTrue(states_count(text, 5, 45), text)
        self.assertIn('5 at the low-frequency end', text)
        self.assertNotIn('high', text)

    def test_view_warning_names_both_ends_when_both_dropped(self):
        """VeroCyan's master curve drops 90 of 665 points, 39 at the low and
        51 at the high-frequency end."""
        result = self._cached('verocyan view', self.verocyan_master,
                              'frequency', shift_model='manual',
                              shiftData=self.verocyan_table)
        self.assertEqual(len(result[10]), 1, result[10])
        (text,) = result[10]
        self.assertTrue(states_count(text, 90, 665), text)
        self.assertIn('39 at the low-frequency end', text)
        self.assertIn('51 at the high-frequency end', text)

    def test_view_warning_counts_the_missing_points_of_a_noisy_table(self):
        """The a_T range is the table's largest and smallest a_T wherever
        they sit: with 10^2.4 and 10^-2.2 one row in from the ends, 7 of 25
        points leave the view and the warning and captions say 7."""
        table = {'Temperature': [0.0, 10.0, 20.0, 30.0, 40.0],
                 'a_T': 10.0 ** np.array([1.9, 2.4, 0.0, -2.2, -1.9])}
        w = 10.0 ** np.linspace(-3.0, 3.0, 25)
        data = {'Frequency': w, 'E Storage': 1e6 + 1e9 * w**2 / (1 + w**2),
                'E Loss': 1e9 * w / (1 + w**2)}
        result = self._run(data, 'frequency', shift_model='manual',
                           shiftData=table)
        (text,) = result[10]
        self.assertTrue(states_count(text, 7, 25), text)
        self.assertIn('4 at the low-frequency end', text)
        self.assertIn('3 at the high-frequency end', text)
        for index in (4, 5):
            with self.subTest(figure=index):
                self.assertEqual(len(self._experiment_x(result[index])), 18)
                texts = notices(figure_json(result[index]))
                self.assertTrue(any(states_count(t, 7, 25) for t in texts),
                                texts)

    def test_points_left_out_of_the_view_follow_the_sweep_frequency(self):
        """Of 25 points from 1e-3 to 1e3 rad/s and a table reaching a_T
        10^-2.2 to 10^2.4, the view at 10 rad/s leaves out the 8 lowest and
        at 0.1 rad/s the 7 highest, and says so; the fit is that
        of the bare master curve."""
        table = {'Temperature': [0.0, 20.0, 40.0],
                 'a_T': 10.0 ** np.array([2.4, 0.0, -2.2])}
        w = 10.0 ** np.linspace(-3.0, 3.0, 25)
        data = {'Frequency': w, 'E Storage': 1e6 + 1e9 * w**2 / (1 + w**2),
                'E Loss': 1e9 * w / (1 + w**2)}
        coefficients = self._run(data, 'frequency')[6]
        for frequency, n, end, other in ((10.0, 8, 'low', 'high'),
                                         (0.1, 7, 'high', 'low')):
            with self.subTest(sweep_frequency=frequency):
                result = self._run(data, 'frequency', shift_model='manual',
                                   shiftData=table,
                                   sweep_frequency=frequency)
                self.assertEqual(result[6], coefficients)
                self.assertEqual(len(self._experiment_x(result[4])), 25 - n)
                (warning,) = result[10]
                (notice,) = [t for t in notices(figure_json(result[4]))
                             if 'left out' in t]
                for text in (warning, notice):
                    self.assertTrue(states_count(text, n, 25), text)
                    self.assertIn(f'{n} at the {end}-frequency end', text)
                    self.assertNotIn(f'{other}-frequency', text)

    def test_view_drop_is_noticed_on_the_temperature_figures_only(self):
        """fig4/fig41 gain a caption naming the 5 points; no figure gets a
        line, and the other figures' captions are those of the same fit
        with no temperature view."""
        result = self._pmma_view()
        for index in (4, 5):
            with self.subTest(figure=index):
                texts = notices(figure_json(result[index]))
                self.assertTrue(any(states_count(t, 5, 45)
                                    for t in texts), texts)
        for index in self.LINED:
            with self.subTest(figure=index):
                self.assertEqual(
                    vertical_lines(figure_json(result[index])), [])
        bare = self._cached('pmma bare', self.pmma_master, 'frequency')
        for index in (0, 1, 2, 3):
            with self.subTest(figure=index):
                self.assertEqual(notices(figure_json(result[index])),
                                 notices(figure_json(bare[index])))
        self.assertEqual(notices(figure_json(result[7])), [])


class TestUpdateLineChartTermLabels(unittest.TestCase):
    """
    Every "N-Term Prony" label counts decaying terms only. The equilibrium
    coefficient is a separate parameter — no tau_i, exempt from the smoothness
    penalty, split into its own trace on fig3, its own 'inf' row of the
    coefficient table — so it must not appear in any term count.
    """

    @staticmethod
    def _decaying_rows(coef_df):
        return [row for row in coef_df if row['tau_i'] != 'inf']

    @staticmethod
    def _upload():
        # Nine-mode source, densely sampled: NNLS has real structure to select
        # from, so the unsmoothed path lands well short of the grid size.
        tau = np.logspace(-4.0, 4.0, 9)
        E_input = np.concatenate(
            ([1e6], np.exp(-(np.log10(tau)) ** 2 / 4.0) * 1e9))
        df = compute_complex(tau, E_input, num_pts=200)
        return {
            'Frequency': df['Frequency'].to_numpy(),
            'E Storage': df['E Storage'].to_numpy(),
            'E Loss': df['E Loss'].to_numpy(),
        }

    @staticmethod
    def _label_counts(figs):
        return {int(t.name.split('-')[0])
                for fig in figs for t in fig.data if 'Term Prony' in t.name}

    def _run(self, N, smoothness):
        return update_line_chart(
            self._upload(), number_of_prony=N, smoothness=smoothness,
            fit_settings=True, domain='frequency',
        )

    def test_smoothed_labels_match_the_coefficient_table(self):
        # Regression: on this path every coefficient is exp(...) and so never
        # exactly zero, which made the old count_nonzero over the whole vector
        # report the grid size plus the equilibrium term — 24 terms for a
        # 23-point grid whose table listed 23 rows.
        fig1, fig11, fig2, fig3, _, _, coef_df, _, _, _, _ = self._run(23, 0.04)
        self.assertEqual(len(self._decaying_rows(coef_df)), 23)
        self.assertEqual(self._label_counts((fig1, fig11, fig2, fig3)), {23})

    def test_unsmoothed_labels_match_the_coefficient_table(self):
        # NNLS zeroes coefficients outright, so here the count is genuinely
        # below the grid size — and still must not pick up the equilibrium term.
        fig1, fig11, fig2, fig3, _, _, coef_df, _, _, _, _ = self._run(23, 0.0)
        decaying = self._decaying_rows(coef_df)
        self.assertLess(len(decaying), 23)
        self.assertEqual(self._label_counts((fig1, fig11, fig2, fig3)),
                         {len(decaying)})

    def test_basis_overlay_label_matches_too(self):
        # fig2's basis scatter is drawn over tau_i, which has no equilibrium
        # entry either.
        fig2 = self._run(23, 0.04)[2]
        basis = [t.name for t in fig2.data if 'Term Basis' in t.name]
        self.assertEqual(basis, ['23-Term Basis'])


class TestUpdateLineChartCredibleBands(unittest.TestCase):
    """
    A smoothed fit draws +-1 sigma credible ribbons under its curves, error
    bars on its spectrum and a band around its long-term modulus; without a
    covariance (unsmoothed, or a Hessian that is not positive definite) the
    figures are unchanged.
    """

    BAND = '±1σ credible'
    FILE = 'agilus30 (8) master curve 20C.txt'
    N = 20
    # Built at 20%, where the 0.004 fit's log-sigmas exceed the cap.
    RELATIVE_ERROR = 0.2

    @classmethod
    def _run(cls, smoothness, fit_settings=True):
        """update_line_chart on the bundled file, plus the fit it used."""
        fits = []

        def record(*args, **kwargs):
            out = smooth_prony_fit(*args, **kwargs)
            fits.append(out)
            return out

        with patch('app.trive.chart.smooth_prony_fit', side_effect=record):
            result = update_line_chart(
                cls.uploadData, number_of_prony=cls.N,
                smoothness=smoothness, fit_settings=fit_settings,
                domain='frequency', relative_error=cls.RELATIVE_ERROR,
            )
        tau_i, E_i, quality = fits[-1]
        return result, (tau_i, E_i, quality.covariance)

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        cls.uploadData = upload_init(cls.FILE, 'frequency')
        cls.result, cls.fit = cls._run(0.3)
        cls.result_no_basis, cls.fit_no_basis = cls._run(0.3, False)
        # Weak smoothing: some log-sigmas exceed the display cap here.
        cls.weak, cls.weak_fit = cls._run(0.004)
        cls.unsmoothed, cls.unsmoothed_fit = cls._run(0.0)
        with patch('app.trive.quality._cholesky_or_none', return_value=None):
            cls.no_cov, cls.no_cov_fit = cls._run(0.3)

    # --- helpers ---------------------------------------------------------

    @staticmethod
    def _relaxation_curve_and_sigma(t, tau_i, E_i, cov):
        """E(t) = E_eq + sum_j E_j exp(-t/tau_j) and its delta-method sigma:
        g = [E_eq, E_j exp(-t/tau_j)] with an equilibrium row in cov, the
        decaying columns alone without one."""
        N = len(tau_i)
        E_eq = E_i[0] if len(E_i) > N else 0.0
        G = np.exp(-np.outer(t, 1 / tau_i)) * E_i[-N:]
        curve = E_eq + G.sum(axis=1)
        if cov.shape[0] == N + 1:
            G = np.column_stack((np.full(len(t), E_eq), G))
        sigma = np.sqrt(np.einsum('ij,jk,ik->i', G, cov, G))
        return curve, sigma

    @staticmethod
    def _plateau_interval(E_eq, cov):
        """[E_eq exp(-s), E_eq exp(s)], s = sqrt(cov[0, 0]) capped."""
        s = min(np.sqrt(cov[0, 0]), _SIGMA_DISPLAY_CAP)
        return E_eq * np.exp(-s), E_eq * np.exp(s)

    @staticmethod
    def _plateau_rows(table):
        return [row for row in table if row['tau_i'] == 'inf']

    @classmethod
    def _bands(cls, fig):
        return [t for t in fig.data if t.name == cls.BAND]

    @staticmethod
    def _prony(fig, xaxis=None):
        return next(t for t in fig.data if 'Term Prony' in (t.name or '')
                    and (xaxis is None or t.xaxis == xaxis))

    @staticmethod
    def _rgb(color):
        if color.startswith('#'):
            return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        return tuple(int(float(v)) for v in re.findall(r'[\d.]+', color)[:3])

    @staticmethod
    def _expected_edges(y, sigma, log_panel):
        y = np.asarray(y, dtype=float)
        sigma_c = np.minimum(sigma, y * np.expm1(_SIGMA_DISPLAY_CAP))
        upper = y + sigma_c
        lower = y ** 2 / (y + sigma_c) if log_panel \
            else np.maximum(y - sigma, 0.0)
        return lower, upper

    def _pairs(self, fig):
        """The ribbon pairs, checked to lead fig.data as (lower, upper);
        only the wider prediction ribbons may be drawn before them."""
        bands = self._bands(fig)
        self.assertGreater(len(bands), 0, 'no credible ribbon drawn')
        self.assertEqual(len(bands) % 2, 0)
        rest = [t for t in fig.data if t.name != '±1σ prediction']
        self.assertEqual(rest[:len(bands)], bands,
                         'ribbons must precede every other trace')
        return [tuple(bands[k:k + 2]) for k in range(0, len(bands), 2)]

    def _check_edge_style(self, fig):
        bands = self._bands(fig)
        for t in bands:
            self.assertEqual(t.mode, 'lines')
            self.assertEqual(t.line.width, 0)
            self.assertEqual(t.hoverinfo, 'skip')
            self.assertEqual(t.legendgroup, self.BAND)
        shown = [t.showlegend for t in bands]
        self.assertEqual(shown.count(True), 1)
        self.assertEqual(shown.count(False), len(bands) - 1)
        prony = self._prony(fig)
        for lower, upper in self._pairs(fig):
            self.assertNotEqual(lower.fill, 'tonexty')
            self.assertEqual(upper.fill, 'tonexty')
            self.assertTrue(upper.fillcolor.startswith('rgba('))
            alpha = float(re.findall(r'[\d.]+', upper.fillcolor)[3])
            self.assertEqual(self._rgb(upper.fillcolor),
                             self._rgb(prony.line.color))
            self.assertAlmostEqual(alpha, 0.25)

    def _check_complex_ribbons(self, fig, col2_key, col2_log, fit):
        tau_i, E_i, cov = fit
        pairs = self._pairs(fig)
        self.assertEqual(len(pairs), 2)
        self.assertEqual(
            sorted((lo.xaxis, lo.yaxis, hi.xaxis, hi.yaxis)
                   for lo, hi in pairs),
            [('x', 'y', 'x', 'y'), ('x2', 'y2', 'x2', 'y2')])
        for lower, upper in pairs:
            col2 = lower.xaxis == 'x2'
            key = col2_key if col2 else 'E Storage'
            log_panel = col2_log if col2 else True
            curve = self._prony(fig, lower.xaxis)
            x = np.asarray(curve.x, dtype=float)
            sigma = complex_modulus_sigma(x, tau_i, E_i, cov)[key]
            want_lo, want_hi = self._expected_edges(curve.y, sigma, log_panel)
            for edge in (lower, upper):
                np.testing.assert_array_equal(edge.x, curve.x)
            np.testing.assert_allclose(lower.y, want_lo, rtol=1e-9)
            np.testing.assert_allclose(upper.y, want_hi, rtol=1e-9)

    def _check_relaxation_ribbon(self, fig, fit):
        tau_i, E_i, cov = fit
        pairs = self._pairs(fig)
        self.assertEqual(len(pairs), 1)
        lower, upper = pairs[0]
        curve = self._prony(fig)
        x = np.asarray(curve.x, dtype=float)
        want_y, sigma = self._relaxation_curve_and_sigma(x, tau_i, E_i, cov)
        np.testing.assert_allclose(curve.y, want_y, rtol=1e-9)
        want_lo, want_hi = self._expected_edges(want_y, sigma, True)
        for edge in (lower, upper):
            np.testing.assert_array_equal(edge.x, curve.x)
        np.testing.assert_allclose(lower.y, want_lo, rtol=1e-9)
        np.testing.assert_allclose(upper.y, want_hi, rtol=1e-9)

    def _spectrum_dots(self, fig):
        return next(t for t in fig.data if 'Term Prony' in (t.name or '')
                    and t.mode == 'markers')

    # --- (1) complex-modulus and tan-delta ribbons -----------------------

    def test_complex_figure_has_a_credible_ribbon_in_each_facet(self):
        self.assertIsNotNone(self.fit[2])
        self._check_complex_ribbons(self.result[0], 'E Loss', True, self.fit)

    def test_tan_delta_figure_has_a_credible_ribbon_in_each_facet(self):
        self._check_complex_ribbons(
            self.result[1], 'tan delta', False, self.fit)

    def test_ribbon_edges_are_styled_as_one_legend_entry(self):
        for fig in self.result[:3]:
            self._check_edge_style(fig)

    def test_log_panel_lower_edges_stay_positive(self):
        for result in (self.result, self.weak):
            for fig in (result[0], result[2]):
                for lower, _ in self._pairs(fig):
                    y = np.asarray(lower.y, dtype=float)
                    self.assertTrue(np.isfinite(y).all())
                    self.assertTrue((y > 0).all())

    # --- (2) relaxation-modulus ribbon -----------------------------------

    def test_relaxation_figure_has_a_credible_ribbon(self):
        self._check_relaxation_ribbon(self.result[2], self.fit)

    def test_relaxation_ribbon_without_the_basis_overlay(self):
        fig2 = self.result_no_basis[2]
        self._check_relaxation_ribbon(fig2, self.fit_no_basis)
        self._check_edge_style(fig2)

    # --- (3) spectrum error bars -----------------------------------------

    def test_spectrum_dots_carry_asymmetric_error_bars(self):
        tau_i, E_i, cov = self.fit
        n = len(tau_i)
        dots = self._spectrum_dots(self.result[3])
        self.assertIsNotNone(dots.error_y.array)
        self.assertIsNotNone(dots.error_y.arrayminus)
        plus = np.asarray(dots.error_y.array, dtype=float)
        minus = np.asarray(dots.error_y.arrayminus, dtype=float)
        want_plus, want_minus = spectrum_error_bars(
            E_i[-n:], sigma_log_coefficients(cov)[-n:])
        np.testing.assert_allclose(plus, want_plus, rtol=1e-9)
        np.testing.assert_allclose(minus, want_minus, rtol=1e-9)
        # Plotly draws arrayminus only when the bars are not symmetric.
        self.assertIsNot(dots.error_y.symmetric, True)
        self.assertIsNot(dots.error_y.visible, False)
        for bar in (plus, minus):
            self.assertTrue(np.isfinite(bar).all())
            self.assertTrue((bar >= 0).all())
        self.assertTrue((minus < np.asarray(dots.y, dtype=float)).all())
        self.assertFalse(np.allclose(plus, minus))

    def test_long_term_modulus_line_carries_the_plateau_band(self):
        # The band is the fill between two traces fig3 names _CREDIBLE_BAND,
        # drawn one after the other at the edges of the plateau row's interval.
        for result, (tau_i, E_i, cov) in ((self.result, self.fit),
                                          (self.weak, self.weak_fit)):
            fig3 = result[3]
            band = [t for t in fig3.data if t.name == figures._CREDIBLE_BAND]
            self.assertGreater(len(band), 0, 'no band on the long-term line')
            self.assertEqual(cov.shape[0], len(tau_i) + 1)
            hline = next(t for t in fig3.data
                         if t.name == 'Long-Term Modulus')
            self.assertEqual(tuple(hline.y), (E_i[0], E_i[0]))
            lower, upper = self._plateau_interval(E_i[0], cov)
            plateau = self._plateau_rows(result[6])
            self.assertEqual(len(plateau), 1)
            np.testing.assert_allclose(
                [plateau[0]['g_i_lower'], plateau[0]['g_i_upper']],
                [lower, upper], rtol=1e-12)
            x = np.concatenate([np.asarray(t.x, dtype=float) for t in band])
            y = np.concatenate([np.asarray(t.y, dtype=float) for t in band])
            np.testing.assert_allclose([x.min(), x.max()],
                                       [min(hline.x), max(hline.x)],
                                       rtol=1e-12)
            np.testing.assert_allclose([y.min(), y.max()], [lower, upper],
                                       rtol=1e-12)
            on_an_edge = (np.isclose(y, lower, rtol=1e-12)
                          | np.isclose(y, upper, rtol=1e-12))
            self.assertTrue(on_an_edge.all(), y)
            first, second = band
            self.assertNotEqual(first.y[0], second.y[0])
            drawn = list(fig3.data)
            self.assertEqual(drawn.index(second), drawn.index(first) + 1)
            self.assertEqual(second.fill, 'tonexty')
            self.assertEqual(self._rgb(second.fillcolor),
                             self._rgb(hline.line.color))
            alpha = float(re.findall(r'[\d.]+', second.fillcolor)[3])
            self.assertAlmostEqual(alpha, 0.25)

    def test_covariance_adds_only_the_plateau_band_to_the_spectrum(self):
        self.assertEqual(
            [t.name for t in self.result[3].data
             if t.name != figures._CREDIBLE_BAND],
            [t.name for t in self.no_cov[3].data])
        self.assertGreater(len(self._bands(self.result[3])), 0)

    def test_no_plateau_band_for_a_clamped_or_viscous_fit(self):
        """An (N, N) covariance has no equilibrium row to draw from: the
        clamped fit (E_eq = 0) draws no long-term line, and a viscous fit has
        no plateau; fig2 keeps its ribbon either way."""
        tau_i = np.logspace(-3.0, 3.0, 13)
        cov = np.diag(np.linspace(0.1, 1.0, 13) ** 2)
        for label, E_i in (
                ('clamped', np.concatenate(([0.0], np.full(13, 1e6)))),
                ('viscous', np.full(13, 1e6))):
            with self.subTest(label):
                fig2, fig3 = _build_relaxation_figures(tau_i, E_i, 13, True,
                                                       covariance=cov)
                self.assertGreater(len(self._bands(fig2)), 0)
                self.assertEqual(self._bands(fig3), [])
                self.assertNotIn('Long-Term Modulus',
                                 [t.name for t in fig3.data])

    # --- (4) no covariance, no display -----------------------------------

    def _check_display_absent(self, result):
        fig1, fig11, fig2, fig3 = result[:4]
        for fig in (fig1, fig11, fig2, fig3):
            self.assertEqual(self._bands(fig), [])
        self.assertEqual(len(fig1.data), 4)
        self.assertEqual(len(fig11.data), 4)
        self.assertEqual(len(fig2.data), 2)
        self.assertEqual(len(fig3.data), 2)
        self.assertIsNone(self._spectrum_dots(fig3).error_y.array)
        self.assertIsNone(self._spectrum_dots(fig3).error_y.arrayminus)

    def test_unsmoothed_fit_draws_no_uncertainty(self):
        self._check_display_absent(self.unsmoothed)

    def test_missing_covariance_draws_no_uncertainty(self):
        self.assertIsNone(self.no_cov_fit[2])
        self._check_display_absent(self.no_cov)

    def test_table_without_covariance_keeps_three_keys(self):
        for result in (self.unsmoothed, self.no_cov):
            self.assertGreater(len(result[6]), 0)
            for row in result[6]:
                self.assertSetEqual(set(row), {'i', 'tau_i', 'g_i'})

    def test_table_bounds_match_the_spectrum_error_bars(self):
        # Row 'i' is the pre-filter term index, one dot per tau_i in fig3;
        # the plateau row has no dot (test_table_ends_with_the_plateau_row).
        for result in (self.result, self.weak):
            dots = self._spectrum_dots(result[3])
            plus = np.asarray(dots.error_y.array, dtype=float)
            minus = np.asarray(dots.error_y.arrayminus, dtype=float)
            self.assertGreater(len(result[6]), 0)
            for row in result[6]:
                if row['tau_i'] == 'inf':
                    continue
                self.assertSetEqual(
                    set(row), {'i', 'tau_i', 'g_i', 'g_i_lower', 'g_i_upper'})
                lower, upper = row['g_i_lower'], row['g_i_upper']
                E = row['g_i']
                self.assertTrue(np.isfinite([lower, upper]).all())
                self.assertGreater(lower, 0.0)
                self.assertLessEqual(lower, E)
                self.assertLessEqual(E, upper)
                np.testing.assert_allclose(upper - E, plus[row['i']],
                                           rtol=1e-9)
                np.testing.assert_allclose(E - lower, minus[row['i']],
                                           rtol=1e-9)

    def test_table_ends_with_the_plateau_row(self):
        """One row past the decaying terms, i = N and tau_i 'inf', carries
        E_eq; with a covariance also its interval, and every row of a table
        has the same keys."""
        runs = ((self.result, self.fit), (self.weak, self.weak_fit),
                (self.unsmoothed, self.unsmoothed_fit),
                (self.no_cov, self.no_cov_fit))
        for k, (result, (tau_i, E_i, cov)) in enumerate(runs):
            with self.subTest(run=k):
                table = result[6]
                self.assertEqual(len(self._plateau_rows(table)), 1)
                self.assertGreater(E_i[0], 0.0)
                last = table[-1]
                self.assertEqual(last['tau_i'], 'inf')
                self.assertEqual(last['i'], len(tau_i))
                np.testing.assert_allclose(last['g_i'], E_i[0], rtol=1e-12)
                keys = {'i', 'tau_i', 'g_i'}
                if cov is not None:
                    keys |= {'g_i_lower', 'g_i_upper'}
                    np.testing.assert_allclose(
                        [last['g_i_lower'], last['g_i_upper']],
                        self._plateau_interval(E_i[0], cov), rtol=1e-12)
                for row in table:
                    self.assertSetEqual(set(row), keys)
                self.assertEqual(json.loads(json.dumps(table,
                                                       allow_nan=False)),
                                 table)

    def test_relaxation_curve_levels_off_at_the_long_term_modulus(self):
        """E(t) includes E_eq, so the drawn curve never falls below it and
        sits on it once the terms have decayed, as E' does at low
        frequency."""
        for result, (tau_i, E_i, _) in ((self.result, self.fit),
                                        (self.unsmoothed,
                                         self.unsmoothed_fit)):
            E_eq = E_i[0]
            self.assertGreater(E_eq, 0.0)
            relax = np.asarray(self._prony(result[2]).y, dtype=float)
            storage = np.asarray(self._prony(result[0], 'x').y, dtype=float)
            self.assertGreaterEqual(relax.min(), E_eq * (1 - 1e-12))
            self.assertGreaterEqual(storage.min(), E_eq * (1 - 1e-12))
            # One decade past max tau, what is left of the slowest term is
            # exp(-10) of it at most.
            np.testing.assert_allclose(
                relax[-1], E_eq, atol=np.exp(-10) * E_i[1:].sum())

    # --- (5) serialization -----------------------------------------------

    def _assert_wire_finite(self, values):
        """A serialized array: a plain list or plotly's base64 typed array."""
        self.assertIsNotNone(values)
        if isinstance(values, dict):
            arr = np.frombuffer(base64.b64decode(values['bdata']),
                                dtype=np.dtype(values['dtype']))
        else:
            # plotly writes NaN and inf in plain lists as null.
            self.assertNotIn(None, values)
            arr = np.asarray(values, dtype=float)
        self.assertGreater(arr.size, 0)
        self.assertTrue(np.isfinite(arr).all())

    @staticmethod
    def _load_strict(text):
        """json.loads that fails on a bare NaN / Infinity token. A substring
        search would also hit those letters inside base64 array data."""
        def reject(token):
            raise AssertionError(f'non-finite {token} in the figure JSON')
        return json.loads(text, parse_constant=reject)

    def _check_serializes_finite(self, result):
        for fig in result[:4]:
            for trace in self._load_strict(fig.to_json())['data']:
                if trace.get('name') == self.BAND:
                    self._assert_wire_finite(trace['y'])
                if 'array' in trace.get('error_y', {}):
                    self._assert_wire_finite(trace['error_y']['array'])
                    self._assert_wire_finite(
                        trace['error_y'].get('arrayminus'))
        self.assertGreater(len(self._bands(result[0])), 0)
        self.assertIsNotNone(self._spectrum_dots(result[3]).error_y.array)

    def test_figures_serialize_without_non_finite_values(self):
        self._check_serializes_finite(self.result)

    def test_weak_smoothing_hits_the_cap_and_still_serializes(self):
        cov = self.weak_fit[2]
        self.assertIsNotNone(cov)
        self.assertTrue(
            (sigma_log_coefficients(cov) > _SIGMA_DISPLAY_CAP).any())
        self._check_serializes_finite(self.weak)
        self._check_complex_ribbons(self.weak[0], 'E Loss', True,
                                    self.weak_fit)


class TestUpdateLineChartPredictionBands(unittest.TestCase):
    """
    Where the instrument measures (the E', E'' and tan delta figures) a
    smoothed fit also draws +-1 sigma prediction ribbons: the credible sigma
    and the measurement noise the fit ran with, in quadrature. The
    relaxation and spectrum figures measure nothing and get none.
    """

    PRED = '±1σ prediction'
    CRED = '±1σ credible'
    FILE = 'agilus30 (8) master curve 20C.txt'
    N = 20
    ERROR_SCALE = 1.5
    # The fixtures were built at 20%, so the weak fit still hits the cap.
    RELATIVE_ERROR = 0.2

    @classmethod
    def _run(cls, upload, smoothness, **kwargs):
        """update_line_chart, plus the fit it ran and the kwargs it ran on."""
        calls = []

        def record(*args, **kw):
            out = smooth_prony_fit(*args, **kw)
            calls.append((kw, out))
            return out

        with patch('app.trive.chart.smooth_prony_fit', side_effect=record):
            result = update_line_chart(
                upload, number_of_prony=cls.N, smoothness=smoothness,
                fit_settings=True, domain='frequency',
                relative_error=cls.RELATIVE_ERROR, **kwargs,
            )
        kw, (tau_i, E_i, quality) = calls[-1]
        return result, (tau_i, E_i, quality.covariance, kw)

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        upload = upload_init(cls.FILE, 'frequency')
        cls.result, cls.fit = cls._run(upload, 0.3)
        # Weak smoothing: the display cap bites on some points.
        cls.weak, cls.weak_fit = cls._run(upload, 0.004)
        cls.unsmoothed, _ = cls._run(upload, 0.0)
        with patch('app.trive.quality._cholesky_or_none', return_value=None):
            cls.no_cov, cls.no_cov_fit = cls._run(upload, 0.3)
        # Uploaded error columns with two different relative profiles.
        cls.err_upload = dict(upload)
        mag = np.abs(upload['E Storage'] + 1.0j * upload['E Loss'])
        n = len(mag)
        cls.err_upload['E Storage Error'] = mag * np.logspace(-2, -1, n)
        cls.err_upload['E Loss Error'] = mag * np.logspace(-1, -2, n)
        cls.err, cls.err_fit = cls._run(cls.err_upload, 0.3,
                                        error_scale=cls.ERROR_SCALE)

    # --- helpers ---------------------------------------------------------

    @staticmethod
    def _named(fig, name):
        return [t for t in fig.data if t.name == name]

    @staticmethod
    def _prony(fig, xaxis):
        return next(t for t in fig.data if 'Term Prony' in (t.name or '')
                    and t.xaxis == xaxis)

    @staticmethod
    def _by_facet(bands):
        """{(xaxis, yaxis): (lower, upper)} for consecutive edge pairs."""
        return {(bands[k].xaxis, bands[k].yaxis): (bands[k], bands[k + 1])
                for k in range(0, len(bands), 2)}

    @staticmethod
    def _fit_magnitude(x, tau_i, E_i):
        """|E*| of the fitted series at x, straight from the basis."""
        basis = prony_basis(x, tau_i, len(E_i) > len(tau_i))
        curve = basis @ E_i
        return np.abs(curve[:len(x)] + 1.0j * curve[len(x):])

    @staticmethod
    def _profile_the_fit_ran_with(kw):
        """(omega_data, rel_stor, rel_loss) from the fit's own arguments."""
        mag = np.abs(kw['E_stor'] + 1.0j * kw['E_loss'])
        return (kw['omega'], kw['E_stor_std'] * kw['std_scale'] / mag,
                kw['E_loss_std'] * kw['std_scale'] / mag)

    def _check_edges(self, fig, xaxis, yaxis, sigma, log_panel):
        pairs = self._by_facet(self._named(fig, self.PRED))
        self.assertIn((xaxis, yaxis), pairs, 'no prediction ribbon here')
        lower, upper = pairs[(xaxis, yaxis)]
        curve = self._prony(fig, xaxis)
        want_lo, want_hi = TestUpdateLineChartCredibleBands._expected_edges(
            curve.y, sigma, log_panel)
        for edge in (lower, upper):
            np.testing.assert_array_equal(edge.x, curve.x)
        np.testing.assert_allclose(lower.y, want_lo, rtol=1e-9)
        np.testing.assert_allclose(upper.y, want_hi, rtol=1e-9)

    def _check_prediction_ribbons(self, fig, col2_key, col2_log, fit,
                                  profile):
        from app.trive.uncertainty import complex_modulus_noise
        tau_i, E_i, cov = fit[:3]
        pred = self._named(fig, self.PRED)
        self.assertEqual(len(pred), 4, 'expected one ribbon per facet')
        self.assertEqual(sorted(self._by_facet(pred)),
                         [('x', 'y'), ('x2', 'y2')])
        for xaxis, yaxis, key, log_panel in (
                ('x', 'y', 'E Storage', True),
                ('x2', 'y2', col2_key, col2_log)):
            x = np.asarray(self._prony(fig, xaxis).x, dtype=float)
            cred = complex_modulus_sigma(x, tau_i, E_i, cov)[key]
            noise = complex_modulus_noise(x, tau_i, E_i, *profile)[key]
            self._check_edges(fig, xaxis, yaxis, np.hypot(cred, noise),
                              log_panel)

    # --- (1) one prediction ribbon per frequency-domain facet ------------

    def test_complex_figure_has_a_prediction_ribbon_in_each_facet(self):
        self.assertIsNotNone(self.fit[2])
        self._check_prediction_ribbons(
            self.result[0], 'E Loss', True, self.fit,
            self._profile_the_fit_ran_with(self.fit[3]))

    def test_tan_delta_figure_has_a_prediction_ribbon_in_each_facet(self):
        self._check_prediction_ribbons(
            self.result[1], 'tan delta', False, self.fit,
            self._profile_the_fit_ran_with(self.fit[3]))

    def test_cap_applies_to_the_combined_sigma_under_weak_smoothing(self):
        self.assertIsNotNone(self.weak_fit[2])
        profile = self._profile_the_fit_ran_with(self.weak_fit[3])
        self._check_prediction_ribbons(
            self.weak[0], 'E Loss', True, self.weak_fit, profile)
        self._check_prediction_ribbons(
            self.weak[1], 'tan delta', False, self.weak_fit, profile)

    # --- (2) the noise is the noise the fit ran with ---------------------

    def test_relative_error_noise_is_r_times_the_fitted_magnitude(self):
        """Relative Error r (no error columns): the storage facet's sigma is
        exactly hypot(credible, r |E*_fit|)."""
        tau_i, E_i, cov, kw = self.fit
        self.assertEqual(kw['std_scale'], self.RELATIVE_ERROR)
        for fig in self.result[:2]:
            x = np.asarray(self._prony(fig, 'x').x, dtype=float)
            cred = complex_modulus_sigma(x, tau_i, E_i, cov)['E Storage']
            noise = self.RELATIVE_ERROR * self._fit_magnitude(x, tau_i, E_i)
            self._check_edges(fig, 'x', 'y', np.hypot(cred, noise), True)

    def test_uploaded_error_columns_set_the_noise_profile(self):
        """With error columns the profile is column * error_scale / |E*_data|
        at the uploaded frequencies, storage and loss each their own."""
        self.assertIsNotNone(self.err_fit[2])
        up = self.err_upload
        mag = np.abs(up['E Storage'] + 1.0j * up['E Loss'])
        profile = (up['Frequency'],
                   up['E Storage Error'] * self.ERROR_SCALE / mag,
                   up['E Loss Error'] * self.ERROR_SCALE / mag)
        self._check_prediction_ribbons(
            self.err[0], 'E Loss', True, self.err_fit, profile)
        self._check_prediction_ribbons(
            self.err[1], 'tan delta', False, self.err_fit, profile)

    # --- (3) draw order and styling --------------------------------------

    def test_prediction_ribbons_are_drawn_first_then_credible(self):
        for fig in self.result[:2]:
            names = [t.name for t in fig.data]
            self.assertEqual(names[:8], [self.PRED] * 4 + [self.CRED] * 4)
            self.assertFalse(any((n or '').startswith('±1σ')
                                 for n in names[8:]))

    def test_prediction_ribbons_are_styled_as_their_own_legend_entry(self):
        for fig in self.result[:2]:
            pred = self._named(fig, self.PRED)
            cred = self._named(fig, self.CRED)
            for t in pred:
                self.assertEqual(t.mode, 'lines')
                self.assertEqual(t.line.width, 0)
                self.assertEqual(t.hoverinfo, 'skip')
                self.assertEqual(t.legendgroup, self.PRED)
            self.assertEqual([t.showlegend for t in pred].count(True), 1)
            self.assertEqual([t.showlegend for t in cred].count(True), 1)
            experiment = next(t for t in fig.data if t.name == 'Experiment')
            rgb = TestUpdateLineChartCredibleBands._rgb
            for lower, upper in self._by_facet(pred).values():
                self.assertNotEqual(lower.fill, 'tonexty')
                self.assertEqual(upper.fill, 'tonexty')
                self.assertTrue(upper.fillcolor.startswith('rgba('))
                alpha = float(re.findall(r'[\d.]+', upper.fillcolor)[3])
                self.assertAlmostEqual(alpha, 0.25)
                self.assertEqual(rgb(upper.fillcolor),
                                 rgb(experiment.line.color))
                self.assertNotEqual(upper.fillcolor, cred[1].fillcolor)

    def test_prediction_band_contains_the_credible_band(self):
        for result in (self.result, self.err):
            for fig in result[:2]:
                pred = self._by_facet(self._named(fig, self.PRED))
                cred = self._by_facet(self._named(fig, self.CRED))
                self.assertEqual(set(pred), set(cred))
                for facet, (c_lo, c_hi) in cred.items():
                    p_lo, p_hi = pred[facet]
                    p_hi_y = np.asarray(p_hi.y, dtype=float)
                    c_hi_y = np.asarray(c_hi.y, dtype=float)
                    self.assertTrue((p_hi_y >= c_hi_y).all(), facet)
                    self.assertTrue((np.asarray(p_lo.y, dtype=float)
                                     <= np.asarray(c_lo.y, dtype=float))
                                    .all(), facet)
                    # The noise is visible, not lost in the credible sigma.
                    self.assertFalse(np.allclose(p_hi_y, c_hi_y, rtol=1e-3),
                                     facet)

    # --- (4) nothing measured, no prediction -----------------------------

    def test_relaxation_and_spectrum_figures_get_no_prediction_ribbon(self):
        self.assertGreater(len(self._named(self.result[2], self.CRED)), 0)
        for fig in self.result[2:4]:
            self.assertEqual(self._named(fig, self.PRED), [])

    def test_no_covariance_draws_neither_band(self):
        self.assertIsNone(self.no_cov_fit[2])
        for result in (self.unsmoothed, self.no_cov):
            for fig in result[:4]:
                self.assertEqual(self._named(fig, self.PRED), [])
                self.assertEqual(self._named(fig, self.CRED), [])

    # --- (5) serialization -----------------------------------------------

    def test_figures_with_both_bands_serialize_finite(self):
        for result in (self.result, self.weak, self.err):
            for fig in result[:2]:
                data = TestUpdateLineChartCredibleBands._load_strict(
                    fig.to_json())['data']
                traces = [t for t in data if t.get('name') == self.PRED]
                self.assertEqual(len(traces), 4)
                for trace in traces:
                    TestUpdateLineChartCredibleBands._assert_wire_finite(
                        self, trace['y'])


_BANDS = ('±1σ credible', '±1σ prediction')
# Floating-point slack on window membership and on range comparisons.
_RTOL = 1e-9


def _chart_and_fit(upload, N, smoothness):
    """update_line_chart on upload, plus the (tau_i, E_i, quality) it fit."""
    fits = []

    def record(*args, **kwargs):
        out = smooth_prony_fit(*args, **kwargs)
        fits.append(out)
        return out

    with patch('app.trive.chart.smooth_prony_fit', side_effect=record):
        result = update_line_chart(
            upload, number_of_prony=N, smoothness=smoothness,
            fit_settings=True, domain='frequency',
        )
    return result, fits[-1]


def _prony_curve(fig, xaxis='x'):
    """The Prony line on the given x axis (not fig3's spectrum dots)."""
    return next(t for t in fig.data if 'Term Prony' in (t.name or '')
                and t.xaxis == xaxis and t.mode != 'markers')


def _frequency_window(tau_i):
    return 1.0 / np.max(tau_i), 1.0 / np.min(tau_i)


def _time_window(tau_i):
    return np.min(tau_i), np.max(tau_i)


def _ribbon_pairs(fig):
    """[(lower, upper)] per band and facet, in drawing order."""
    groups = {}
    for t in fig.data:
        if t.name in _BANDS:
            groups.setdefault((t.name, t.xaxis), []).append(t)
    return [tuple(pair) for pair in groups.values()]


def _is_log(fig, yaxis):
    return fig.layout['yaxis' + yaxis[1:]].type == 'log'


class TestExtendedPronyCurves(unittest.TestCase):
    """
    The fit runs on the data window only, but the drawn Prony curves and
    their ribbons run one decade past it on each side, on the smoothed and
    unsmoothed paths alike. The spectrum, table and labels are unchanged.
    """

    FILE = 'agilus30 (8) master curve 20C.txt'
    N = 20

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        upload = upload_init(cls.FILE, 'frequency')
        cls.smoothed, cls.smoothed_fit = _chart_and_fit(upload, cls.N, 0.3)
        cls.unsmoothed, cls.unsmoothed_fit = _chart_and_fit(
            upload, cls.N, 0.0)
        cls.runs = ((cls.smoothed, cls.smoothed_fit),
                    (cls.unsmoothed, cls.unsmoothed_fit))

    def _assert_span(self, trace, lo, hi):
        x = np.asarray(trace.x, dtype=float)
        np.testing.assert_allclose([x.min(), x.max()], [lo, hi], rtol=_RTOL)

    def test_frequency_curves_run_one_decade_past_the_window(self):
        """fig1 and fig11 draw the series from 1/(10 max tau) to
        10/min tau in both facets."""
        for result, (tau_i, _, _) in self.runs:
            lo, hi = _frequency_window(tau_i)
            for fig in result[:2]:
                for xaxis in ('x', 'x2'):
                    self._assert_span(_prony_curve(fig, xaxis),
                                      lo / 10, hi * 10)

    def test_relaxation_curve_runs_one_decade_past_the_window(self):
        """fig2 draws E(t) from min tau / 10 to 10 max tau."""
        for result, (tau_i, _, _) in self.runs:
            lo, hi = _time_window(tau_i)
            self._assert_span(_prony_curve(result[2]), lo / 10, hi * 10)

    def test_x_extent_is_the_same_with_smoothing_on_and_off(self):
        """Same file, same N: the drawn x range does not depend on whether
        smoothing is on, and both reach past the window."""
        tau_i = self.smoothed_fit[0]
        np.testing.assert_array_equal(self.unsmoothed_fit[0], tau_i)
        for k, xaxis, (lo, hi) in (
                (0, 'x', _frequency_window(tau_i)),
                (0, 'x2', _frequency_window(tau_i)),
                (1, 'x', _frequency_window(tau_i)),
                (1, 'x2', _frequency_window(tau_i)),
                (2, 'x', _time_window(tau_i))):
            on = np.asarray(_prony_curve(self.smoothed[k], xaxis).x, float)
            off = np.asarray(_prony_curve(self.unsmoothed[k], xaxis).x, float)
            self.assertEqual((on.min(), on.max()), (off.min(), off.max()))
            self.assertLess(on.min(), lo * (1 - _RTOL))
            self.assertGreater(on.max(), hi * (1 + _RTOL))

    def test_ribbons_ride_the_extended_grid(self):
        """Every ribbon edge shares the x of the Prony curve on its axis,
        so it too reaches one decade past the window."""
        result, (tau_i, _, _) = self.runs[0]
        windows = (_frequency_window(tau_i),) * 2 + (_time_window(tau_i),)
        for fig, (lo, hi) in zip(result[:3], windows):
            pairs = _ribbon_pairs(fig)
            self.assertGreater(len(pairs), 0)
            for pair in pairs:
                curve = _prony_curve(fig, pair[0].xaxis)
                for edge in pair:
                    np.testing.assert_array_equal(edge.x, curve.x)
                    self._assert_span(edge, lo / 10, hi * 10)

    def test_ribbon_edges_at_the_extension_ends_are_finite_and_capped(self):
        """At both ends of the extended grid the edges are finite, bracket
        the curve, stay within six decades of it, and are positive on log
        panels."""
        cap = np.exp(_SIGMA_DISPLAY_CAP)
        fig_names = ('fig1', 'fig11', 'fig2')
        for name, fig in zip(fig_names, self.smoothed[:3]):
            for lower, upper in _ribbon_pairs(fig):
                curve = _prony_curve(fig, lower.xaxis)
                log = _is_log(fig, lower.yaxis)
                for end in (0, -1):
                    where = f'{name} {lower.name} {lower.xaxis} end {end}'
                    y = float(curve.y[end])
                    lo, hi = float(lower.y[end]), float(upper.y[end])
                    self.assertTrue(np.isfinite([lo, hi]).all(), where)
                    self.assertLessEqual(lo, y, where)
                    self.assertGreaterEqual(hi, y, where)
                    self.assertLessEqual(hi, y * cap * (1 + _RTOL), where)
                    if log:
                        self.assertGreater(lo, 0.0, where)
                        self.assertGreaterEqual(
                            lo, y / cap * (1 - _RTOL), where)
                    else:
                        self.assertGreaterEqual(lo, 0.0, where)

    def test_spectrum_table_and_labels_are_unchanged(self):
        """No terms exist past the window: fig3's dots sit at tau_i, the
        long-term line spans [min tau, max tau], the table is the fitted
        coefficients and every label counts the decaying terms."""
        for result, (tau_i, E_i, quality) in self.runs:
            self.assertEqual(len(result), 11)
            fig3 = result[3]
            dots = next(t for t in fig3.data
                        if 'Term Prony' in (t.name or '')
                        and t.mode == 'markers')
            np.testing.assert_array_equal(dots.x, tau_i)
            hline = next(t for t in fig3.data
                         if t.name == 'Long-Term Modulus')
            self.assertEqual(tuple(hline.x), (tau_i.min(), tau_i.max()))
            self.assertEqual(
                result[6],
                _build_coef_records(tau_i, E_i, quality.covariance))
            n_nz = np.count_nonzero(E_i[len(E_i) - len(tau_i):])
            labels = {t.name for fig in result[:4] for t in fig.data
                      if 'Term Prony' in (t.name or '')}
            self.assertEqual(labels, {f'{n_nz}-Term Prony'})


class TestExtendedFigureAxisPin(unittest.TestCase):
    """
    Past the window the model heads somewhere uninteresting (E(t) to E_eq,
    E'' down a decade per decade, E' down on a liquid fit), so every axis
    carrying an extended Prony curve has its y range set from what lies
    inside the window: it brackets the in-window curve, data and ribbons
    and does not stretch to the out-of-window tail.
    """

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        agilus = upload_init('agilus30 (8) master curve 20C.txt', 'frequency')
        pmma = upload_init('PMMA_shifted_R10_data.txt', 'frequency')
        # Smoothed: both ribbons, and four nonpositive E'' rows whose
        # negative tan delta the linear panel must still show.
        cls.agilus, cls.agilus_fit = _chart_and_fit(agilus, 20, 0.3)
        # Unsmoothed PMMA: the extended E'' falls to ~0.07, against an
        # in-window minimum of 0.308 (the data) — 0.64 decades of headroom.
        cls.pmma, cls.pmma_fit = _chart_and_fit(pmma, 20, 0.0)
        cls.runs = ((cls.agilus, cls.agilus_fit), (cls.pmma, cls.pmma_fit))
        # Unsmoothed PETMP: some basis dots sit below the in-window curve.
        petmp = upload_init('PETMP-TATATO master curve 55C clean.txt',
                            'frequency')
        cls.petmp, cls.petmp_fit = _chart_and_fit(petmp, 20, 0.0)

    # --- helpers ---------------------------------------------------------

    @staticmethod
    def _governing_axis(fig, yaxis):
        """The layout axis whose range is drawn: a matched axis follows the
        one it matches, so an explicit range there is shared."""
        axis = fig.layout['yaxis' + yaxis[1:]]
        if axis.matches:
            axis = fig.layout['yaxis' + axis.matches[1:]]
        return axis

    def _pinned_range(self, fig, yaxis):
        axis = self._governing_axis(fig, yaxis)
        self.assertIsNotNone(axis.range, f'{yaxis} range is not pinned')
        self.assertIsNot(axis.autorange, True)
        return tuple(float(v) for v in axis.range)

    @staticmethod
    def _in_window(fig, yaxis, lo, hi):
        """y of every trace on yaxis (curve, data, ribbon edges, basis dots)
        at lo <= x <= hi, to within _RTOL; positive values only on a log
        axis."""
        log = _is_log(fig, yaxis)
        values = []
        for t in fig.data:
            if t.yaxis != yaxis:
                continue
            x = np.asarray(t.x, dtype=float)
            y = np.asarray(t.y, dtype=float)
            keep = ((x >= lo * (1 - _RTOL)) & (x <= hi * (1 + _RTOL))
                    & np.isfinite(y))
            if log:
                keep &= y > 0
            values.append(y[keep])
        return np.concatenate(values)

    def _assert_brackets(self, fig, yaxis, lo, hi, where):
        r0, r1 = self._pinned_range(fig, yaxis)
        values = self._in_window(fig, yaxis, lo, hi)
        self.assertGreater(len(values), 0, where)
        if _is_log(fig, yaxis):
            vmin, vmax = np.log10(values.min()), np.log10(values.max())
        else:
            vmin, vmax = values.min(), values.max()
        slack = _RTOL * max(1.0, abs(vmin), abs(vmax))
        self.assertLessEqual(r0, vmin + slack, where)
        self.assertGreaterEqual(r1, vmax - slack, where)

    # --- bracketing --------------------------------------------------------

    def test_complex_figure_ranges_bracket_the_in_window_content(self):
        for result, (tau_i, _, _) in self.runs:
            lo, hi = _frequency_window(tau_i)
            for yaxis in ('y', 'y2'):
                self._assert_brackets(result[0], yaxis, lo, hi,
                                      f'fig1 {yaxis}')

    def test_tan_delta_figure_ranges_bracket_the_in_window_content(self):
        """The G Storage panel is log (range in log10 units), tan delta linear."""
        for result, (tau_i, _, _) in self.runs:
            lo, hi = _frequency_window(tau_i)
            fig11 = result[1]
            self.assertTrue(_is_log(fig11, 'y'))
            self.assertFalse(_is_log(fig11, 'y2'))
            for yaxis in ('y', 'y2'):
                self._assert_brackets(fig11, yaxis, lo, hi,
                                      f'fig11 {yaxis}')

    def test_relaxation_figure_range_brackets_the_in_window_content(self):
        for result, (tau_i, _, _) in self.runs:
            lo, hi = _time_window(tau_i)
            self._assert_brackets(result[2], 'y', lo, hi, 'fig2 y')

    def test_relaxation_range_brackets_the_basis_dots(self):
        """The basis overlay sits at the tau_i, inside the window by
        definition, so fig2's range keeps every positive dot in view."""
        fig2 = self.petmp[2]
        dots = next(t for t in fig2.data if 'Term Basis' in (t.name or ''))
        y = np.asarray(dots.y, dtype=float)
        y = np.log10(y[y > 0])
        r0, r1 = self._pinned_range(fig2, 'y')
        self.assertLessEqual(r0, y.min())
        self.assertGreaterEqual(r1, y.max())

    def test_range_keeps_a_data_point_an_ulp_outside_the_window(self):
        """The window comes from 1/omega of the data extremes, so an end
        point may land a rounding error outside it; within _RTOL it is
        still inside, and the range must still show it."""
        tau_i = np.logspace(-3.0, 3.0, 13)
        E_i = np.concatenate(([1e5], np.full(13, 1e6)))
        lo, hi = _frequency_window(tau_i)
        for edge in ('low', 'high'):
            with self.subTest(edge):
                data = compute_complex(tau_i, E_i, num_pts=60)
                row = 0 if edge == 'low' else len(data) - 1
                x = lo * (1 - 1e-12) if edge == 'low' else hi * (1 + 1e-12)
                # Three decades past the rest of the storage values.
                y = (data['E Storage'].min() / 1e3 if edge == 'low'
                     else data['E Storage'].max() * 1e3)
                data.loc[row, 'Frequency'] = x
                data.loc[row, 'E Storage'] = y
                fig1, fig11 = _build_complex_figures(data, tau_i, E_i, 13)
                for name, fig in (('fig1', fig1), ('fig11', fig11)):
                    r0, r1 = self._pinned_range(fig, 'y')
                    self.assertLessEqual(r0, np.log10(y), name)
                    self.assertGreaterEqual(r1, np.log10(y), name)

    def test_tan_delta_ticks_stay_on_the_right_with_the_pinned_range(self):
        for result, _ in self.runs:
            fig11 = result[1]
            self.assertTrue(fig11.layout.yaxis2.showticklabels)
            self.assertEqual(fig11.layout.yaxis2.side, 'right')
            self.assertGreater(fig11.layout.legend.x, 1.02)

    # --- exclusion ---------------------------------------------------------

    def test_relaxation_range_ignores_the_decaying_tail(self):
        """With no equilibrium modulus (clamped to zero, or absent) E(t)
        heads to zero past max tau; the range bottom stays above where it
        ends up."""
        tau_i = np.logspace(-3.0, 3.0, 13)
        for label, E_i in (
                ('clamped', np.concatenate(([0.0], np.full(13, 1e6)))),
                ('liquid', np.full(13, 1e6))):
            with self.subTest(label):
                fig2, _ = _build_relaxation_figures(tau_i, E_i, 13, True)
                drawn = np.asarray(_prony_curve(fig2).y, dtype=float)
                inside = self._in_window(fig2, 'y', *_time_window(tau_i))
                self.assertGreater(drawn.min(), 0.0)
                self.assertLess(drawn.min(), inside.min() / 100)
                r0, _ = self._pinned_range(fig2, 'y')
                self.assertGreater(10 ** r0, drawn.min())

    def test_loss_range_ignores_the_high_frequency_tail(self):
        """PMMA, unsmoothed: the extended E'' falls below anything in the
        window, and the E'' panel's range does not follow it."""
        tau_i = self.pmma_fit[0]
        fig1 = self.pmma[0]
        drawn = np.asarray(_prony_curve(fig1, 'x2').y, dtype=float)
        inside = self._in_window(fig1, 'y2', *_frequency_window(tau_i))
        self.assertLess(drawn.min(), inside.min() / 2)
        r0, _ = self._pinned_range(fig1, 'y2')
        self.assertGreater(10 ** r0, drawn.min())

    def test_storage_range_ignores_a_liquid_low_frequency_tail(self):
        """With no equilibrium modulus (clamped to zero, or absent) E'
        falls as omega^2 past the low-frequency edge; neither figure's E'
        range follows it."""
        tau_i = np.logspace(-3.0, 3.0, 13)
        lo, hi = _frequency_window(tau_i)
        for label, E_i in (
                ('clamped', np.concatenate(([0.0], np.full(13, 1e6)))),
                ('liquid', np.full(13, 1e6))):
            with self.subTest(label):
                _, fig3 = _build_relaxation_figures(tau_i, E_i, 13, True)
                self.assertNotIn('Long-Term Modulus',
                                 [t.name for t in fig3.data])
                data = compute_complex(tau_i, E_i, num_pts=60)
                fig1, fig11 = _build_complex_figures(data, tau_i, E_i, 13)
                for name, fig in (('fig1', fig1), ('fig11', fig11)):
                    curve = _prony_curve(fig, 'x')
                    x = np.asarray(curve.x, dtype=float)
                    y = np.asarray(curve.y, dtype=float)
                    self.assertLess(x[np.argmin(y)], lo)
                    self.assertLess(y.min(),
                                    self._in_window(fig, 'y', lo, hi).min()
                                    / 10)
                    self._assert_brackets(fig, 'y', lo, hi, f'{name} y')
                    r0, _ = self._pinned_range(fig, 'y')
                    self.assertGreater(10 ** r0, y.min(), name)
                self._assert_brackets(fig1, 'y2', lo, hi, 'fig1 y2')


class TestUpdateLineChartTemperaturePronyTerms(unittest.TestCase):
    """
    A request without a grid size (number_of_prony None) has the server
    size the grid from the span of the curve the fit sees: the master curve
    the ω-T transform produces, or the file's own frequencies. A request
    that carries a size is fitted at that size as given.
    """

    # Short ramp, in the spirit of the bundled 1 Hz temperature files (13 and 19
    # rows): far too few points to carry 100 Prony terms.
    SHORT_RAMP = {
        'Temperature': np.linspace(0.0, 80.0, 13),
        'E Storage': np.linspace(1000.0, 10.0, 13),
        'E Loss': np.full(13, 50.0),
    }

    def _run(self, number_of_prony, data=None, **kwargs):
        return update_line_chart(
            data if data is not None else self.SHORT_RAMP,
            number_of_prony=number_of_prony, smoothness=0.1,
            fit_settings=False, domain='temperature',
            shift_model='manual', shiftData=_shift_table(),
            **kwargs,
        )

    @staticmethod
    def _spy():
        return patch(
            'app.trive.chart.smooth_prony_fit',
            return_value=(np.array([1.0]), np.array([1.0]),
                          _FitQuality(1.0, 2.0, 3.0)),
        )

    @staticmethod
    def _quality_readouts(fig):
        return [a.text for a in fig.layout.annotations
                if a.text and 'lower is better' in a.text]

    def test_omitted_size_is_sized_from_the_transformed_span(self):
        with self._spy() as spy:
            self._run(None)
        N = spy.call_args.kwargs['N']
        omega = spy.call_args.kwargs['omega']
        self.assertLess(N, 100)
        self.assertEqual(N, prony_terms_for_span(omega))

    def test_lower_request_is_honored_unchanged(self):
        # The ceiling must not become a replacement: turning the term count
        # down is still the user's call in this domain.
        with self._spy() as spy:
            self._run(4)
        self.assertEqual(spy.call_args.kwargs['N'], 4)

    def test_short_ramp_at_the_default_still_reports_a_misfit(self):
        # Regression: at N = 100 the series carried more parameters than a
        # 13-row ramp has residuals, so chi-squared had no degrees of freedom,
        # _prony_fit_quality returned None for it, and _annotate_fit_quality
        # dropped it — the readout showed curvature and surprisal only.
        fig1, fig11 = self._run(None)[:2]
        for fig in (fig1, fig11):
            readouts = self._quality_readouts(fig)
            self.assertEqual(len(readouts), 1)
            self.assertIn('χ²/ν', readouts[0])

    def test_size_sent_is_fitted_as_given(self):
        """A temperature fit sent a grid size runs with it, even above the
        span-sized count."""
        with self._spy() as spy:
            self._run(50)
        omega = spy.call_args.kwargs['omega']
        self.assertGreater(50, prony_terms_for_span(omega))
        self.assertEqual(spy.call_args.kwargs['N'], 50)

    def test_frequency_domain_omitted_size_is_sized_from_the_span(self):
        """Without a grid size the frequency domain sizes the grid from the
        span of the file's own frequencies, as in the temperature domain."""
        # 4 decades on 30 rows: the span count (12) sits below the row
        # ceiling (29), so the span rule is what decides it.
        freq_data = {
            'Frequency': np.logspace(-2, 2, 30),
            'E Storage': np.linspace(1000.0, 10.0, 30),
            'E Loss': np.full(30, 50.0),
        }
        with self._spy() as spy:
            update_line_chart(
                freq_data, number_of_prony=None, smoothness=0.1,
                fit_settings=False, domain='frequency',
            )
        N = spy.call_args.kwargs['N']
        omega = spy.call_args.kwargs['omega']
        self.assertEqual(N, prony_terms_for_span(omega))
        self.assertEqual(N, 12)

    def test_frequency_domain_request_is_untouched(self):
        # The client already sizes the series from the file itself there, so an
        # explicit term count is passed through as given.
        freq_data = {
            'Frequency': np.logspace(-2, 2, 13),
            'E Storage': np.linspace(1000.0, 10.0, 13),
            'E Loss': np.full(13, 50.0),
        }
        with self._spy() as spy:
            update_line_chart(
                freq_data, number_of_prony=100, smoothness=0.1,
                fit_settings=False, domain='frequency',
            )
        self.assertEqual(spy.call_args.kwargs['N'], 100)


class TestUpdateLineChartMaxProny(unittest.TestCase):
    """
    The tenth element is max_prony, the term count the fitted master curve
    can carry (reduction.prony_rank_limit on the fit's own arrays), or None
    on the temperature preview path where no master curve exists.
    """

    @staticmethod
    def _debye(n=120):
        omega = np.logspace(0.0, 4.0, n)
        E_stor = 1e3 + 1e6 * omega ** 2 / (1 + omega ** 2)
        E_loss = 1e6 * omega / (1 + omega ** 2) + 1e2
        return {'Frequency': omega, 'E Storage': E_stor, 'E Loss': E_loss}

    def _run_with_spy(self, data, domain, **kwargs):
        """Run update_line_chart; return (result, rank limit recomputed on
        exactly the arrays and std_scale the fit was handed)."""
        with patch('app.trive.chart.smooth_prony_fit',
                   wraps=smooth_prony_fit) as spy:
            result = update_line_chart(
                data, number_of_prony=8, smoothness=0.1,
                fit_settings=False, domain=domain, **kwargs,
            )
        fit = spy.call_args.kwargs
        expected = reduction.prony_rank_limit(
            fit['omega'], fit['E_stor'], fit['E_loss'],
            fit['E_stor_std'], fit['E_loss_std'],
            std_scale=fit['std_scale'],
        )
        return result, expected

    def test_frequency_upload_reports_the_fit_curve_limit(self):
        result, expected = self._run_with_spy(self._debye(), 'frequency')
        self.assertEqual(len(result), 11)
        self.assertIs(type(result[9]), int)
        self.assertEqual(result[9], expected)

    def test_upload_error_column_shapes_the_limit(self):
        # The probe weights rows by the upload's own sigma, as the fit does;
        # this column's shape moves the count off the |E*| default.
        data = self._debye()
        modulus = np.abs(data['E Storage'] + 1.0j * data['E Loss'])
        data['Error'] = modulus * np.logspace(0.0, 4.0, len(modulus))
        result, expected = self._run_with_spy(data, 'frequency')
        self.assertEqual(result[9], expected)
        default = reduction.prony_rank_limit(
            data['Frequency'], data['E Storage'], data['E Loss'],
            modulus, modulus)
        self.assertNotEqual(result[9], default)

    def test_temperature_upload_reports_the_master_curve_limit(self):
        T = np.linspace(0.0, 80.0, 30)
        data = {
            'Temperature': T,
            'E Storage': np.linspace(1000.0, 10.0, len(T)),
            'E Loss': np.full(len(T), 50.0),
        }
        result, expected = self._run_with_spy(
            data, 'temperature',
            shift_model='manual', shiftData=_shift_table(),
        )
        self.assertIs(type(result[9]), int)
        self.assertEqual(result[9], expected)

    def test_temperature_preview_reports_none(self):
        T = np.linspace(0.0, 80.0, 30)
        data = {
            'Temperature': T,
            'E Storage': np.linspace(1000.0, 10.0, len(T)),
            'E Loss': np.full(len(T), 50.0),
        }
        result = update_line_chart(
            data, number_of_prony=8, smoothness=0.1,
            fit_settings=False, domain='temperature',
        )
        self.assertEqual(len(result), 11)
        self.assertIsNone(result[9])


class TestUpdateLineChartValidation(unittest.TestCase):
    """
    Validation paths in update_line_chart.

    uploadData is contractually the output of upload_init() — a dict with
    canonical keys for the chosen domain mapped to 1-D float ndarrays. Tests
    here exercise the user-fixable validation paths (ValueError → HTTP 400
    via the Flask route) and the contract assertions (AssertionError → HTTP
    500 — only reachable via a server bug).
    """

    @staticmethod
    def _freq(f, s, l):
        return {'Frequency': np.asarray(f, float),
                'E Storage': np.asarray(s, float),
                'E Loss':    np.asarray(l, float)}

    @staticmethod
    def _temp(T, s, l):
        return {'Temperature': np.asarray(T, float),
                'E Storage':   np.asarray(s, float),
                'E Loss':      np.asarray(l, float)}

    def _call(self, data, **kw):
        return update_line_chart(
            data, number_of_prony=5, smoothness=0.1, fit_settings=True, **kw,
        )

    def test_empty_data_raises_value_error(self):
        with self.assertRaisesRegex(ValueError, 'no data rows'):
            self._call(self._freq([], [], []), domain='frequency')

    def test_nan_in_data_raises_value_error(self):
        bad = self._freq([1.0, 2.0, 3.0], [100.0, np.nan, 300.0], [10.0, 20.0, 30.0])
        with self.assertRaisesRegex(ValueError, 'non-finite'):
            self._call(bad, domain='frequency')

    def test_inf_in_data_raises_value_error(self):
        bad = self._freq([1.0, 2.0, 3.0], [100.0, 200.0, 300.0], [10.0, np.inf, 30.0])
        with self.assertRaisesRegex(ValueError, 'non-finite'):
            self._call(bad, domain='frequency')

    def test_zero_frequency_raises_value_error(self):
        bad = self._freq([0.0, 1.0, 10.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        with self.assertRaisesRegex(ValueError, 'Frequency.*positive'):
            self._call(bad, domain='frequency')

    def test_negative_frequency_raises_value_error(self):
        bad = self._freq([-1.0, 1.0, 10.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        with self.assertRaisesRegex(ValueError, 'Frequency.*positive'):
            self._call(bad, domain='frequency')

    # --- optional error columns must be strictly positive -------------------
    # They divide the residuals as 1/sigma weights, so a zero blows up the
    # weighted design matrix and a negative is silently meaningless.

    def test_zero_shared_error_column_raises_value_error(self):
        bad = self._freq([1.0, 2.0, 3.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad['Error'] = np.asarray([1.0, 0.0, 3.0], float)
        with self.assertRaisesRegex(ValueError, "'Error'.*positive"):
            self._call(bad, domain='frequency')

    def test_negative_shared_error_column_raises_value_error(self):
        # Accepted silently before this check: the squared residual is
        # sign-invariant, so a negative sigma fits without complaint.
        bad = self._freq([1.0, 2.0, 3.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad['Error'] = np.asarray([1.0, -2.0, 3.0], float)
        with self.assertRaisesRegex(ValueError, "'Error'.*positive"):
            self._call(bad, domain='frequency')

    def test_zero_storage_error_column_names_that_column(self):
        # upload_init's keys stay E-named; the message uses the G name the
        # Uploaded Data table shows for the same column.
        bad = self._freq([1.0, 2.0, 3.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad['E Storage Error'] = np.asarray([5.0, 0.0, 15.0], float)
        bad['E Loss Error'] = np.asarray([0.5, 1.0, 1.5], float)
        with self.assertRaisesRegex(ValueError, "'G Storage Error'.*positive"):
            self._call(bad, domain='frequency')

    def test_zero_loss_error_column_names_that_column(self):
        # Mirrors the above so the loop can't be shown to short-circuit on the
        # first error column it inspects.
        bad = self._freq([1.0, 2.0, 3.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad['E Storage Error'] = np.asarray([5.0, 10.0, 15.0], float)
        bad['E Loss Error'] = np.asarray([0.5, 0.0, 1.5], float)
        with self.assertRaisesRegex(ValueError, "'G Loss Error'.*positive"):
            self._call(bad, domain='frequency')

    def test_positive_error_columns_pass_validation(self):
        # Negative control: the new check must not over-reject valid files.
        ok = self._freq([1.0, 2.0, 3.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        ok['E Storage Error'] = np.asarray([5.0, 10.0, 15.0], float)
        ok['E Loss Error'] = np.asarray([0.5, 1.0, 1.5], float)
        self.assertEqual(len(self._call(ok, domain='frequency')), 11)

    def test_temperature_domain_zero_error_raises_value_error(self):
        # A shift table that reaches every row, so the shift path runs.
        bad = self._temp([10.0, 25.0, 40.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad['Error'] = np.asarray([1.0, 0.0, 3.0], float)
        with self.assertRaisesRegex(ValueError, "'Error'.*positive"):
            self._call(bad, domain='temperature',
                       shift_model='manual', shiftData=_shift_table())

    def test_temperature_domain_zero_error_raises_before_shift_param_shortcut(self):
        # With no shift params the temperature branch returns placeholder
        # figures early, never reaching the fit. The check must still fire, which
        # pins it ahead of that shortcut rather than beside the sigma lookup.
        bad = self._temp([10.0, 25.0, 40.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad['Error'] = np.asarray([1.0, 0.0, 3.0], float)
        with self.assertRaisesRegex(ValueError, "'Error'.*positive"):
            self._call(bad, domain='temperature')

    def test_wrong_uploadData_keys_raises_assertion(self):
        # Server-bug class: uploadData doesn't match upload_init's contract.
        bad = {'Frequency': np.array([1.0, 2.0, 3.0])}
        with self.assertRaises(AssertionError):
            self._call(bad, domain='frequency')

    def test_unknown_domain_raises_assertion(self):
        # Server-bug class: frontend only ever sends 'frequency' or 'temperature'.
        ok = self._freq([1.0, 2.0, 3.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        with self.assertRaises(AssertionError):
            self._call(ok, domain='bogus')

    def test_shiftdata_positional_length_mismatch_raises_value_error(self):
        # Legacy positional shiftData (no Temperature column) still requires the
        # row count to match. With a Temperature column it would instead
        # interpolate onto the data temperatures (see test_shift_factors).
        temp = self._temp([0.0, 25.0, 50.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad_shift = {'a_T': [1.0, 1.0]}
        with self.assertRaisesRegex(ValueError, 'row'):
            self._call(temp, domain='temperature', shiftData=bad_shift)

    def test_shiftdata_missing_a_T_raises_assertion(self):
        # Server-bug class: upload_init(..., 'shift') always produces an 'a_T' key,
        # so a missing one means someone constructed shiftData by hand.
        temp = self._temp([0.0, 25.0, 50.0], [100.0, 200.0, 300.0], [10.0, 20.0, 30.0])
        bad_shift = {'Temperature': [0.0, 25.0, 50.0], 'wrong_key': [1.0, 1.0, 1.0]}
        with self.assertRaises(AssertionError):
            self._call(temp, domain='temperature', shiftData=bad_shift)


class TestUpdateLineChartErrorColumns(unittest.TestCase):
    """update_line_chart should pass E_stor_std/E_loss_std from the uploadData
    error columns when present, else fall back to relative_error*|E*|."""

    @staticmethod
    def _freq_data(extras=None):
        d = {
            'Frequency': np.array([1.0, 2.0, 3.0]),
            'E Storage': np.array([100.0, 200.0, 300.0]),
            'E Loss':    np.array([10.0, 20.0, 30.0]),
        }
        if extras:
            d.update(extras)
        return d

    def _spy(self):
        # Return a minimal valid fit result so downstream figure builders run.
        # update_line_chart asks for return_fit_quality, hence the third element.
        spy_target = patch(
            'app.trive.chart.smooth_prony_fit',
            return_value=(np.array([1.0]), np.array([1.0]),
                          _FitQuality(1.0, 2.0, 3.0)),
        )
        return spy_target

    def test_per_modulus_error_columns_flow_into_smooth_prony_fit(self):
        stor_err = np.array([5.0, 10.0, 15.0])
        loss_err = np.array([0.5, 1.0, 1.5])
        data = self._freq_data({
            'E Storage Error': stor_err,
            'E Loss Error':    loss_err,
        })
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='frequency',
            )
        kwargs = spy.call_args.kwargs
        np.testing.assert_array_equal(kwargs['E_stor_std'], stor_err)
        np.testing.assert_array_equal(kwargs['E_loss_std'], loss_err)

    def test_shared_error_column_flows_into_both_std_kwargs(self):
        err = np.array([1.0, 2.0, 3.0])
        data = self._freq_data({'Error': err})
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='frequency',
            )
        kwargs = spy.call_args.kwargs
        np.testing.assert_array_equal(kwargs['E_stor_std'], err)
        np.testing.assert_array_equal(kwargs['E_loss_std'], err)

    def test_no_error_columns_falls_back_to_default_relative_error(self):
        data = self._freq_data()
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='frequency',
            )
        kwargs = spy.call_args.kwargs
        expected = (np.abs(data['E Storage'] + 1.0j * data['E Loss'])
                    * RELATIVE_ERROR_DEFAULT)
        # The factor rides in std_scale rather than the array, so the sigma the
        # fit actually sees is the product. Asserting the product keeps this
        # test about the weighting rather than about where the factor is held.
        np.testing.assert_allclose(
            kwargs['E_stor_std'] * kwargs['std_scale'], expected)
        np.testing.assert_allclose(
            kwargs['E_loss_std'] * kwargs['std_scale'], expected)

    def test_relative_error_kwarg_scales_fallback(self):
        data = self._freq_data()
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='frequency',
                relative_error=0.5,
            )
        kwargs = spy.call_args.kwargs
        expected = np.abs(data['E Storage'] + 1.0j * data['E Loss']) * 0.5
        np.testing.assert_allclose(
            kwargs['E_stor_std'] * kwargs['std_scale'], expected)
        np.testing.assert_allclose(
            kwargs['E_loss_std'] * kwargs['std_scale'], expected)
        # The array itself must stay free of the factor — that is what lets two
        # relative-error moves share a reduction.
        np.testing.assert_allclose(
            kwargs['E_stor_std'],
            np.abs(data['E Storage'] + 1.0j * data['E Loss']))

    def test_error_columns_leave_std_scale_at_one(self):
        # relative_error is meaningless when the file supplies sigma, so the
        # factor must not leak into std_scale and rescale the user's own errors.
        data = self._freq_data({'Error': np.array([1.0, 2.0, 3.0])})
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='frequency', relative_error=0.5,
            )
        self.assertEqual(spy.call_args.kwargs['std_scale'], 1.0)

    def test_error_scale_kwarg_rides_in_std_scale_with_columns(self):
        # The scale must ride in std_scale rather than the array, so every
        # move of the Error Scale widget shares one cached reduction — the
        # same trick relative_error uses on the no-columns path.
        err = np.array([1.0, 2.0, 3.0])
        data = self._freq_data({'Error': err})
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='frequency', error_scale=2.0,
            )
        kwargs = spy.call_args.kwargs
        self.assertEqual(kwargs['std_scale'], 2.0)
        np.testing.assert_array_equal(kwargs['E_stor_std'], err)
        np.testing.assert_array_equal(kwargs['E_loss_std'], err)

    def test_error_scale_ignored_without_columns(self):
        # The mirror of test_error_columns_leave_std_scale_at_one: with no
        # columns the widget is in Relative Error mode, and the scale value
        # (sent on every request regardless) must not touch the fallback.
        data = self._freq_data()
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='frequency',
                relative_error=0.5, error_scale=3.0,
            )
        self.assertEqual(spy.call_args.kwargs['std_scale'], 0.5)

    def test_temperature_per_modulus_error_columns_flow_through_tts(self):
        """The sweep's rows reach the fit in master-curve order, ascending
        a_T, each with its own moduli and its own two errors."""
        # Neither the upload's order nor its reverse is the fit's, which is
        # 40, 25, 10 C.
        data = {
            'Temperature': np.array([25.0, 10.0, 40.0]),
            'E Storage': np.array([200.0, 100.0, 300.0]),
            'E Loss': np.array([20.0, 10.0, 30.0]),
            'E Storage Error': np.array([10.0, 5.0, 15.0]),
            'E Loss Error': np.array([1.0, 0.5, 1.5]),
        }
        with self._spy() as spy:
            update_line_chart(
                data, number_of_prony=5, smoothness=0.1,
                fit_settings=False, domain='temperature',
                shift_model='manual', shiftData=_shift_table(),
            )
        fit = spy.call_args.kwargs
        # The table's log10 a_T is 6 - 0.12 (T + 20), shifted here from the
        # default measurement frequency.
        np.testing.assert_allclose(np.log10(fit['omega'] / 6.2832),
                                   [-1.2, 0.6, 2.4])
        for key, want in (('E_stor', [300.0, 200.0, 100.0]),
                          ('E_loss', [30.0, 20.0, 10.0]),
                          ('E_stor_std', [15.0, 10.0, 5.0]),
                          ('E_loss_std', [1.5, 1.0, 0.5])):
            with self.subTest(key):
                np.testing.assert_array_equal(fit[key], want)


class TestUpdateLineChartPlotDecimation(unittest.TestCase):
    """Plot-trace thinning for oversized uploads: figures shrink and carry a
    notice; the fit and coefficient table still use every row."""

    N_LARGE = 5001  # > _PLOT_MAX_POINTS, indivisible spacing

    @staticmethod
    def _frequency_upload(n_rows):
        # Peaked Prony source sampled densely — a miniature of the broadband
        # chirp master curves that motivated the thinning.
        tau = np.logspace(-4.0, 4.0, 9)
        E_input = np.concatenate(
            ([1e6], np.exp(-(np.log10(tau)) ** 2 / 4.0) * 1e9))
        df = compute_complex(tau, E_input, num_pts=n_rows)
        return {
            'Frequency': df['Frequency'].to_numpy(),
            'E Storage': df['E Storage'].to_numpy(),
            'E Loss': df['E Loss'].to_numpy(),
        }

    @staticmethod
    def _experiment_lengths(fig):
        return [len(t.x) for t in fig.data if t.name == 'Experiment']

    @staticmethod
    def _decimation_notices(fig):
        return [a.text for a in fig.layout.annotations
                if a.text and 'decimated by' in a.text]

    @staticmethod
    def _quality_readouts(fig):
        return [a.text for a in fig.layout.annotations
                if a.text and 'lower is better' in a.text]

    @classmethod
    def setUpClass(cls):
        cls.uploadData = cls._frequency_upload(cls.N_LARGE)
        # shift_model is required for fig4/fig41 to be built at all; the
        # decimation assertions below cover them, so ask for the transform.
        cls.result = update_line_chart(
            cls.uploadData, number_of_prony=10, smoothness=0.0,
            fit_settings=False, domain='frequency',
            shift_model='manual', shiftData=_shift_table(),
        )

    def _assert_thinned_across(self, fig, every_x):
        """Each Experiment trace has at most _PLOT_MAX_POINTS points, starts
        and ends where every_x does and skips at most two rows at a time,
        as thinning 5001 rows evenly to 2000 points must."""
        every_x = np.sort(every_x)
        traces = [t for t in figure_json(fig)['data']
                  if t.get('name') == 'Experiment']
        self.assertEqual(len(traces), 2)
        for trace in traces:
            x = np.sort(trace_x(trace))
            self.assertLessEqual(len(x), _PLOT_MAX_POINTS)
            np.testing.assert_allclose(x[[0, -1]], every_x[[0, -1]],
                                       rtol=1e-9)
            rows = np.interp(x, every_x, np.arange(len(every_x)))
            np.testing.assert_allclose(rows, np.round(rows), atol=1e-3)
            self.assertLessEqual(np.round(np.diff(rows)).max(), 3)

    def test_large_upload_experiment_traces_are_thinned(self):
        """Every experiment trace is thinned evenly across the whole range,
        from the upload's first row to its last."""
        fig1, fig11, _, _, fig4, fig41, _, _, _, _, _ = self.result
        frequency = self.uploadData['Frequency']
        # Where _shift_table's log10 a_T, 6 - 0.12 (T + 20), is log10 of w
        # over the default measurement frequency.
        temperature = (6.0 - np.log10(frequency / 6.2832)) / 0.12 - 20.0
        for fig, every_x in ((fig1, frequency), (fig11, frequency),
                             (fig4, temperature), (fig41, temperature)):
            self._assert_thinned_across(fig, every_x)

    def test_prony_model_traces_untouched(self):
        # The model overlay comes from compute_complex(num_pts=1000), not from
        # the experiment rows, so thinning must not alter it.
        fig1 = self.result[0]
        model_lengths = [len(t.x) for t in fig1.data if 'Term Prony' in t.name]
        self.assertEqual(model_lengths, [1000, 1000])

    def test_figures_carry_decimation_notice_with_percentage(self):
        fig1, fig11, _, _, fig4, fig41, _, _, _, _, _ = self.result
        expected_pct = int(round(100.0 * (1 - _PLOT_MAX_POINTS / self.N_LARGE)))
        for fig in (fig1, fig11, fig4, fig41):
            notices = self._decimation_notices(fig)
            self.assertEqual(len(notices), 1)
            self.assertIn('too many data points', notices[0])
            self.assertIn(f'{expected_pct}%', notices[0])

    def test_complex_figures_carry_fit_quality_readout(self):
        # The two figures that overlay the fit on the data get the scores; the
        # temperature-domain visualizations, which show no fit, do not.
        fig1, fig11, _, _, fig4, fig41, _, _, _, _, _ = self.result
        for fig in (fig1, fig11):
            readouts = self._quality_readouts(fig)
            self.assertEqual(len(readouts), 1)
            self.assertIn('χ²/ν', readouts[0])
            self.assertIn('lower is better', readouts[0])
        for fig in (fig4, fig41):
            self.assertEqual(self._quality_readouts(fig), [])

    def test_misfit_readout_is_the_fits_reduced_chi_squared(self):
        """The misfit shown is the squared residuals of the coefficient
        table's series over every row, in units of the 1% error, per degree
        of freedom: 2 x 5001 residuals less 10 terms and the plateau."""
        up = self.uploadData
        storage, loss = _series_moduli(self.result[6], up['Frequency'])
        sigma = 0.01 * np.hypot(up['E Storage'], up['E Loss'])
        chi2 = np.sum(((storage - up['E Storage']) / sigma) ** 2
                      + ((loss - up['E Loss']) / sigma) ** 2)
        want = chi2 / (2 * self.N_LARGE - 11)
        for fig in self.result[:2]:
            (readout,) = self._quality_readouts(fig)
            shown = re.search(r'misfit \(χ²/ν\) = (\S+)', readout).group(1)
            # Three significant digits are shown.
            np.testing.assert_allclose(float(shown), want, rtol=6e-3)

    @staticmethod
    def _notices(fig):
        return [a for a in fig.layout.annotations
                if a.text and ('decimated by' in a.text or 'lower is better' in a.text)]

    def test_decimation_and_quality_notices_do_not_share_a_row(self):
        # Both strings are long — the decimation notice runs 86 characters and
        # the readout over 100 — so each crosses the middle of the plot on its
        # own. Anchoring one left and the other right on a single row is not
        # enough to keep them apart; they have to stack.
        fig1, fig11 = self.result[0], self.result[1]
        for fig in (fig1, fig11):
            notices = self._notices(fig)
            self.assertEqual(len(notices), 2, msg='expected both notices')
            self.assertEqual(
                len({a.y for a in notices}), 2,
                msg='decimation notice and fit-quality readout share a row',
            )

    def test_fit_quality_sits_below_the_decimation_notice(self):
        # The readout is the number a user watches while dragging the sliders,
        # so it takes the row nearest the plot and the decimation notice — which
        # says the same thing on every move — stacks above it.
        fig1 = self.result[0]
        quality = [a for a in self._notices(fig1) if 'lower is better' in a.text][0]
        decimation = [a for a in self._notices(fig1) if 'decimated by' in a.text][0]
        self.assertLess(quality.y, decimation.y)

    def test_notices_are_right_aligned(self):
        # Ragged left, flush right: the readout's numbers change width from fit
        # to fit, and anchoring right keeps that from shifting the block.
        for fig in (self.result[0], self.result[1], self.result[4]):
            for a in self._notices(fig):
                self.assertEqual(a.xanchor, 'right')
                self.assertEqual(a.x, 1.0)

    def test_lone_notice_stays_on_the_bottom_row(self):
        # The temperature figures carry the decimation notice with no readout
        # beside it. Stacking must not push a solitary note up into the margin
        # and leave an empty row under it.
        fig1, fig4 = self.result[0], self.result[4]
        lone = self._notices(fig4)
        self.assertEqual(len(lone), 1)
        self.assertEqual(lone[0].y, min(a.y for a in self._notices(fig1)))

    def test_stacking_makes_headroom_for_the_upper_row(self):
        # A second row sits higher above the plot than plotly express's default
        # 60px top margin leaves room for, so it would be clipped without more.
        # The class fixture's fig1 stacks two rows (decimation + quality
        # readout); a small upload's fig1 carries the quality readout alone.
        one_row = update_line_chart(
            self._frequency_upload(200), number_of_prony=5, smoothness=0.0,
            fit_settings=False, domain='frequency',
        )[0]
        self.assertGreater(self.result[0].layout.margin.t,
                           one_row.layout.margin.t)

    def test_quality_readout_omits_posterior_when_unsmoothed(self):
        # setUpClass fits with smoothness=0, so there is no posterior over the
        # smoothing weight and only the misfit should be shown. The NNLS active
        # set also leaves exact zeros, so log-spectrum roughness is undefined.
        readout = self._quality_readouts(self.result[0])[0]
        self.assertNotIn('surprisal', readout)
        self.assertNotIn('curvature', readout)

    def test_quality_readout_shows_posterior_when_smoothed(self):
        smoothed = update_line_chart(
            self.uploadData, number_of_prony=10, smoothness=1.0,
            fit_settings=False, domain='frequency',
        )
        readout = self._quality_readouts(smoothed[0])[0]
        self.assertIn('χ²/ν', readout)
        self.assertIn('surprisal', readout)
        self.assertIn('curvature', readout)
        # The unit-rate exponential prior is charged on the user-facing knob
        # s², not on the internal weight λ, so the label names s².
        self.assertIn('−log π(s²)', readout)
        self.assertNotIn('π(λ)', readout)

    def test_quality_readout_puts_curvature_between_the_other_two(self):
        # chi-squared and curvature are the two L-curve coordinates, so they
        # read as a pair; the posterior is a separate criterion and goes last.
        smoothed = update_line_chart(
            self.uploadData, number_of_prony=10, smoothness=1.0,
            fit_settings=False, domain='frequency',
        )
        readout = self._quality_readouts(smoothed[0])[0]
        self.assertLess(readout.index('χ²/ν'), readout.index('curvature'))
        self.assertLess(readout.index('curvature'), readout.index('surprisal'))

    def test_annotations_preserve_plotly_express_facet_titles(self):
        # add_annotation is additive; update_layout(annotations=...) would have
        # replaced the facet labels these faceted figures depend on.
        for fig in (self.result[0], self.result[1]):
            facet_titles = [a.text for a in fig.layout.annotations
                            if a.text and a.text.startswith('Modulus=')]
            self.assertTrue(facet_titles)

    def test_fit_uses_all_rows_not_the_thinned_frame(self):
        # Fitting the full arrays directly must reproduce the coefficients
        # update_line_chart returned; a fit on thinned data would differ.
        freq = self.uploadData['Frequency']
        es = self.uploadData['E Storage']
        el = self.uploadData['E Loss']
        # default relative_error path
        std = np.abs(es + 1.0j * el) * RELATIVE_ERROR_DEFAULT
        tau_i, E_i = smooth_prony_fit(
            freq, es, el, E_stor_std=std, E_loss_std=std,
            N=10, smoothness=0.0, solid=True,
        )
        coef = {row['i']: row['g_i'] for row in self.result[6]
                if row['tau_i'] != 'inf'}
        expected = {i: e for i, e in enumerate(E_i[1:]) if e != 0}
        self.assertEqual(set(coef), set(expected))
        for i in coef:
            np.testing.assert_allclose(coef[i], expected[i], rtol=1e-10)

    def test_small_upload_untouched_and_unannotated(self):
        result = update_line_chart(
            self._frequency_upload(200), number_of_prony=5, smoothness=0.0,
            fit_settings=False, domain='frequency',
            shift_model='manual', shiftData=_shift_table(),
        )
        fig1, _, _, _, fig4, _, _, _, _, _, _ = result
        self.assertTrue(all(n == 200 for n in self._experiment_lengths(fig1)))
        for fig in (fig1, fig4):
            self.assertEqual(self._decimation_notices(fig), [])

    def test_temperature_domain_figures_also_thinned(self):
        # Temperature branch without shift params: early return, only the
        # temperature figures are built — they must still thin and annotate.
        n = self.N_LARGE
        data = {
            'Temperature': np.linspace(-50.0, 150.0, n),
            'E Storage': np.linspace(1e9, 1e6, n),
            'E Loss': np.full(n, 1e5),
        }
        _, _, _, _, fig4, fig41, _, _, _, _, _ = update_line_chart(
            data, number_of_prony=5, smoothness=0.0,
            fit_settings=False, domain='temperature',
        )
        for fig in (fig4, fig41):
            self._assert_thinned_across(fig, data['Temperature'])
            self.assertEqual(len(self._decimation_notices(fig)), 1)


def _unresolved_plateau_upload(n_rows):
    """A 1e6 plateau three decades under a 1e9 peak, noise-free."""
    tau = np.logspace(-4.0, 4.0, 9)
    E_input = np.concatenate(
        ([1e6], np.exp(-(np.log10(tau)) ** 2 / 4.0) * 1e9))
    df = compute_complex(tau, E_input, num_pts=n_rows)
    return {
        'Frequency': df['Frequency'].to_numpy(),
        'E Storage': df['E Storage'].to_numpy(),
        'E Loss': df['E Loss'].to_numpy(),
    }


class TestUpdateLineChartPlateauNotice(unittest.TestCase):
    """fig1 and fig11 carry a notice when the fit's equilibrium modulus is
    above zero but not distinguishable from it, naming the BIC test but no
    number. No other figure carries it, and it sits directly above the
    fit-quality readout."""

    MARK = 'not distinguishable from zero'
    # A shift-factor table on a frequency upload builds fig4, fig41 and the
    # shift figure too, so the figures without the notice can be checked.
    SHIFT = dict(shift_model='manual', shiftData=_shift_table())
    # DGEBA-IPDA under Booij-Thoone at its tan delta peak drops 4 of 95 rows.
    DGEBA = 'dgeba-ipda-wide-bar-1Hz_temp.tsv'
    _cache = {}

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR

    @staticmethod
    def _run(upload, doctor=None, **kwargs):
        """(result, fit kwargs, fit output) for one update_line_chart call;
        doctor, when given, rewrites the fit-quality result the chart sees."""
        fits = []

        def recording_fit(**fit_kwargs):
            tau_i, E_i, quality = smooth_prony_fit(**fit_kwargs)
            if doctor is not None:
                quality = doctor(quality)
            fits.append((fit_kwargs, (tau_i, E_i, quality)))
            return tau_i, E_i, quality

        with patch('app.trive.chart.smooth_prony_fit',
                   side_effect=recording_fit):
            result = update_line_chart(upload, **kwargs)
        (fit_kwargs, out), = fits
        return result, fit_kwargs, out

    @classmethod
    def _unresolved(cls, smoothness=0.3, doctor=None, key=None):
        key = key or ('unresolved', smoothness)
        if key not in cls._cache:
            cls._cache[key] = cls._run(
                _unresolved_plateau_upload(200), doctor=doctor,
                number_of_prony=10, smoothness=smoothness,
                fit_settings=False, domain='frequency',
                relative_error=0.2, **cls.SHIFT)
        return cls._cache[key]

    @classmethod
    def _bt_drop(cls):
        """The DGEBA-IPDA sweep under Booij-Thoone at its tan delta peak,
        whose hottest rows are dropped before the fit; its plateau is
        unresolved under 100% errors."""
        if 'bt' not in cls._cache:
            with patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
                upload = upload_init(cls.DGEBA, 'temperature')
            Tg = estimate_tg(upload['Temperature'], upload['E Storage'],
                             upload['E Loss'])[0]
            cls._cache['bt'] = (len(upload['Temperature']), cls._run(
                upload, number_of_prony=8, smoothness=0.1,
                fit_settings=True, domain='temperature',
                relative_error=1.0, shift_model='BT', Tg=Tg))
        return cls._cache['bt']

    EXPECTED = 'equilibrium modulus not distinguishable from zero (BIC)'

    @classmethod
    def _plateau_notices(cls, fig):
        return [a.text for a in fig.layout.annotations
                if a.name == 'figure-notice' and cls.MARK in (a.text or '')]

    @staticmethod
    def _stacked(fig):
        """Caption texts bottom row first, and how many rows they use."""
        captions = sorted(
            (a for a in fig.layout.annotations if a.name == 'figure-notice'),
            key=lambda a: a.y)
        return [a.text for a in captions], len({a.y for a in captions})

    def _assert_noticed(self, run):
        result, _, (_, E_i, quality) = run
        self.assertGreater(E_i[0], 0.0)
        self.assertIs(quality.plateau_indistinguishable, True)
        for index in (0, 1):
            with self.subTest(figure=index):
                self.assertEqual(self._plateau_notices(result[index]),
                                 [self.EXPECTED])

    def _assert_unnoticed(self, run):
        result = run[0]
        for index in (0, 1, 2, 3, 4, 5, 7):
            with self.subTest(figure=index):
                self.assertEqual(self._plateau_notices(result[index]), [])

    def test_only_the_complex_figures_carry_the_notice(self):
        """An unresolved plateau above zero is noticed on fig1 and fig11,
        and on no other figure."""
        result = self._unresolved()[0]
        self._assert_noticed(self._unresolved())
        for index in (2, 3, 4, 5, 7):
            with self.subTest(figure=index):
                self.assertEqual(self._plateau_notices(result[index]), [])

    def test_pinned_plateau_has_no_notice(self):
        """A plateau pinned at exactly 0 is not noticed, though its verdict
        is True; the same curve fitted with a free plateau is."""
        self._assert_noticed(self._unresolved(0.3))
        pinned = self._unresolved(4.3)
        _, _, (_, E_i, quality) = pinned
        self.assertEqual(E_i[0], 0.0)
        self.assertIs(quality.plateau_indistinguishable, True)
        self._assert_unnoticed(pinned)

    def test_distinguishable_plateau_has_no_notice(self):
        """A plateau the data resolve is not noticed."""
        self._assert_noticed(self._unresolved())
        resolved = self._run(
            upload_init('agilus30 (8) master curve 20C.txt', 'frequency'),
            number_of_prony=5, smoothness=0.3, fit_settings=False,
            domain='frequency', relative_error=0.01, **self.SHIFT)
        _, _, (_, E_i, quality) = resolved
        self.assertGreater(E_i[0], 0.0)
        self.assertIs(quality.plateau_indistinguishable, False)
        self._assert_unnoticed(resolved)

    def test_missing_verdict_has_no_notice(self):
        """With plateau_indistinguishable None there is no notice, on the
        fit that is noticed when it is set."""
        self._assert_noticed(self._unresolved())
        missing = self._unresolved(doctor=lambda q: q._replace(
            plateau_indistinguishable=None), key='missing')
        self.assertGreater(missing[2][1][0], 0.0)
        self._assert_unnoticed(missing)

    def test_notice_appears_without_the_readout(self):
        """The notice does not depend on the readout being stamped."""
        bare = self._unresolved(doctor=lambda q: q._replace(
            chi2_reduced=None, curvature=None, neg_log_posterior=None),
            key='bare')
        for index in (0, 1):
            self.assertEqual(
                [t for t in notices(figure_json(bare[0][index]))
                 if 'lower is better' in t], [])
        self._assert_noticed(bare)

    def test_notice_sits_directly_above_the_readout(self):
        """Bottom up: readout, plateau notice, then the grid suggestion and
        the Booij-Thoone drop notice in their usual order, each on its own
        row."""
        _, run = self._bt_drop()
        self._assert_noticed(run)
        result = run[0]
        plateau = self.EXPECTED
        for index in (0, 1):
            with self.subTest(figure=index):
                texts, rows = self._stacked(result[index])
                readout = [t for t in texts if 'lower is better' in t]
                suggestion = [t for t in texts if t.startswith(SUGGESTION)]
                drop = [t for t in texts if 'rows dropped' in t]
                self.assertEqual(
                    (len(readout), len(suggestion), len(drop)), (1, 1, 1))
                self.assertEqual(texts,
                                 readout + [plateau] + suggestion + drop)
                self.assertEqual(rows, len(texts))

    def test_notice_sits_below_the_decimation_notice(self):
        """On a decimated upload the decimation notice stacks above the
        plateau notice, which stays directly above the readout."""
        result, _, (_, E_i, quality) = self._run(
            _unresolved_plateau_upload(5001), number_of_prony=10,
            smoothness=0.3, fit_settings=False, domain='frequency',
            relative_error=0.5)
        self.assertGreater(E_i[0], 0.0)
        self.assertIs(quality.plateau_indistinguishable, True)
        plateau = self.EXPECTED
        for index in (0, 1):
            with self.subTest(figure=index):
                texts, rows = self._stacked(result[index])
                readout = [t for t in texts if 'lower is better' in t]
                decimation = [t for t in texts if 'decimated by' in t]
                self.assertEqual((len(readout), len(decimation)), (1, 1))
                self.assertEqual(texts, readout + [plateau] + decimation)
                self.assertEqual(rows, len(texts))


class TestAnnotateGridSuggestion(unittest.TestCase):
    """figures._annotate_grid_suggestion(figs, requested_n, resolution,
    max_prony): caption S = min(max_prony, ceil(1.5 * resolution)) only when
    the request is below the resolution and S would raise it."""

    def _stamp(self, requested_n, resolution, max_prony):
        figs = (go.Figure(), go.Figure())
        figures._annotate_grid_suggestion(
            figs, requested_n, resolution, max_prony)
        return figs

    def test_stamps_one_and_a_half_times_the_resolution(self):
        for requested_n, resolution, max_prony, size in (
                (10, 20, 100, 30), (4, 7, 100, 11), (19, 20, 100, 30)):
            with self.subTest(requested_n=requested_n,
                              resolution=resolution):
                for fig in self._stamp(requested_n, resolution, max_prony):
                    self.assertEqual(
                        [(a.name, a.text) for a in fig.layout.annotations],
                        [('figure-notice', f'{SUGGESTION}{size}')])

    def test_resolution_is_rounded_to_the_nearest_whole_term(self):
        """19.6 terms count as 20 and 19.4 as 19, both for the size and for
        whether the request falls short of them."""
        for requested_n, resolution, want in (
                (10, 19.6, [f'{SUGGESTION}30']),
                (10, 19.4, [f'{SUGGESTION}29']),
                (19, 19.6, [f'{SUGGESTION}30']),
                (19, 19.4, [])):
            with self.subTest(requested_n=requested_n,
                              resolution=resolution):
                for fig in self._stamp(requested_n, resolution, 100):
                    self.assertEqual(suggestions(fig), want)

    def test_cap_limits_the_suggested_size(self):
        for fig in self._stamp(10, 20, 25):
            self.assertEqual(suggestions(fig), [f'{SUGGESTION}25'])

    def test_silent_when_there_is_nothing_to_suggest(self):
        for label, args in (
                ('no resolution', (10, None, 100)),
                ('no cap', (10, 20, None)),
                ('request meets resolution', (20, 20, 100)),
                ('request above resolution', (40, 20, 100)),
                ('cap equals request', (10, 20, 10)),
                ('cap below request', (10, 20, 8))):
            with self.subTest(case=label):
                for fig in self._stamp(*args):
                    self.assertEqual(len(fig.layout.annotations), 0)


class TestUpdateLineChartGridSuggestion(unittest.TestCase):
    """update_line_chart stamps the grid suggestion on fig1 and fig11 when
    the grid the fit ran with is coarser than the data supports, stating
    a size above that grid and no larger than max_prony."""

    FILE = 'agilus30 (8) master curve 20C.txt'
    RELATIVE_ERROR = 0.01

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        cls.uploadData = upload_init(cls.FILE, 'frequency')

    def _run(self, N, smoothness, **kwargs):
        """(result, the grid size the fit ran with) for one call."""
        fits = []

        def recording_fit(*args, **fit_kwargs):
            out = smooth_prony_fit(*args, **fit_kwargs)
            fits.append((fit_kwargs, out))
            return out

        with patch('app.trive.chart.smooth_prony_fit',
                   side_effect=recording_fit):
            result = update_line_chart(
                self.uploadData, number_of_prony=N, smoothness=smoothness,
                fit_settings=False, domain='frequency',
                relative_error=self.RELATIVE_ERROR, **kwargs,
            )
        (fit, (tau_i, _, _)), = fits
        return result, len(tau_i)

    def test_coarse_grid_suggests_a_finer_one_on_both_complex_figures(self):
        for N in (4, 6):
            for smoothness in (0.3, 0.0):
                with self.subTest(N=N, smoothness=smoothness):
                    result, n_fit = self._run(N, smoothness)
                    caption = suggestions(result[0])
                    self.assertEqual(len(caption), 1)
                    self.assertEqual(suggestions(result[1]), caption)
                    size = int(caption[0][len(SUGGESTION):])
                    self.assertGreater(size, n_fit)
                    self.assertLessEqual(size, result[9])

    def test_generous_grid_has_no_suggestion(self):
        cap = self._run(6, 0.0)[0][9]
        for N in (64, cap):
            for smoothness in (0.3, 0.0):
                with self.subTest(N=N, smoothness=smoothness):
                    result, _ = self._run(N, smoothness)
                    for fig in (result[0], result[1]):
                        self.assertEqual(suggestions(fig), [])

    def test_only_the_complex_figures_carry_it(self):
        result, _ = self._run(4, 0.3, shift_model='manual',
                              shiftData=_shift_table())
        self.assertTrue(suggestions(result[0]))
        for index in (2, 3, 4, 5, 7):
            with self.subTest(figure=index):
                self.assertEqual(suggestions(result[index]), [])

    def test_stacks_above_the_fit_quality_readout(self):
        # It reads the same on every slider move, so like the decimation
        # notice it takes a row above the readout being watched.
        fig1 = self._run(4, 0.3)[0][0]
        notices = [a for a in fig1.layout.annotations
                   if a.name == 'figure-notice']
        readout = [a for a in notices if 'lower is better' in a.text]
        suggestion = [a for a in notices if a.text.startswith(SUGGESTION)]
        self.assertEqual((len(readout), len(suggestion)), (1, 1))
        self.assertGreater(suggestion[0].y, readout[0].y)

    def test_return_shape_is_unchanged(self):
        result, _ = self._run(4, 0.3)
        self.assertEqual(len(result), 11)
        self.assertIs(type(result[9]), int)

    def test_temperature_preview_has_no_suggestion(self):
        T = np.linspace(0.0, 80.0, 30)
        result = update_line_chart(
            {'Temperature': T,
             'E Storage': np.linspace(1000.0, 10.0, len(T)),
             'E Loss': np.full(len(T), 50.0)},
            number_of_prony=2, smoothness=0.0,
            fit_settings=False, domain='temperature',
        )
        for fig in result[:6]:
            self.assertEqual(suggestions(fig), [])

    def test_omitted_size_is_judged_by_the_grid_the_server_chose(self):
        """A PMMA sweep sent no grid size is fitted with 49 terms. The
        caption asks for more than those 49 where the data support more, and
        is absent where they support fewer, though a grid of 6 is told to
        grow there."""
        with patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
            sweep = upload_init('PMMA-R09-1Hz_temp-sweep-clean.csv',
                                'temperature')
            table = upload_init('PMMA-R09-shift-factors-148C.csv', 'shift')

        def run(N, smoothness):
            return update_line_chart(
                sweep, number_of_prony=N, smoothness=smoothness,
                fit_settings=False, domain='temperature',
                relative_error=self.RELATIVE_ERROR, shift_model='manual',
                shiftData=table)

        supported, unsupported, coarse = run(None, 0.01), run(None, 0.3), \
            run(6, 0.3)
        for result in (supported, unsupported):
            self.assertIn('49-Term Prony', [t.name for t in result[0].data])
        for index in (0, 1):
            with self.subTest(figure=index):
                (caption,) = suggestions(supported[index])
                size = int(caption[len(SUGGESTION):])
                self.assertGreater(size, 49)
                self.assertLessEqual(size, supported[9])
                self.assertEqual(suggestions(unsupported[index]), [])
                self.assertEqual(len(suggestions(coarse[index])), 1)


class TestUpdateLineChartLowSmoothnessGridSuggestion(unittest.TestCase):
    """At low smoothness the grid suggestion fires when the exact 108-term
    effective count (the test-only oracle) exceeds the grid the fit ran
    with, and stays silent when that count is well below it."""

    # (file, relative_error, smoothness, N), all frequency-domain uploads.
    SUPPORTED = (
        ('PETMP-TATATO master curve 55C clean.txt', 0.05, 1e-4, 40),
        ('VeroCyan (5) master curve 80C.txt', 0.2, 1e-4, 60),
    )
    UNSUPPORTED = (
        ('PETMP-TATATO master curve 55C clean.txt', 0.05, 1e-4, 80),
        ('PMMA_shifted_R10_data.txt', 0.2, 1e-3, 80),
    )
    MARGIN = 3

    @classmethod
    def setUpClass(cls):
        Config.FILES_DIRECTORY = TRIVE_FILES_DIR
        cls.uploads = {
            name: upload_init(name, 'frequency')
            for name, *_ in cls.SUPPORTED + cls.UNSUPPORTED}

    def _cell(self, name, relative_error, smoothness, N):
        """(result, grid size the fit ran with, oracle count)."""
        result, fit, n_fit = run_chart(
            self.uploads[name], N, smoothness, relative_error)
        return result, n_fit, exact_probe_terms(fit, smoothness)

    def test_supported_low_smoothness_grid_is_told_to_grow(self):
        for cell in self.SUPPORTED:
            with self.subTest(cell=cell):
                result, n_fit, exact = self._cell(*cell)
                self.assertGreater(exact, n_fit + self.MARGIN)
                self.assertTrue(fires(result), f'exact_108 {exact:.2f} > N '
                                f'{n_fit}, but no suggestion')

    def test_unsupported_low_smoothness_grid_stays_silent(self):
        for cell in self.UNSUPPORTED:
            with self.subTest(cell=cell):
                result, n_fit, exact = self._cell(*cell)
                self.assertLess(exact, n_fit - self.MARGIN)
                for fig in (result[0], result[1]):
                    self.assertEqual(suggestions(fig), [])


class TestUpdateLineChartLowSmoothnessDynamfitSilence(unittest.TestCase):
    """At low smoothness the grid suggestion stays silent on a dynamfit
    master curve whose exact 108-term count is well below the grid the fit
    ran with."""

    # (file, relative_error, smoothness, N), frequency-domain uploads from
    # app/public/docs/dynamfit.
    UNSUPPORTED = (
        ('PMMA-R09-master-clean-148C.csv', 0.01, 1e-4, 68),
        ('PMMA-R09-master-clean-148C.csv', 0.05, 1e-4, 72),
    )
    MARGIN = 3

    @classmethod
    def setUpClass(cls):
        with patch.object(Config, 'FILES_DIRECTORY', DYNAMFIT_DIR):
            cls.uploads = {name: upload_init(name, 'frequency')
                           for name, *_ in cls.UNSUPPORTED}

    def test_unsupported_low_smoothness_grid_stays_silent(self):
        for name, relative_error, smoothness, N in self.UNSUPPORTED:
            with self.subTest(cell=(name, relative_error, smoothness, N)):
                result, fit, n_fit = run_chart(
                    self.uploads[name], N, smoothness, relative_error)
                exact = exact_probe_terms(fit, smoothness)
                self.assertLess(exact, n_fit - self.MARGIN)
                for fig in (result[0], result[1]):
                    self.assertEqual(suggestions(fig), [])


if __name__ == '__main__':
    unittest.main()
