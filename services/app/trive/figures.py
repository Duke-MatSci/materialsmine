"""
Everything that turns fit results into the payload the browser renders: the
plotly figures, the captions stamped on them, the 1-sigma credible and prediction ribbons and spectrum error bars a smoothed fit's covariance adds, the thinning that keeps a
41k-row upload from bloating the response, and the coefficient table that
accompanies the figures.

Presentation only — nothing here changes a number the fit produced. `chart`
orchestrates the calls; the figures go out as JSON via the route.
"""

import math

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from .prony import compute_complex, compute_relaxation_modulus
from .shift import hybrid_shift, wlf_log10_shift
from .tts import MAX_ABS_LOG10_SHIFT
from .uncertainty import (
    _SIGMA_DISPLAY_CAP, coefficient_bounds, complex_modulus_noise,
    complex_modulus_sigma, relaxation_sigma, sigma_log_coefficients,
    spectrum_error_bars,
)


# Experiment traces with more rows than this are thinned before plotting —
# broadband uploads (e.g. 41k-row chirp master curves) otherwise bloat the
# response JSON and bog down browser-side plotly rendering. This affects the
# FIGURES ONLY: the Prony fit and the coefficient table always use every row.
# ~2000 points per trace is far denser than any screen resolves.
_PLOT_MAX_POINTS = 2000

# Figure notices — the fit-quality readout, the decimation warning and the
# grid-size suggestion — are gray
# right-aligned captions in paper coordinates above the plot, one per row. They
# cannot share a row: each runs 85-100 characters, so even anchored to opposite
# edges they collided in the middle at every width the frontend renders at. Row
# 0 sits at _NOTICE_BASE_Y nearest the plot; every row above it needs
# _NOTICE_ROW_MARGIN more headroom than the _NOTICE_TOP_MARGIN plotly express
# leaves on these faceted figures.
_NOTICE_BASE_Y = 1.06
_NOTICE_ROW_STEP = 0.065
_NOTICE_TOP_MARGIN = 60
_NOTICE_ROW_MARGIN = 22
_NOTICE_NAME = 'figure-notice'


def _decimate_for_plot(df: pd.DataFrame) -> tuple:
    """
    Thin a sorted experiment DataFrame for plotting when it exceeds
    _PLOT_MAX_POINTS.

    Rows are subsampled at evenly spaced positional indices (first and last
    rows always kept), which preserves the curve shape for data that is
    already sorted along its x axis regardless of grid spacing. The fit never
    sees this — callers decimate only the frames handed to figure builders.

    Parameters:
        df (pd.DataFrame): Experiment data sorted by its x column.

    Returns:
        tuple: (plot_df, percent) where plot_df is df itself when no thinning
        was needed, or a positional subsample otherwise; percent is None when
        no thinning happened, else the integer percentage of rows dropped
        (for the user-facing figure annotation).
    """
    n = len(df)
    if n <= _PLOT_MAX_POINTS:
        return df, None
    idx = np.unique(np.linspace(0, n - 1, _PLOT_MAX_POINTS).astype(int))
    percent = int(round(100.0 * (1 - len(idx) / n)))
    return df.iloc[idx], percent


def _mark_cutoffs(fig, xs) -> None:
    """
    Draw a dashed vertical line at each x on every facet of fig.

    The lines are layout shapes, not traces, so the trace list stays as the
    figure builder left it. Each facet's x axis gets one line per position,
    spanning that facet's own y domain.
    """
    facets = {}
    for t in fig.data:
        facets.setdefault(t.xaxis or 'x', t.yaxis or 'y')
    for xref, yref in sorted(facets.items()):
        for x in xs:
            fig.add_shape(
                type='line', xref=xref, yref=f'{yref} domain',
                x0=x, x1=x, y0=0, y1=1,
                line=dict(color='gray', dash='dash', width=1),
            )


def _stamp_notice(figs, text: str) -> None:
    """
    Caption each figure above the plot area, on the next free row.

    Notices stack upward in call order: each counts the notices already on the
    figure and takes the row above them, so two long captions never share a
    line while a solitary caption still sits on the bottom row. The top margin
    grows to match, since a stacked row would otherwise be clipped.

    All captions are right-aligned — ragged left, flush right. The fit-quality
    readout's numbers change width from one fit to the next, and anchoring the
    right edge keeps that from shifting the whole block sideways as a user drags
    the sliders.

    The captions ride inside the figures, so a figure drawn on its own (a kaleido
    export, plotly's HTML) shows them as placed here. The browser does not:
    PlotlyView lifts every caption with this name out of the figure, shows it
    as page text that wraps with the column, and sets the top margin back to
    _NOTICE_TOP_MARGIN. The rows and margin growth here matter only outside it.

    Each caption is tagged with a name so the row count sees only these: plotly
    express has already put the facet titles in layout.annotations.

    Parameters:
        figs: Iterable of plotly Figures to caption.
        text (str): Caption text.
    """
    for fig in figs:
        row = sum(1 for a in fig.layout.annotations if a.name == _NOTICE_NAME)
        fig.add_annotation(
            name=_NOTICE_NAME, text=text,
            xref='paper', yref='paper',
            x=1.0, y=_NOTICE_BASE_Y + row * _NOTICE_ROW_STEP,
            xanchor='right', yanchor='bottom', showarrow=False,
            font=dict(size=11, color='gray'),
        )
        fig.update_layout(margin_t=max(
            fig.layout.margin.t or _NOTICE_TOP_MARGIN,
            _NOTICE_TOP_MARGIN + row * _NOTICE_ROW_MARGIN,
        ))


