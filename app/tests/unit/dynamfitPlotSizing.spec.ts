/**
 * Pure helper tests — no DOM needed, and the jsdom environment cannot boot in
 * the client image (canvas native binding is unbuilt there).
 *
 * @jest-environment node
 */
import {
  groupNoticeParts,
  splitChart,
  NOTICE_FREE_TOP_MARGIN,
  DEFAULT_MARGIN,
  targetPlotHeight,
  MIN_PLOT_AREA_HEIGHT,
  FIGURE_BOTTOM_GAP,
  STACKED_LAYOUT_WIDTH,
  figureRoom,
  buildLayout,
  NARROW_WIDTH,
  LEGEND_DROP_PX,
  PLOT_UIREVISION,
  heightCorrection,
} from '@/composables/useDynamfitPlotSizing';

// Undo the grouping: a wrapped line ends in a non-breaking space and a pipe, which reads as the
// plain ' | ' separator once the groups are laid end to end again.
const rejoin = (groups: string[]): string => groups.join(' ').replace(/\u00a0\|/g, ' |');

describe('groupNoticeParts', () => {
  it('pairs four parts from the end so "lower is better" stays with its stat', () => {
    expect(
      groupNoticeParts('misfit 0.12 | curvature 3.4 | surprisal 5.6 | lower is better')
    ).toEqual(['misfit 0.12 | curvature 3.4\u00a0|', 'surprisal 5.6 | lower is better']);
  });

  it('leaves the leading part alone when three parts are paired from the end', () => {
    expect(groupNoticeParts('a | b | c')).toEqual(['a\u00a0|', 'b | c']);
  });

  it('ends every group but the last with a non-breaking space and a pipe', () => {
    // Five parts give two groups that wrap, so both must carry the separator.
    expect(groupNoticeParts('a | b | c | d | e')).toEqual(['a\u00a0|', 'b | c\u00a0|', 'd | e']);
  });

  it('keeps a two-part shift-fit stamp as one group', () => {
    expect(groupNoticeParts('misfit 0.03 | lower is better')).toEqual([
      'misfit 0.03 | lower is better',
    ]);
  });

  it('returns a notice with no separator unchanged as its only group', () => {
    const text = 'If the error profile is accurate, try a relaxation grid of 21';
    expect(groupNoticeParts(text)).toEqual([text]);
  });

  it('returns one empty group for an empty notice', () => {
    expect(groupNoticeParts('')).toEqual(['']);
  });

  it('neither drops nor reorders parts', () => {
    const notices = [
      'misfit 0.12 | curvature 3.4 | surprisal 5.6 | lower is better',
      'a | b | c',
      'a | b | c | d | e',
      'misfit 0.03 | lower is better',
      'If the error profile is accurate, try a relaxation grid of 21',
      '',
    ];
    for (const text of notices) {
      expect(rejoin(groupNoticeParts(text))).toBe(text);
    }
  });
});

