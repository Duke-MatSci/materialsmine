"""
Shared readers for Tri-VE figure JSON (test_update_line_chart,
test_routes_e2e). Underscore-prefixed so it is never collected as a test
module.

They read the JSON a client receives, so a figure built by update_line_chart
goes through json.loads(fig.to_json()) first.
"""
import base64
import json
import re

import numpy as np


NOTICE_NAME = 'figure-notice'


def figure_json(fig):
    """The JSON a client receives for a plotly Figure."""
    return json.loads(fig.to_json())


def _values(v):
    """A serialized array: a plain list or plotly's base64 typed array."""
    if v is None:
        return np.array([])
    if isinstance(v, dict):
        return np.frombuffer(base64.b64decode(v['bdata']),
                             dtype=np.dtype(v['dtype'])).astype(float)
    return np.array([np.nan if x is None else x for x in v], dtype=float)


def trace_x(trace):
    """A trace's x values as floats."""
    return _values(trace.get('x'))


def trace_y(trace):
    """A trace's y values as floats."""
    return _values(trace.get('y'))


def facet_axes(fig_json):
    """The x axes the figure's traces are drawn on, one per facet."""
    return {t.get('xaxis') or 'x' for t in fig_json['data']}


def panel_values(fig_json, panel, name):
    """
    (x, y) of the one trace whose name contains name, on the panel whose
    title, centred above it, reads 'Modulus=<panel>'.
    """
    layout = fig_json['layout']
    (title,) = [a for a in layout['annotations']
                if a.get('text') == f'Modulus={panel}']
    (axis,) = [key for key, v in layout.items() if key.startswith('xaxis')
               and v['domain'][0] <= title['x'] <= v['domain'][1]]
    (trace,) = [t for t in fig_json['data'] if name in (t.get('name') or '')
                and 'xaxis' + (t.get('xaxis') or 'x')[1:] == axis]
    return trace_x(trace), trace_y(trace)


def vertical_lines(fig_json):
    """
    Every vertical line drawn on a data x axis, as (axis, x) pairs.

    A line counts however it is drawn: a layout shape with x0 equal to x1 on
    an axis reference, or a trace whose points all share one x. One of zero
    height shows nothing, so it is not counted. Positions are
    data values on log axes too, which is where plotly places shapes.
    """
    lines = []
    for s in fig_json.get('layout', {}).get('shapes', None) or []:
        xref = s.get('xref', 'x')
        if xref == 'paper' or xref.endswith('domain'):
            continue
        x0, x1 = s.get('x0'), s.get('x1')
        if x0 is not None and x0 == x1 and s.get('y0') != s.get('y1'):
            lines.append((xref, float(x0)))
    for t in fig_json['data']:
        x = trace_x(t)
        if (len(x) >= 2 and np.all(np.isfinite(x)) and np.all(x == x[0])
                and np.nanmin(trace_y(t)) < np.nanmax(trace_y(t))):
            lines.append((t.get('xaxis') or 'x', float(x[0])))
    return lines


def notices(fig_json):
    """The text of every caption stamped above the plot."""
    return [a.get('text', '') for a in
            fig_json.get('layout', {}).get('annotations', None) or []
            if a.get('name') == NOTICE_NAME]


def numbers_in(text):
    """Every decimal number written in text, either minus sign accepted."""
    return [float(m.replace('−', '-'))
            for m in re.findall(r'[-−]?\d+(?:\.\d+)?', text)]


def names_number(text, value, tol=0.06):
    """True when text writes value, to one decimal place or better."""
    return any(abs(n - value) <= tol for n in numbers_in(text))


def states_count(text, n, total):
    """True when text says 'n of total', in that order."""
    return re.search(rf'(?<![\d.]){n} of {total}(?![\d.])', text) is not None