def _annotate_decimation(figs, percent) -> None:
    """
    Stamp a decimation notice onto each figure when plot thinning occurred.

    No-op when percent is None. Stamped after the fit-quality readout, so on
    the figures that carry both this one takes the row above it: it says the same
    thing on every slider move, where the readout is the number being watched.

    Parameters:
        figs: Iterable of plotly Figures to annotate.
        percent: Integer percentage of experiment rows dropped, or None.
    """
    if percent is None:
        return
    _stamp_notice(figs, (
        f"too many data points, plot traces decimated by {percent}% for speed"
        " (the fit uses all points)"
    ))


def _annotate_grid_suggestion(figs, requested_n, resolution, max_prony) -> None:
    """
    Suggest a finer relaxation grid when the data resolves more terms than
    were requested.

    Steps 3 and 4 of the grid-size suggestion; the grid-suggestion comment
    in chart.update_line_chart sets out the whole rule.

    Suggests min(max_prony, ceil(1.5 * resolution)): a grid needs nodes
    around each resolved direction to place it, and past the numerical rank
    extra nodes are redundant. No-op when either count is None, when the
    request already meets the resolution, or when the cap leaves nothing to
    raise. Stamped last, so it takes the top row.

    Parameters:
        figs: Iterable of plotly Figures to annotate.
        requested_n (int): The Prony term count the fit ran with.
        resolution (float or None): The terms the data resolves: the
            corrected probe count from steps 1 and 2 in update_line_chart;
            rounded to whole terms before it is compared or scaled.
        max_prony (int or None): The numerical-rank cap on the grid size.
    """
    if resolution is None or max_prony is None:
        return
    resolution = int(round(resolution))
    if requested_n >= resolution:
        return
    n_suggest = min(int(max_prony), int(math.ceil(1.5 * resolution)))
    if n_suggest <= requested_n:
        return
    _stamp_notice(figs, (
        "if the error profile is accurate, the data can support more terms;"
        f" try a relaxation grid size of {n_suggest}"
    ))


def _annotate_fit_quality(figs, quality) -> None:
    """
    Stamp the fit-quality readout onto each figure that overlays fit on data.

    Stamped before the decimation notice so it takes the bottom row, nearest
    the plot — see _stamp_notice. Sharing one row with that notice was not
    enough: both strings are long enough to cross the middle of the plot.

    All three numbers are "lower is better". Fields that are None are omitted,
    so an unsmoothed fit shows the misfit alone (with no smoothing there is
    neither a posterior over the smoothing weight nor a defined roughness).
    Curvature sits in the middle, next to chi-squared: those two are the L-curve
    coordinates a user trades off when sweeping the smoothness slider.

    Parameters:
        figs: Iterable of plotly Figures to annotate.
        quality (_FitQuality): Scores from smooth_prony_fit, or None to no-op.
    """
    if quality is None:
        return
    parts = []
    if quality.chi2_reduced is not None:
        parts.append(f"misfit (χ²/ν) = {quality.chi2_reduced:.3g}")
    if quality.curvature is not None:
        parts.append(f"curvature (⟨H″²⟩) = {quality.curvature:.3g}")
    if quality.neg_log_posterior is not None:
        parts.append(
            f"surprisal (−log π(s²)) = {quality.neg_log_posterior:.4g}"
        )
    if not parts:
        return
    _stamp_notice(figs, " | ".join(parts + ["lower is better"]))


def _place_tan_delta_axis(fig) -> None:
    """
    Keep the tan delta facet's tick labels clear of both neighbors.

    tan delta is dimensionless and cannot share the modulus panel's scale, so
    its facet needs tick labels of its own. On the default left side they sit
    in the narrow gap between the facets and overlap the plot to their left, so
    they go on the outside edge instead — the only place they fit without
    taking width from the plots.

    That lands them where the legend sits: plotly's automargin reserves room on
    the right for the legend but not for tick labels, so the two are drawn over
    each other. Nudging the legend past its 1.02 default clears the labels, and
    automargin widens the margin to match, so nothing runs off the figure.

    The offset can only be given in paper units — a fraction of the plot width —
    while the labels it has to clear are a fixed pixel width, so the gap closes
    as the figure narrows. 1.10 keeps them apart down to roughly a 500px figure.
    PlotlyView moves the legend under any figure narrower than 720px, so in the
    browser this offset only ever meets wider ones.

    Parameters:
        fig: Two-facet Figure whose second column is tan delta.
    """
    fig.update_yaxes(side='right', col=2)
    fig.update_layout(legend_x=1.10)


# Legend names of the +-1 sigma credible and prediction ribbons, and their
# shared fill opacity.
_CREDIBLE_BAND = '±1σ credible'
_PREDICTION_BAND = '±1σ prediction'
_BAND_ALPHA = 0.25

# Long-term modulus line color (plotly's second default), so its band can
# be filled in the same family.
_PLATEAU_COLOR = '#EF553B'