describe('splitChart', () => {
  const readout = 'misfit 0.12 | curvature 3.4 | surprisal 5.6 | lower is better';
  const gridSuggestion = 'If the error profile is accurate, try a relaxation grid of 21';

  // A server stamp in the shape the Tri-VE figures carry; row 0 sits nearest the plot.
  const stamp = (text: string, y: number) => ({
    name: 'figure-notice',
    text,
    xref: 'paper',
    yref: 'paper',
    x: 1.0,
    y,
    xanchor: 'right',
    yanchor: 'bottom',
    showarrow: false,
    font: { size: 11, color: 'gray' },
  });
  const facetTitle = (text: string, x: number) => ({
    text,
    xref: 'paper',
    yref: 'paper',
    x,
    y: 1.0,
    showarrow: false,
  });
  const cutoffLabel = {
    text: 'pole cutoff',
    xref: 'x',
    yref: 'paper',
    x: 3.5,
    y: 0.95,
    showarrow: false,
    font: { size: 10, color: 'gray' },
  };
  const traces = () => [
    { type: 'scatter', mode: 'markers', name: 'E1', x: [0.1, 1, 10], y: [3.2, 2.9, 2.1] },
    { type: 'scatter', mode: 'lines', name: 'fit', x: [0.1, 1, 10], y: [3.1, 2.8, 2.2] },
  ];
  const chartWith = (annotations: object[], margin: object) => ({
    data: traces(),
    layout: {
      title: { text: 'Storage modulus' },
      xaxis: { type: 'log', title: { text: 'Frequency (rad/s)' } },
      legend: { x: 1.1 },
      margin,
      annotations,
    },
  });

  it('returns an empty figure with the default margin when there is no chart', () => {
    for (const chart of [null, undefined, {}]) {
      expect(splitChart(chart)).toEqual({
        data: [],
        layout: { margin: { t: 40, b: 40, l: 40, r: 40 } },
        notices: [],
      });
    }
  });

  it('removes the stamps and keeps every other annotation in its original order', () => {
    const chart = chartWith(
      [
        facetTitle("E'", 0.25),
        stamp(readout, 1.06),
        facetTitle("E''", 0.75),
        cutoffLabel,
        stamp(gridSuggestion, 1.125),
      ],
      { t: 82 }
    );
    expect(splitChart(chart).layout.annotations).toEqual([
      facetTitle("E'", 0.25),
      facetTitle("E''", 0.75),
      cutoffLabel,
    ]);
  });

  it('lists the stamps top row first, each grouped for wrapping', () => {
    const expected = [groupNoticeParts(gridSuggestion), groupNoticeParts(readout)];
    const bottomFirst = chartWith([stamp(readout, 1.06), stamp(gridSuggestion, 1.125)], {
      t: 82,
    });
    const topFirst = chartWith([stamp(gridSuggestion, 1.125), stamp(readout, 1.06)], { t: 82 });
    expect(splitChart(bottomFirst).notices).toEqual(expected);
    expect(splitChart(topFirst).notices).toEqual(expected);
  });

  it("lays the chart's own margin over the default key by key", () => {
    const chart = chartWith([facetTitle("E'", 0.25)], { l: 70, r: 120 });
    expect(splitChart(chart).layout.margin).toEqual({ t: 40, b: 40, l: 70, r: 120 });
  });

  it('drops the top margin the stamps needed once they are lifted out', () => {
    const chart = chartWith([stamp(readout, 1.06), stamp(gridSuggestion, 1.125)], {
      t: 82,
      l: 70,
      r: 120,
    });
    expect(splitChart(chart).layout.margin).toEqual({ t: 60, b: 40, l: 70, r: 120 });
  });

  it('frees the top margin for a single stamp even when the chart set no top', () => {
    const chart = chartWith([stamp(readout, 1.06)], { l: 70 });
    const { layout, notices } = splitChart(chart);
    expect(notices).toEqual([groupNoticeParts(readout)]);
    expect(layout.margin).toEqual({ ...DEFAULT_MARGIN, t: NOTICE_FREE_TOP_MARGIN, l: 70 });
  });

  it("keeps the chart's own top margin when it carries no stamps", () => {
    const chart = chartWith([facetTitle("E'", 0.25), cutoffLabel], { t: 90 });
    const { layout, notices } = splitChart(chart);
    expect(notices).toEqual([]);
    expect(layout.margin).toEqual({ ...DEFAULT_MARGIN, t: 90 });
  });

  it('passes the traces and every other layout key through unchanged', () => {
    const chart = chartWith([stamp(readout, 1.06), facetTitle("E'", 0.25)], { t: 60 });
    const { data, layout } = splitChart(chart);
    expect(data).toEqual(traces());
    expect(layout.title).toEqual({ text: 'Storage modulus' });
    expect(layout.xaxis).toEqual({ type: 'log', title: { text: 'Frequency (rad/s)' } });
    expect(layout.legend).toEqual({ x: 1.1 });
  });

  it('leaves the input chart untouched', () => {
    const chart = chartWith(
      [facetTitle("E'", 0.25), stamp(readout, 1.06), stamp(gridSuggestion, 1.125)],
      { t: 82, l: 70 }
    );
    const before = JSON.parse(JSON.stringify(chart));
    splitChart(chart);
    expect(chart).toEqual(before);
  });

  it('reads a chart with no layout as one with no stamps', () => {
    const { data, layout, notices } = splitChart({ data: traces() });
    expect(data).toEqual(traces());
    expect(layout.margin).toEqual({ ...DEFAULT_MARGIN });
    expect(notices).toEqual([]);
  });

  it('reads a layout with no annotations as one with no stamps', () => {
    const chart = { data: traces(), layout: { legend: { x: 1.1 }, margin: { t: 90 } } };
    const { layout, notices } = splitChart(chart);
    expect(notices).toEqual([]);
    expect(layout.margin).toEqual({ ...DEFAULT_MARGIN, t: 90 });
    expect(layout.legend).toEqual({ x: 1.1 });
  });
});

