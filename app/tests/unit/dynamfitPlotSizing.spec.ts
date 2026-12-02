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

describe('targetPlotHeight', () => {
  it('makes the plot area 0.6 of its width when the window has room', () => {
    expect(targetPlotHeight(700, 140, 2000)).toBeCloseTo(420);
  });

  it('keeps a narrow plot area at least 260 px tall', () => {
    expect(targetPlotHeight(300, 140, 2000)).toBe(260);
  });

  it('caps the plot area so it and its margins fill at most 0.7 of the window', () => {
    // 0.7 × 900 = 630 px for the whole figure, less 140 px of margins.
    expect(targetPlotHeight(1400, 140, 900)).toBeCloseTo(490);
  });

  it('keeps the 260 px floor when the window cap falls below it', () => {
    // The cap would be 0.7 × 300 − 140 = 70 px; the page scrolls instead.
    expect(targetPlotHeight(700, 140, 300)).toBe(260);
  });

  it('follows the width in a tall window and the cap in a short one', () => {
    expect(targetPlotHeight(1000, 140, 2000)).toBeCloseTo(600);
    expect(targetPlotHeight(1000, 140, 900)).toBeCloseTo(490);
  });

  it('gives the plot area less height when the margins grow under a window cap', () => {
    expect(targetPlotHeight(1400, 240, 900)).toBeCloseTo(390);
  });

  it('returns the ratio height when it lands exactly on the window cap', () => {
    // 0.6 × 1000 = 600 and 0.7 × 1000 − 100 = 600.
    expect(targetPlotHeight(1000, 100, 1000)).toBeCloseTo(600);
  });

  it('keeps the floor when the margins alone exceed the window share', () => {
    expect(targetPlotHeight(1400, 800, 900)).toBe(MIN_PLOT_AREA_HEIGHT);
  });
});