def _rgba(color: str, alpha: float) -> str:
    """'#rrggbb' or 'rgb(r,g,b)' as an rgba() string with the given alpha."""
    color = color.strip()
    if color.startswith('#') and len(color) == 7:
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        return f'rgba({r},{g},{b},{alpha})'
    if color.startswith('rgb(') and color.endswith(')'):
        return f'rgba({color[4:-1]},{alpha})'
    return color


def _band_pair(x, y, sigma, log_y: bool, xaxis: str, yaxis: str,
               name: str, fillcolor: str, showlegend: bool) -> tuple:
    """
    The (lower, upper) go.Scatter edges of a +-1 sigma ribbon around y.

    sigma is capped at y (e^cap - 1) so a poorly constrained tail cannot
    blow up a log axis. On log panels the lower edge y^2 / (y + capped sigma)
    is positive and log-symmetric with the upper; linear panels use
    max(y - sigma, 0).

    Returns:
        tuple: (lower, upper); upper fills to the trace before it.
    """
    y = np.asarray(y, dtype=float)
    sigma = np.asarray(sigma, dtype=float)
    capped = np.minimum(sigma, y * np.expm1(_SIGMA_DISPLAY_CAP))
    upper = y + capped
    lower = y * y / (y + capped) if log_y else np.maximum(y - sigma, 0.0)
    common = dict(x=x, mode='lines', line=dict(width=0), hoverinfo='skip',
                  name=name, legendgroup=name, xaxis=xaxis, yaxis=yaxis)
    return (go.Scatter(y=lower, showlegend=False, **common),
            go.Scatter(y=upper, fill='tonexty', fillcolor=fillcolor,
                       showlegend=showlegend, **common))


def _prony_trace(fig, xaxis: str):
    """The Prony overlay trace on the given x axis."""
    return next(t for t in fig.data
                if 'Term Prony' in (t.name or '') and t.xaxis == xaxis)


def _add_traces_underneath(fig, traces) -> None:
    """Add traces drawn under every trace already on fig."""
    # plotly takes new traces only by appending; rotate them to the front.
    fig.add_traces(traces)
    n = len(traces)
    fig.data = fig.data[-n:] + fig.data[:-n]


def _add_ribbons(fig, facets, name=_CREDIBLE_BAND, color=None) -> None:
    """
    Draw ribbons around the Prony curve, under every other trace.

    Parameters:
        fig: Figure carrying the Prony overlay.
        facets: (xaxis, yaxis, sigma, log_y) per ribbon, sigma evaluated at
            the x of that facet's Prony trace. One legend entry covers all.
        name (str): Legend name of the ribbons.
        color (str): Line color the fill is made from; None takes the
            Prony overlay's.
    """
    if color is None:
        color = _prony_trace(fig, 'x').line.color
    fill = _rgba(color, _BAND_ALPHA)
    traces = []
    for k, (xaxis, yaxis, sigma, log_y) in enumerate(facets):
        curve = _prony_trace(fig, xaxis)
        traces.extend(_band_pair(curve.x, curve.y, sigma, log_y, xaxis, yaxis,
                                 name, fill, showlegend=k == 0))
    _add_traces_underneath(fig, traces)


# Decades the drawn Prony curves run past the data window on each side.
# Display only: the series has no terms out there.
_DRAW_EXTENSION_DECADES = 1.0

# Margin added to each end of a pinned y range, as a fraction of its span.
_PIN_MARGIN = 0.05

# Window edges come from 1/omega of the data extremes, so an edge point can
# miss a strict comparison by an ulp.
_WINDOW_RTOL = 1e-9


def _pin_y_ranges(fig, lo: float, hi: float) -> None:
    """
    Set each y axis's range from its traces' points inside the window.

    The Prony curve is drawn past the window, where its tails would rescale
    the plot; the range instead brackets every trace's points at
    lo <= x <= hi (each edge loosened by _WINDOW_RTOL), plus a small margin.
    Matched axes
    share their governing axis's range. An axis with no usable values stays
    on autorange.

    Parameters:
        fig: Figure carrying the extended Prony overlay.
        lo (float): Lower x edge of the data window.
        hi (float): Upper x edge of the data window.
    """
    groups = {}
    lo, hi = lo * (1 - _WINDOW_RTOL), hi * (1 + _WINDOW_RTOL)
    for t in fig.data:
        axis = fig.layout['yaxis' + (t.yaxis or 'y')[1:]]
        key = axis.matches or t.yaxis or 'y'
        x = np.asarray(t.x, dtype=float)
        y = np.asarray(t.y, dtype=float)
        keep = (x >= lo) & (x <= hi) & np.isfinite(y)
        groups.setdefault(key, []).append(y[keep])
    for key, values in groups.items():
        axis = fig.layout['yaxis' + key[1:]]
        y = np.concatenate(values)
        if axis.type == 'log':
            y = np.log10(y[y > 0])
        if y.size == 0 or y.min() == y.max():
            continue
        pad = _PIN_MARGIN * (y.max() - y.min())
        axis.range = [y.min() - pad, y.max() + pad]