// The third argument of the sizing rules is the room in px figureRoom gives: at desktop widths, from the figure's top on the page's
// first screen to the bottom of the window. At 1920×940 the Complex figure starts 364 px down
// (576 px of room) and the Relaxation figure, with no notices above it, 342 px down (598 px).
describe('targetPlotHeight', () => {
  it('makes the plot area 0.6 of its width when the window has room', () => {
    expect(targetPlotHeight(700, 140, 2000)).toBeCloseTo(420);
  });

  it('keeps a narrow plot area at least 260 px tall', () => {
    expect(targetPlotHeight(300, 140, 2000)).toBe(260);
  });

  it('caps the plot area so the figure ends 24 px above the window bottom', () => {
    // 576 px of room, less the 24 px gap, leaves 552 px for the figure and 412 px for its plot.
    expect(targetPlotHeight(1400, 140, 576)).toBeCloseTo(412);
    expect(targetPlotHeight(1400, 140, 576) + 140).toBeCloseTo(576 - FIGURE_BOTTOM_GAP);
  });

  it('gives a figure that starts lower on the screen a shorter plot area', () => {
    expect(targetPlotHeight(1400, 140, 576)).toBeCloseTo(412);
    expect(targetPlotHeight(1400, 140, 598)).toBeCloseTo(434);
  });

  it('keeps the 260 px floor when the window cap falls below it', () => {
    // The cap would be 300 − 24 − 140 = 136 px; the page scrolls instead.
    expect(targetPlotHeight(700, 140, 300)).toBe(260);
  });

  it('follows the width in a tall window and the cap in a short one', () => {
    expect(targetPlotHeight(1000, 140, 2000)).toBeCloseTo(600);
    expect(targetPlotHeight(1000, 140, 576)).toBeCloseTo(412);
  });

  it('gives the plot area less height when the margins grow under a window cap', () => {
    expect(targetPlotHeight(1400, 240, 576)).toBeCloseTo(312);
  });

  it('returns the ratio height when it lands exactly on the window cap', () => {
    // 0.6 × 1000 = 600 and 724 − 24 − 100 = 600.
    expect(targetPlotHeight(1000, 100, 724)).toBeCloseTo(600);
  });

  it('keeps the floor when the margins alone exceed the room in the window', () => {
    expect(targetPlotHeight(1400, 800, 900)).toBe(MIN_PLOT_AREA_HEIGHT);
  });
});

describe('figureRoom', () => {
  it("gives a desktop figure the room from its first-screen top to the window's bottom", () => {
    // 1920×940 with the figure starting 462 px down on the first screen.
    expect(figureRoom(1920, 940, 462)).toBe(478);
  });

  it('gives a figure under a stacked settings panel the whole window height', () => {
    // At 768×1024 the settings panel sits above the plots, so the figure starts at 1012 px,
    // past the first screen; it gets one window to fit in once the user scrolls to it.
    expect(figureRoom(768, 1024, 1012)).toBe(1024);
  });

  it('sizes a figure under a stacked settings panel by the ratio, not the floor', () => {
    expect(targetPlotHeight(700, 100, figureRoom(768, 1024, 1012))).toBeCloseTo(420);
  });

  it('stacks below a 960 px window width and measures from the top at it', () => {
    expect(figureRoom(959, 1024, 500)).toBe(1024);
    expect(figureRoom(960, 1024, 500)).toBe(524);
    expect(figureRoom(STACKED_LAYOUT_WIDTH, 1024, 500)).toBe(524);
  });
});

