"""
Tri-VE: viscoelastic Prony-series fitting and time-temperature superposition.

The Flask blueprint in `routes` is mounted at /tri-ve; everything it calls
lives here, split by what each piece is responsible for. Reading order runs
bottom-up:

    prony        the Prony series itself — basis matrix, tau grid, the sizing
                 rule for an auto-chosen series, forward evaluation of the
                 complex and relaxation moduli
    objective    the penalized loss the fit minimizes, the log-spectrum
                 curvature its smoothness penalty is built from, and the
                 scaling that makes `smoothness` mesh-independent
    reduction    the chunked QR that compresses the weighted least-squares
                 problem to O(N) rows, and its content-addressed LRU cache;
                 also the probe-basis rank behind the term-count limit and
                 the probe resolution behind the grid-size suggestion,
                 and the fit-grid Gauss-Newton count that corrects it
    quality      scoring a converged fit: chi-squared per effective degree of
                 freedom, the Laplace
                 posterior of the smoothing weight, the spectrum's roughness
    fit          smooth_prony_fit — composes the four above into the single
                 call that turns data into (tau_i, E_i), failing fast with
                 a remedy when the Newton solve stalls; also tests whether
                 the equilibrium modulus is distinguishable from zero
    uncertainty  delta-method 1-sigma bands: the reported covariance carried
                 to the spectrum, the complex moduli and E(t), and the
                 measurement noise a prediction band adds to the moduli

    calibration  the Tg estimate from a temperature sweep's tan δ peak
    booij_thoone shift factors from a temperature sweep's own moduli
                 (Booij & Thoone 1982), and the rows whose loss is high
                 enough to refer to
    tts          applying Booij–Thoone or a shift-factor file to a data
                 frame, both directions

    figures      plotly figures, their captions, the uncertainty ribbons and
                 error bars, plot-trace thinning, the
                 shift-factor figure, and the coefficient table
    chart        update_line_chart — the whole pipeline, called by the route;
                 its grid-suggestion comment sets out that rule in full; and
                 the smoothness, relative-error and measurement-frequency
                 defaults, which mirror the frontend's

Public names are re-exported below. Private helpers (anything underscored) stay
in their own modules: import them from there, and note that monkeypatching one
in a test must target the defining module, not this package.
"""
import os
# OpenBLAS reads this when numpy first loads it, so it has to be set before any
# import of numpy. Importing ANY submodule of this package runs this file first,
# which makes it the one placement that covers every entry point into the fit.
# (app.config and the test modules set it too, for the same reason.)
os.environ['OPENBLAS_NUM_THREADS'] = '1'

from .booij_thoone import (  # noqa: E402
    BT_MIN_TAN_DELTA,
    booij_thoone_log10_shift,
    booij_thoone_window,
)
from .calibration import (  # noqa: E402
    argmax_peak,
    estimate_tg,
    peak_edge_warning,
)
from .chart import (  # noqa: E402
    EXPECTED_DOMAIN_COLUMNS,
    RELATIVE_ERROR_DEFAULT,
    SMOOTHNESS_DEFAULT,
    SWEEP_FREQUENCY_DEFAULT,
    update_line_chart,
)
from .fit import smooth_prony_fit  # noqa: E402
from .prony import (  # noqa: E402
    PRONY_TERMS_MAX,
    PRONY_TERMS_MIN,
    PRONY_TERMS_PER_DECADE,
    compute_complex,
    compute_relaxation_modulus,
    prony_basis,
    prony_relaxation_space,
    prony_terms_for_span,
)
from .reduction import (  # noqa: E402
    prony_noise_ceiling,
    prony_rank_limit,
    prony_resolution,
)
from .tts import (  # noqa: E402
    BT_FREQUENCY_DOMAIN_MESSAGE,
    VIS_REF_FREQUENCY,
    tts_frequency_to_temperature_V2,
    tts_temperature_to_frequency_V2,
)

__all__ = [
    'BT_FREQUENCY_DOMAIN_MESSAGE',
    'BT_MIN_TAN_DELTA',
    'EXPECTED_DOMAIN_COLUMNS',
    'PRONY_TERMS_MAX',
    'PRONY_TERMS_MIN',
    'PRONY_TERMS_PER_DECADE',
    'RELATIVE_ERROR_DEFAULT',
    'SMOOTHNESS_DEFAULT',
    'SWEEP_FREQUENCY_DEFAULT',
    'VIS_REF_FREQUENCY',
    'argmax_peak',
    'booij_thoone_log10_shift',
    'booij_thoone_window',
    'compute_complex',
    'compute_relaxation_modulus',
    'estimate_tg',
    'peak_edge_warning',
    'prony_basis',
    'prony_noise_ceiling',
    'prony_rank_limit',
    'prony_resolution',
    'prony_relaxation_space',
    'prony_terms_for_span',
    'smooth_prony_fit',
    'tts_frequency_to_temperature_V2',
    'tts_temperature_to_frequency_V2',
    'update_line_chart',
]