def _build_temperature_figures(temp_sweep_data: pd.DataFrame) -> tuple:
    """
    Build E vs Temperature and tan-delta vs Temperature figures.

    Parameters:
        temp_sweep_data (pd.DataFrame): Frame with columns
            ['Temperature', "E'", "E''"]; extra columns are ignored.

    Returns:
        tuple: (fig4, fig41) where fig4 is the E' / E'' line plot in
        Temperature and fig41 is the E' / tan-delta line plot in Temperature.
    """
    df_melt = pd.melt(
        temp_sweep_data,
        id_vars=["Temperature"],
        value_vars=["E'", "E''"],
        var_name='Modulus',
        value_name="Modulus (Pa)",
    )
    df_melt["Type"] = "Experiment"

    fig4 = px.line(
        df_melt, x="Temperature", y="Modulus (Pa)",
        log_y=True,
        facet_col='Modulus',
        color="Type", line_dash="Type",
        labels={"Temperature": "Temperature (C)"},
    )

    df41_concat = df_melt.copy()
    df41_tand = pd.DataFrame()
    df41_tand["Temperature"] = df41_concat[df41_concat["Modulus"] == "E''"]["Temperature"]
    df41_tand["Type"] = df41_concat[df41_concat["Modulus"] == "E''"]["Type"]
    df41_tand["Modulus (Pa)"] = (
        df41_concat[df41_concat["Modulus"] == "E''"]["Modulus (Pa)"].to_numpy() /
        df41_concat[df41_concat["Modulus"] == "E'"]["Modulus (Pa)"].to_numpy()
    )
    df41_tand['Modulus'] = 'tan delta'
    df41_concat = pd.concat([df41_concat, df41_tand], ignore_index=True)

    fig41 = px.line(
        df41_concat[df41_concat['Modulus'] != "E''"],
        x="Temperature", y="Modulus (Pa)",
        facet_col='Modulus',
        color="Type", line_dash="Type",
        labels={"Temperature": "Temperature (C)"},
    )
    fig41.update_yaxes(matches=None, showticklabels=True)
    fig41.update_yaxes(type="log", col=1)
    _place_tan_delta_axis(fig41)
    fig4.update_yaxes(exponentformat='power')
    fig41.update_yaxes(exponentformat='power')
    return fig4, fig41


def _build_complex_figures(df: pd.DataFrame, tau_i: np.ndarray, E_i: np.ndarray,
                           N_nz: int, covariance=None, noise=None) -> tuple:
    """
    Build E vs frequency and tan-delta vs frequency figures with Prony overlay.

    The overlay and its ribbons run _DRAW_EXTENSION_DECADES past
    1/max(tau_i)..1/min(tau_i) on each side; the y ranges are pinned to
    that window (_pin_y_ranges).

    Parameters:
        df (pd.DataFrame): Experimental data with columns
            ['Frequency', 'E Storage', 'E Loss'].
        tau_i (numpy.ndarray): Prony relaxation times.
        E_i (numpy.ndarray): Prony coefficients (length tau_i or tau_i + 1).
        N_nz (int): Number of nonzero DECAYING Prony coefficients, i.e. the
            equilibrium term excluded; used in trace names. Matches the count
            of rows with a numeric tau_i in the table _build_coef_records
            returns.
        covariance (numpy.ndarray): Covariance of the log-coefficients, or
            None; when given, both figures carry +-1 sigma credible ribbons.
        noise (tuple): (omega_data, rel_stor, rel_loss), the relative
            measurement error the fit ran with, or None; with a covariance,
            both figures also carry +-1 sigma prediction ribbons.

    Returns:
        tuple: (fig1, fig11) where fig1 is E' / E'' vs Frequency and fig11 is
        E' / tan-delta vs Frequency.
    """
    complex_df = compute_complex(tau_i, E_i,
                                 extend_decades=_DRAW_EXTENSION_DECADES)
    # Units are not inspected: the fit takes the frequency column as angular
    # frequency, so the axes say rad/s; the moduli keep the units and the
    # kind of modulus supplied, labelled E and Pa regardless.
    x_col, y_col, z_col = df.columns[0], df.columns[1], df.columns[2]
    df_melt = pd.melt(
        df, id_vars=[x_col], value_vars=[y_col, z_col],
        var_name='Modulus', value_name="Modulus (Pa)",
    )
    df_melt["Type"] = "Experiment"

    cx_x, cx_y, cx_z = complex_df.columns[0], complex_df.columns[1], complex_df.columns[2]
    complex_melt = pd.melt(
        complex_df, id_vars=[cx_x], value_vars=[cx_y, cx_z],
        var_name='Modulus', value_name="Modulus (Pa)",
    )
    complex_melt["Type"] = f"{N_nz}-Term Prony"

    df_concat = pd.concat([df_melt, complex_melt], ignore_index=True)

    fig1 = px.line(
        df_concat, x=cx_x, y="Modulus (Pa)",
        log_x=True, log_y=True,
        facet_col='Modulus',
        color="Type", line_dash="Type",
        line_dash_map={"Experiment": "solid", f"{N_nz}-Term Prony": "dash"},
        labels={"Frequency": "Frequency (rad/s)"},
    )

    df11_concat = df_concat.copy()
    df11_tand = pd.DataFrame()
    df11_tand["Frequency"] = df11_concat[df11_concat["Modulus"] == "E Loss"]["Frequency"]
    df11_tand["Type"] = df11_concat[df11_concat["Modulus"] == "E Loss"]["Type"]
    df11_tand["Modulus (Pa)"] = (
        df11_concat[df11_concat["Modulus"] == "E Loss"]["Modulus (Pa)"].to_numpy() /
        df11_concat[df11_concat["Modulus"] == "E Storage"]["Modulus (Pa)"].to_numpy()
    )
    df11_tand['Modulus'] = 'tan delta'
    df11_concat = pd.concat([df11_concat, df11_tand], ignore_index=True)

    fig11 = px.line(
        df11_concat[df11_concat['Modulus'] != "E Loss"],
        x="Frequency", y="Modulus (Pa)",
        log_x=True,
        facet_col='Modulus',
        color="Type", line_dash="Type",
        line_dash_map={"Experiment": "solid", f"{N_nz}-Term Prony": "dash"},
        labels={"Frequency": "Frequency (rad/s)"},
    )
    fig11.update_yaxes(matches=None, showticklabels=True)
    fig11.update_yaxes(type="log", col=1)
    _place_tan_delta_axis(fig11)
    if covariance is not None:
        omega = complex_df['Frequency'].to_numpy()
        sigma = complex_modulus_sigma(omega, tau_i, E_i, covariance)
        bands = [(sigma, _CREDIBLE_BAND, None)]
        if noise is not None:
            spread = complex_modulus_noise(omega, tau_i, E_i, *noise)
            combined = {k: np.hypot(sigma[k], spread[k]) for k in sigma}
            data_color = next(t for t in fig1.data
                              if t.name == 'Experiment').line.color
            bands.append((combined, _PREDICTION_BAND, data_color))
        # Each call goes to the front, so the last drawn ends up first.
        for sig, name, color in bands:
            storage = ('x', 'y', sig['E Storage'], True)
            _add_ribbons(
                fig1, [storage, ('x2', 'y2', sig['E Loss'], True)],
                name, color)
            _add_ribbons(
                fig11, [storage, ('x2', 'y2', sig['tan delta'], False)],
                name, color)
    for fig in (fig1, fig11):
        _pin_y_ranges(fig, 1 / np.max(tau_i), 1 / np.min(tau_i))
        fig.update_xaxes(exponentformat='power')
        fig.update_yaxes(exponentformat='power')
    return fig1, fig11