describe('buildLayout', () => {
  // A layout in the shape splitChart returns: a full margin, and the server's legend at x 1.1.
  // It also carries the sizing keys the server may send, which a draw must replace.
  const base = (margin = { t: 60, b: 40, l: 40, r: 40 }) => ({
    title: { text: 'Storage modulus' },
    xaxis: { type: 'log', title: { text: 'Frequency (rad/s)' }, range: [-1, 2] },
    yaxis: { title: { text: "E' (MPa)" } },
    legend: { x: 1.1, title: { text: 'Temperature' }, font: { size: 10 } },
    margin,
    annotations: [{ text: "E'", xref: 'paper', yref: 'paper', x: 0.25, y: 1.0, showarrow: false }],
    autosize: true,
    width: 500,
    height: 300,
    uirevision: 'server',
  });
  const withoutLegend = () => {
    const layout: Record<string, unknown> = base();
    delete layout.legend;
    return layout;
  };
  const overrideFields = { orientation: 'h', x: 0, xanchor: 'left', yanchor: 'top' };

  it('sizes a wide figure by the plot-area ratio when the window has room', () => {
    // Plot width 860 gives 516 px under a cap of 650 − 24 − 100 = 526.
    const layout = buildLayout(base(), 940, 650);
    expect(layout.width).toBe(940);
    expect(layout.height).toBe(616);
  });

  it('sizes a figure by the window cap when the window is short', () => {
    // The ratio would give 516 px; the cap is 576 − 24 − 100 = 452.
    expect(buildLayout(base(), 940, 576).height).toBe(552);
  });

  it('keeps the plot area at its floor for a very narrow figure', () => {
    expect(buildLayout(base(), 400, 800).height).toBe(360);
  });

  it('takes the left and right margins out of the width before sizing', () => {
    // Plot width 940 − 70 − 120 = 750 gives 450 px.
    const layout = buildLayout(base({ t: 60, b: 40, l: 70, r: 120 }), 940, 2000);
    expect(layout.height).toBe(550);
  });

  it('rounds the figure height to the nearest pixel', () => {
    // Plot widths 507 and 508 give 304.2 and 304.8 px of plot area.
    expect(buildLayout(base(), 587, 800).height).toBe(404);
    expect(buildLayout(base(), 588, 800).height).toBe(405);
  });

  it("replaces the server's sizing keys so the figure keeps its size and the user's zoom", () => {
    const layout = buildLayout(base(), 940, 900);
    expect(layout.autosize).toBe(false);
    expect(layout.uirevision).toBe(PLOT_UIREVISION);
    expect(layout.width).toBe(940);
    expect(layout.height).toBe(616);
  });

  it('moves the legend under the plot of a narrow figure and keeps its other fields', () => {
    const legend = buildLayout(base(), 587, 800).legend;
    expect(legend.y).toBeCloseTo(-64 / 304.2, 6);
    expect({ ...legend, y: null }).toEqual({
      title: { text: 'Temperature' },
      font: { size: 10 },
      ...overrideFields,
      y: null,
    });
  });

  it('drops the legend the same gap below a plot area held at its floor', () => {
    const legend = buildLayout(base(), 400, 800).legend;
    expect(legend.y).toBeCloseTo(-LEGEND_DROP_PX / MIN_PLOT_AREA_HEIGHT, 6);
  });

  it('moves the legend just below the narrow width but not at it', () => {
    const below = buildLayout(base(), NARROW_WIDTH - 1, 2000).legend;
    expect(below.orientation).toBe('h');
    expect(below.x).toBe(0);
    expect(buildLayout(base(), NARROW_WIDTH, 2000).legend).toEqual(base().legend);
  });

  it("keeps the server's legend unchanged on a figure at least the narrow width", () => {
    for (const width of [720, 940]) {
      expect(buildLayout(base(), width, 900).legend).toEqual({
        x: 1.1,
        title: { text: 'Temperature' },
        font: { size: 10 },
      });
    }
  });

  it('gives a narrow figure with no base legend only the below-plot placement', () => {
    const legend = buildLayout(withoutLegend(), 587, 800).legend;
    expect(legend.y).toBeCloseTo(-64 / 304.2, 6);
    expect({ ...legend, y: null }).toEqual({ ...overrideFields, y: null });
  });

  it('adds no legend to a wide figure with no base legend', () => {
    expect(buildLayout(withoutLegend(), 940, 900).legend).toBeUndefined();
  });

  it('passes every other layout key through unchanged', () => {
    const sized = { autosize: false, uirevision: PLOT_UIREVISION };
    expect(buildLayout(base(), 940, 900)).toEqual({
      ...base(),
      ...sized,
      width: 940,
      height: 616,
    });
    const narrow = buildLayout(base(), 587, 800);
    expect({ ...narrow, legend: null }).toEqual({
      ...base(),
      ...sized,
      width: 587,
      height: 404,
      legend: null,
    });
  });

  it('returns a copy that a draw can write into without touching the base', () => {
    for (const [width, room] of [
      [940, 900],
      [587, 800],
    ]) {
      const layout = base();
      const before = JSON.parse(JSON.stringify(layout));
      const result = buildLayout(layout, width, room);
      result.xaxis.range = [0, 1];
      result.legend.x = 5;
      result.legend.title.text = 'changed';
      result.margin.t = 0;
      result.annotations[0].x = 0.9;
      result.title.text = 'changed';
      expect(layout).toEqual(before);
    }
  });
});