def _build_relaxation_figures(tau_i: np.ndarray, E_i: np.ndarray, N_nz: int,
                              fit_settings: bool, covariance=None) -> tuple:
    """
    Build relaxation-modulus and discrete-spectrum figures.

    E(t) and its ribbon run _DRAW_EXTENSION_DECADES past
    min(tau_i)..max(tau_i) on each side, with fig2's y range pinned to
    that window (_pin_y_ranges); fig3 is not extended.

    Parameters:
        tau_i (numpy.ndarray): Prony relaxation times.
        E_i (numpy.ndarray): Prony coefficients (length tau_i or tau_i + 1).
        N_nz (int): Number of nonzero DECAYING Prony coefficients, i.e. the
            equilibrium term excluded; used in trace names. fig3 splits that
            term into its own long-term-modulus trace, so the same count labels
            both figures.
        fit_settings (bool): If True, overlay the basis scatter on the
            relaxation-modulus figure; if False, return only its line trace.
        covariance (numpy.ndarray): Covariance of the log-coefficients, or
            None; when given, E(t) carries a +-1 sigma credible ribbon and
            the spectrum dots carry error bars, and with an equilibrium row
            the long-term-modulus line carries the band of E_eq.

    Returns:
        tuple: (fig2, fig3) where fig2 is the time-domain relaxation modulus
        E(t) and fig3 is the discrete relaxation spectrum — the Prony
        coefficients as dots at (tau_i, E_i) with a horizontal reference line
        at the long-term (equilibrium) modulus when one is present.
    """
    relax = compute_relaxation_modulus(
        tau_i, E_i, extend_decades=_DRAW_EXTENSION_DECADES)
    relax["Type"] = f"{N_nz}-Term Prony"
    fig2a = px.line(
        relax, x="Time", y="E",
        log_x=True, log_y=True,
        color="Type", line_dash="Type",
        line_dash_map={"Basis": "solid", f"{N_nz}-Term Prony": "dash"},
        labels={"Time": "Time (s)", "E": "Relaxation Modulus (Pa)"},
    )
    fig2a.update_layout(
        autosize=False, width=800, height=450,
        margin=dict(l=80, r=60, t=60, b=80),
    )

    basis_df = pd.DataFrame({
        "Time": tau_i,
        "E": E_i[len(E_i) - len(tau_i):],
        "Type": f"{N_nz}-Term Basis",
    })
    fig2b = px.scatter(
        basis_df, x="Time", y="E",
        log_x=True, log_y=True,
        symbol="Type",
        labels={"Time": "Time (s)", "E": "Relaxation Modulus (Pa)"},
    )

    fig2 = go.Figure(data=fig2a.data + fig2b.data)
    fig2.update_xaxes(type="log")
    fig2.update_yaxes(type="log")
    fig2.update_layout(
        autosize=False, margin=dict(l=80, r=60, t=60, b=80),
        xaxis_title="Time (s)",
        yaxis_title="Relaxation Modulus (Pa)",
        legend_title="Type",
    )

    # fig3: the discrete relaxation spectrum — the fitted Prony coefficients
    # as dots at (tau_i, E_i) — with the equilibrium term, when present and
    # nonzero, drawn as a horizontal long-term-modulus reference line. Unlike
    # fig2's basis overlay this is the figure's primary content, so
    # fit_settings does not alter it.
    solid = len(E_i) != len(tau_i)
    spectrum_df = pd.DataFrame({
        "Time": tau_i,
        "E": E_i[solid:],
        "Type": f"{N_nz}-Term Prony",
    })
    fig3 = px.scatter(
        spectrum_df, x="Time", y="E",
        log_x=True, log_y=True,
        color="Type", symbol="Type",
        labels={"Time": "Relaxation Time, 𝜏 (s)", "E": "Prony Coefficient, Eᵢ (Pa)"},
    )
    plateau = solid and E_i[0] > 0
    if plateau:
        fig3.add_trace(go.Scatter(
            x=[tau_i.min(), tau_i.max()],
            y=[E_i[0], E_i[0]],
            mode="lines",
            line=dict(dash="dash", color=_PLATEAU_COLOR),
            name="Long-Term Modulus",
        ))
    fig3.update_layout(
        autosize=False, margin=dict(l=80, r=60, t=60, b=80),
        legend_title="Type",
    )

    if not fit_settings:
        fig2 = fig2a

    if covariance is not None:
        sigma = relaxation_sigma(relax['Time'].to_numpy(), tau_i, E_i,
                                 covariance)
        _add_ribbons(fig2, [('x', 'y', sigma, True)])
        sigma_log = sigma_log_coefficients(covariance)
        plus, minus = spectrum_error_bars(
            E_i[solid:], sigma_log[-len(tau_i):])
        fig3.update_traces(
            error_y=dict(type='data', symmetric=False,
                         array=plus, arrayminus=minus),
            selector=dict(name=f"{N_nz}-Term Prony"))
        if plateau and len(sigma_log) == len(tau_i) + 1:
            _add_plateau_band(fig3, tau_i, E_i[0], sigma_log[0])

    _pin_y_ranges(fig2, np.min(tau_i), np.max(tau_i))
    for fig in (fig2, fig3):
        fig.update_xaxes(exponentformat='power')
        fig.update_yaxes(exponentformat='power')
    return fig2, fig3


def _plateau_bounds(E_eq, sigma_log_eq) -> tuple:
    """The 1-sigma interval of E_eq, as plain floats."""
    lower, upper = coefficient_bounds([E_eq], [sigma_log_eq])
    return float(lower[0]), float(upper[0])


def _add_plateau_band(fig, tau_i, E_eq, sigma_log_eq) -> None:
    """Draw the E_eq 1-sigma band under every trace of the spectrum."""
    lower, upper = _plateau_bounds(E_eq, sigma_log_eq)
    common = dict(x=[tau_i.min(), tau_i.max()], mode='lines',
                  line=dict(width=0), hoverinfo='skip',
                  name=_CREDIBLE_BAND, legendgroup=_CREDIBLE_BAND)
    _add_traces_underneath(fig, [
        go.Scatter(y=[lower, lower], showlegend=False, **common),
        go.Scatter(y=[upper, upper], fill='tonexty',
                   fillcolor=_rgba(_PLATEAU_COLOR, _BAND_ALPHA),
                   showlegend=True, **common)])


def _build_coef_records(tau_i: np.ndarray, E_i: np.ndarray,
                        covariance=None) -> list:
    """
    Build the Prony coefficient table as a list of records.

    Parameters:
        tau_i (numpy.ndarray): Prony relaxation times.
        E_i (numpy.ndarray): Prony coefficients (length tau_i or tau_i + 1).
        covariance (numpy.ndarray): Covariance of the log-coefficients, or
            None; with len(tau_i) rows, or one more with the equilibrium
            row first.

    Returns:
        list: List of dicts with keys 'i', 'tau_i', 'E_i' — one per nonzero
        coefficient, with 'i' the original (pre-filter) index. With a
        covariance, also 'E_i_lower' and 'E_i_upper': the 1-sigma interval
        fig3 draws as error bars, in Pa. A nonzero equilibrium modulus adds
        a last row with 'i' = len(tau_i) and 'tau_i' the string 'inf'; its
        bounds are fig3's long-term-modulus band, collapsed onto E_eq when
        the covariance has no equilibrium row (E_eq then carries no
        uncertainty, as in relaxation_sigma).
    """
    N = len(tau_i)
    E_terms = np.asarray(E_i, dtype=float)[len(E_i) - N:]
    coef_df = pd.DataFrame({"tau_i": tau_i, "E_i": E_terms})
    if covariance is not None:
        sigma_log = sigma_log_coefficients(covariance)
        coef_df["E_i_lower"], coef_df["E_i_upper"] = coefficient_bounds(
            E_terms, sigma_log[-N:])
    coef_df = coef_df[coef_df.E_i != 0].reset_index(drop=False)
    coef_df = coef_df.rename(columns={'index': 'i'})
    records = coef_df.to_dict("records")
    if len(E_i) == N + 1 and E_i[0] > 0:
        row = {'i': N, 'tau_i': 'inf', 'E_i': float(E_i[0])}
        if covariance is not None:
            sigma_log_eq = sigma_log[0] if len(sigma_log) == N + 1 else 0.0
            row['E_i_lower'], row['E_i_upper'] = _plateau_bounds(
                E_i[0], sigma_log_eq)
        records.append(row)
    return records


# Rows in the model-only shift table (no measured temperatures to anchor to,
# so the dense evaluation grid is thinned to a CSV-friendly size).
_SHIFT_TABLE_MAX_ROWS = 50