describe('heightCorrection', () => {
  // What Plotly drew for a narrow figure: the legend below pushed the bottom margin to 119 px.
  // The left and right margins ride along, as they do in _fullLayout._size, and do not count.
  const drawn = { w: 483, h: 280, t: 60, b: 119, l: 64, r: 40 };

  it('grows the figure by the plot-area shortfall and drops a legend below 64 px under it', () => {
    // The cap is 800 − 24 − 179 = 597, so the plot area wants 0.6 × 483 = 289.8 px.
    const correction = heightCorrection(drawn, 459, 800, true);
    expect(correction?.height).toBe(469);
    expect(correction?.['legend.y']).toBeCloseTo(-64 / 289.8, 6);
    expect(Object.keys(correction ?? {}).sort()).toEqual(['height', 'legend.y']);
  });

  it('sets only the height when the legend sits on the right', () => {
    expect(heightCorrection(drawn, 459, 800, false)).toStrictEqual({ height: 469 });
  });

  it('shrinks the figure when its plot area came out taller than the window cap allows', () => {
    // The ratio would ask 0.6 × 700 = 420 px; the cap from the drawn margins is
    // 576 − 24 − 179 = 373 px, so the figure ends 24 px above the window bottom.
    const size = { w: 700, h: 400, t: 60, b: 119 };
    expect(heightCorrection(size, 579, 576, false)).toStrictEqual({ height: 552 });
    const correction = heightCorrection(size, 579, 576, true);
    expect(correction?.height).toBe(552);
    expect(correction?.['legend.y']).toBeCloseTo(-64 / 373, 6);
  });

  it('grows a narrow plot area to the 260 px floor and places the legend for that height', () => {
    // The ratio would ask 0.6 × 300 = 180 px, under the floor.
    const size = { w: 300, h: 200, t: 60, b: 119 };
    expect(heightCorrection(size, 379, 800, false)).toStrictEqual({ height: 439 });
    const correction = heightCorrection(size, 379, 800, true);
    expect(correction?.height).toBe(439);
    expect(correction?.['legend.y']).toBeCloseTo(-LEGEND_DROP_PX / MIN_PLOT_AREA_HEIGHT, 6);
  });

  it('reports a plot area within 2 px of its target as settled', () => {
    // A narrow plot area targets the 260 px floor exactly.
    for (const h of [258, 259.5, 260, 261, 262]) {
      for (const legendBelow of [true, false]) {
        expect(heightCorrection({ w: 300, h, t: 60, b: 119 }, 379, 800, legendBelow)).toBeNull();
      }
    }
  });

  it('corrects a plot area just over 2 px from its target, in either direction', () => {
    expect(heightCorrection({ w: 300, h: 262.4, t: 60, b: 119 }, 441, 800, false)).toStrictEqual({
      height: 439,
    });
    expect(heightCorrection({ w: 300, h: 257.6, t: 60, b: 119 }, 437, 800, false)).toStrictEqual({
      height: 439,
    });
  });
});

describe('buildLayout and heightCorrection', () => {
  it('leave a capped figure at its height once Plotly widens its bottom margin', () => {
    // The first draw caps the figure at 576 − 24 = 552 px. Plotly then widens the bottom margin
    // from 40 to 119 px, leaving 373 px of plot area, which is what the same cap allows.
    const base = { margin: { t: 60, b: 40, l: 40, r: 40 } };
    const height = buildLayout(base, 1200, 576).height;
    expect(height).toBe(552);
    const drawn = { w: 1120, h: height - 60 - 119, t: 60, b: 119 };
    expect(heightCorrection(drawn, height, 576, false)).toBeNull();
  });
});