def _build_shift_figure(shiftData, shift_model, Tg, TC, C1, C2, Ea, a_T_ref,
                        data_T_range, chi2_reduced, bt_points=None) -> tuple:
    """
    Build the shift-factor figure (a_T vs Temperature, log-y) and its table.

    Draws the uploaded shift factors as markers ("Experiment") when a shift
    file is present, and the WLF or hybrid model as a dashed curve when its
    parameters are complete — either alone is enough for a figure. The curve
    is evaluated on a dense grid spanning the union of the shift file's and
    the viscoelastic data's temperature ranges, and masked to the same
    |log10 a_T| <= MAX_ABS_LOG10_SHIFT window the transform applies, so a
    nearby WLF pole shows as a gap instead of distorting the axis (or, for
    hybrid, raising — see below).

    Parameters:
        shiftData: Optional {'Temperature': ..., 'a_T': ...} mapping from
            upload_init(..., 'shift'); falsy for none.
        shift_model (str): 'WLF', 'hybrid', 'manual', or 'none'/None. Only
            'WLF' and 'hybrid' can draw a model curve.
        Tg, TC, C1, C2, Ea: Shift-model parameters; the curve is skipped
            unless its model's full set is present (Tg/C1/C2 for WLF,
            TC/C1/C2/Ea for hybrid).
        a_T_ref (float): Vertical offset for the model curve — the data's
            shift factor at the model's anchor, co-fitted by
            fit_wlf_coefficients (at Tg) or fit_hybrid_coefficients (at TC).
            None falls back to 1.0, which is right when no shift file was
            fitted (the model is then its own reference) and wrong for a file
            referenced anywhere else.
        data_T_range (tuple): (min, max) temperature of the viscoelastic
            data, or None when no temperature axis exists.
        chi2_reduced (float): Fit-time reduced chi-squared to stamp on the
            figure, or None for no stamp. Passed through from the client
            because only the fit (in /fit-shift/) knows how many parameters
            were free; recomputing here would use a different dof convention.
        bt_points (tuple): (temperatures, a_T) of a Booij-Thoone transform,
            one per distinct kept temperature, ascending; see
            _build_bt_shift_figure, which then draws the figure instead.

    Returns:
        tuple: (fig, records) — the figure (empty go.Figure() when neither
        markers nor curve are drawable, matching the other conditional
        figures) and the table rows behind it: the shift file's own
        {'Temperature', 'a_T'} when it is present and no curve is drawn, at
        the measured temperatures ({'Temperature', 'a_T (measured)',
        'a_T (model)'}) when both are, else the masked model grid thinned to
        _SHIFT_TABLE_MAX_ROWS rows of {'Temperature', 'a_T (model)'}. All
        values are Python floats (the route serializes with stdlib json,
        which rejects numpy scalars); 'a_T (model)' is None where the model
        is absent or outside the valid window.
    """
    T_meas = a_meas = None
    if shiftData:
        shift_df = pd.DataFrame(shiftData)
        # The legacy positional shift form has no Temperature column; without
        # one there is nowhere on the T axis to put the markers, so only the
        # model curve (if any) is drawn. The temperature branch synthesizes
        # the pairing before calling, so its positional markers still appear.
        if 'Temperature' in shift_df.columns:
            T_meas = shift_df['Temperature'].to_numpy(dtype=float)
            a_meas = shift_df['a_T'].to_numpy(dtype=float)
    if bt_points is not None:
        return _build_bt_shift_figure(T_meas, a_meas, bt_points, Tg)

    curve_ready = (
        (shift_model == 'WLF'
         and Tg is not None and C1 is not None and C2 is not None)
        or (shift_model == 'hybrid'
            and TC is not None and C1 is not None and C2 is not None
            and Ea is not None)
    )

    def eval_log10(T_arr):
        """log10(a_T) of the model at T_arr; non-finite/out-of-window -> nan."""
        if shift_model == 'WLF':
            with np.errstate(divide='ignore', invalid='ignore'):
                log10_a = wlf_log10_shift(
                    T_arr, Tg, C1, C2,
                    a_T_ref if a_T_ref is not None else 1.0,
                )
        else:
            # hybrid_shift raises ValueError at a hand-entered pole (fitted
            # parameters cannot reach one: C2 is floored at 1 and its WLF
            # branch only sees T > TC). No curve is better than a 500.
            try:
                log10_a = np.log10(hybrid_shift(
                    T_arr, TC, C1, C2, Ea,
                    a_T_ref if a_T_ref is not None else 1.0, True,
                ))
            except ValueError:
                return np.full_like(T_arr, np.nan)
        return np.where(
            np.isfinite(log10_a) & (np.abs(log10_a) <= MAX_ABS_LOG10_SHIFT),
            log10_a, np.nan,
        )

    frames = []
    if T_meas is not None:
        frames.append(pd.DataFrame({
            'Temperature': T_meas, 'a_T': a_meas, 'Type': 'Experiment',
        }))
    model_label = f"{shift_model} fit"
    grid_log10 = None
    if curve_ready:
        spans = [(float(np.min(T_meas)), float(np.max(T_meas)))] \
            if T_meas is not None else []
        if data_T_range is not None:
            spans.append((float(data_T_range[0]), float(data_T_range[1])))
        if spans:
            grid = np.linspace(min(lo for lo, _ in spans),
                               max(hi for _, hi in spans), 200)
            grid_log10 = eval_log10(grid)
            keep = np.isfinite(grid_log10)
            if np.any(keep):
                frames.append(pd.DataFrame({
                    'Temperature': grid[keep],
                    'a_T': 10.0 ** grid_log10[keep],
                    'Type': model_label,
                }))
            else:
                grid_log10 = None

    if not frames:
        return go.Figure(), []

    fig = px.line(
        pd.concat(frames, ignore_index=True),
        x='Temperature', y='a_T',
        log_y=True,
        color='Type', line_dash='Type',
        line_dash_map={'Experiment': 'solid', model_label: 'dash'},
        labels={'Temperature': 'Temperature (C)',
                # Plotly renders HTML in axis titles, so the subscript can be
                # a real capital T (the tab label makes do with Unicode ₜ).
                'a_T': 'Shift Factor, a<sub>T</sub>'},
    )
    fig.update_traces(mode='markers', selector=dict(name='Experiment'))
    fig.update_layout(
        autosize=False, margin=dict(l=80, r=60, t=60, b=80),
        legend_title='Type',
    )
    fig.update_yaxes(exponentformat='power')
    if chi2_reduced is not None:
        _stamp_notice((fig,), f"misfit (χ²/ν) = {chi2_reduced:.3g} | lower is better")

    if T_meas is not None and not curve_ready:
        records = [{'Temperature': float(t), 'a_T': float(a)}
                   for t, a in zip(T_meas, a_meas)]
    elif T_meas is not None:
        model_at_meas = eval_log10(T_meas)
        records = [
            {'Temperature': float(t), 'a_T (measured)': float(m),
             'a_T (model)': None if np.isnan(v) else float(10.0 ** v)}
            for t, m, v in zip(T_meas, a_meas, model_at_meas)
        ]
    else:
        keep = np.isfinite(grid_log10)
        step = max(1, int(np.ceil(np.count_nonzero(keep) / _SHIFT_TABLE_MAX_ROWS)))
        records = [
            {'Temperature': float(t), 'a_T (model)': float(10.0 ** v)}
            for t, v in zip(grid[keep][::step], grid_log10[keep][::step])
        ]
    return fig, records


_BT_LABEL = 'Booij–Thoone a_T'


def _reference_scale(T_meas, a_meas, T_ref):
    """
    The measured table's a_T at T_ref, interpolated in log10 a_T, or None
    when the table does not reach T_ref (inclusive) with a usable row.
    Rows with a non-positive or non-finite a_T are ignored and repeated
    temperatures are averaged in log10 a_T.
    """
    usable = np.isfinite(T_meas) & np.isfinite(a_meas) & (a_meas > 0)
    if T_ref is None or not np.any(usable):
        return None
    T_u, inverse = np.unique(T_meas[usable], return_inverse=True)
    log_a = (np.bincount(inverse, weights=np.log10(a_meas[usable]))
             / np.bincount(inverse))
    if not T_u[0] <= T_ref <= T_u[-1]:
        return None
    return float(10.0 ** np.interp(T_ref, T_u, log_a))


def _build_bt_shift_figure(T_meas, a_meas, bt_points, Tg):
    """
    The shift figure and table of a Booij-Thoone transform.

    BT's a_T is drawn as markers at the sweep's kept temperatures, with no
    curve between them, and the table is those points as {'Temperature',
    'a_T'}, so it reads back as a shift-factor file. A measured table
    (T_meas, a_meas), shown for comparison only, is drawn as its own
    markers, and BT's markers are multiplied for display by the table's
    a_T at Tg so both share one reference; when the table does not reach
    Tg, BT is drawn unscaled with a notice. The echoed a_T_ref and
    chi2_reduced belong to the WLF/hybrid fits and are not used.
    """
    T_bt = np.asarray(bt_points[0], dtype=float)
    a_bt = np.asarray(bt_points[1], dtype=float)
    records = [{'Temperature': float(t), 'a_T': float(a)}
               for t, a in zip(T_bt, a_bt)]
    frames, scale, unaligned = [], 1.0, False
    if T_meas is not None:
        frames.append(pd.DataFrame({
            'Temperature': T_meas, 'a_T': a_meas, 'Type': 'Experiment',
        }))
        found = _reference_scale(T_meas, a_meas, Tg)
        if found is None:
            unaligned = True
        else:
            scale = found
    frames.append(pd.DataFrame({
        'Temperature': T_bt, 'a_T': scale * a_bt, 'Type': _BT_LABEL,
    }))
    fig = px.line(
        pd.concat(frames, ignore_index=True),
        x='Temperature', y='a_T', log_y=True, color='Type',
        labels={'Temperature': 'Temperature (C)',
                'a_T': 'Shift Factor, a<sub>T</sub>'},
    )
    fig.update_traces(mode='markers')
    fig.update_layout(
        autosize=False, margin=dict(l=80, r=60, t=60, b=80),
        legend_title='Type',
    )
    fig.update_yaxes(exponentformat='power')
    if unaligned:
        _stamp_notice((fig,), (
            f"the shift-factor file does not reach the reference temperature "
            f"{Tg:g} °C, so it and Booij–Thoone are not aligned"))
    return fig, records
