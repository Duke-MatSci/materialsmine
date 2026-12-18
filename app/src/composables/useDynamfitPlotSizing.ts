/**
 * Pure sizing rules for a Tri-VE Plotly figure: lift the server's stamps out of a
 * chart, size its plot area to the window, and correct the height once Plotly has drawn it.
 */

/**
 * Split a Tri-VE figure notice on ' | ' into the groups its HTML line may wrap between.
 *
 * Parts pair from the end because a stamp's last part ("lower is better") qualifies the stat
 * before it and must not wrap away from it. Each group but the last ends with a non-breaking
 * space and a pipe, so the pipe can never start a wrapped line on its own.
 */
export function groupNoticeParts(text: string): string[] {
  const parts = text.split(' | ');
  const groups: string[] = [];
  for (let end = parts.length; end > 0; end -= 2) {
    groups.unshift(parts.slice(Math.max(0, end - 2), end).join(' | '));
  }
  return groups.map((group, i) => (i < groups.length - 1 ? `${group}\u00a0|` : group));
}

/** The name the server gives the gray stamps it draws above a Tri-VE figure. */
export const NOTICE_NAME = 'figure-notice';

/**
 * Top margin for a figure whose stamps were lifted out: with them gone it needs only the
 * headroom it has with none, for facet titles and the modebar. Matches the server's
 * _NOTICE_TOP_MARGIN in services/app/trive/figures.py.
 */
export const NOTICE_FREE_TOP_MARGIN = 60;

/** The margin a chart gets on every side its own layout leaves unset. */
export const DEFAULT_MARGIN = { t: 40, b: 40, l: 40, r: 40 };

/**
 * Separate a Plotly figure from the server's stamps, which the page shows as HTML text that
 * wraps instead of fixed annotations that overflow a narrow chart.
 *
 * Returns the figure without the stamps, its top margin freed of the room they needed, and the
 * stamps top row first, each grouped with groupNoticeParts. The input chart is not changed.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function splitChart(chart: any): { data: any[]; layout: any; notices: string[][] } {
  const layout = chart?.layout ?? {};
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const annotations: any[] | undefined = layout.annotations;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const isStamp = (a: any) => a?.name === NOTICE_NAME;
  const stamps = (annotations ?? []).filter(isStamp);
  const margin = { ...DEFAULT_MARGIN, ...layout.margin };
  if (stamps.length) margin.t = NOTICE_FREE_TOP_MARGIN;
  const freedLayout = { ...layout, margin };
  if (annotations) freedLayout.annotations = annotations.filter((a) => !isStamp(a));
  const notices = stamps
    .sort((a, b) => (b.y ?? 0) - (a.y ?? 0))
    .map((s) => groupNoticeParts(String(s.text ?? '')));
  return { data: chart?.data ?? [], layout: freedLayout, notices };
}

/** Plot-area height over plot-area width, so a wider chart grows taller with it. */
export const PLOT_AREA_RATIO = 0.6;

/** The shortest plot area in px; below it the curves are too cramped to read. */
export const MIN_PLOT_AREA_HEIGHT = 260;

/**
 * Space in px a figure keeps between its bottom edge and the window bottom on the first screen:
 * the plot box's bottom padding and border, plus a few px.
 */
export const FIGURE_BOTTOM_GAP = 24;

/**
 * The window width in px below which the Tri-VE page stacks its settings panel above the plots,
 * matching DynamFit.vue's md-small layout.
 */
export const STACKED_LAYOUT_WIDTH = 960;

/**
 * The room in px a figure has before FIGURE_BOTTOM_GAP: from its top on the first screen to the
 * window bottom, or the whole window height when a stacked settings panel pushes it off that
 * screen.
 */
export function figureRoom(
  windowWidth: number,
  windowHeight: number,
  firstScreenTop: number
): number {
  if (windowWidth < STACKED_LAYOUT_WIDTH) return windowHeight;
  return windowHeight - firstScreenTop;
}

/**
 * Height of a Tri-VE plot area in px: PLOT_AREA_RATIO of its width, capped so the whole figure
 * ends FIGURE_BOTTOM_GAP above the window bottom, and never below MIN_PLOT_AREA_HEIGHT.
 *
 * The room is the distance in px from the figure's top to the window bottom on the page's first
 * screen (content scrolled to the top, toolbar shown), so the cap does not change on scroll.
 *
 * The floor wins over the cap, because in a very short window scrolling beats an unreadable
 * plot. The result is not rounded; callers round the figure height they set.
 */
export function targetPlotHeight(
  plotWidth: number,
  verticalMargins: number,
  room: number
): number {
  const cap = room - FIGURE_BOTTOM_GAP - verticalMargins;
  return Math.max(MIN_PLOT_AREA_HEIGHT, Math.min(PLOT_AREA_RATIO * plotWidth, cap));
}

/**
 * Figure width in px below which the legend moves under the plot. A legend on the right takes
 * roughly 160-210 px, so below about 720 px it leaves the curves less room than the same-width
 * figure with the legend below.
 */
export const NARROW_WIDTH = 720;

/** Room in px under the plot area for the tick labels and the x-axis title above a legend. */
export const LEGEND_DROP_PX = 64;

/**
 * The legend y that sets a legend LEGEND_DROP_PX under a plot area of the given height. Legend y
 * is in plot-area fractions, so a fixed px gap has to be divided by the area's height.
 */
function legendBelowY(plotHeight: number): number {
  return -LEGEND_DROP_PX / plotHeight;
}

/**
 * Plotly's uirevision for every draw. It stays constant so a redraw on resize keeps the user's
 * zoom; a new chart still starts fresh because the component calls newPlot for it.
 */
export const PLOT_UIREVISION = 'plotly-view';

/**
 * The Plotly layout for one draw of a Tri-VE figure at a width in px: sized so its plot area
 * gets targetPlotHeight, with the legend under the plot below NARROW_WIDTH.
 *
 * Returns a deep copy, because Plotly writes into the layout it draws. The base is plain JSON.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function buildLayout(base: any, width: number, room: number): any {
  const layout = JSON.parse(JSON.stringify(base));
  const margin = { ...DEFAULT_MARGIN, ...layout.margin };
  const plotHeight = targetPlotHeight(
    width - margin.l - margin.r,
    margin.t + margin.b,
    room
  );
  Object.assign(layout, {
    autosize: false,
    uirevision: PLOT_UIREVISION,
    width,
    height: Math.round(plotHeight + margin.t + margin.b),
  });
  if (width < NARROW_WIDTH) {
    layout.legend = {
      ...layout.legend,
      orientation: 'h',
      x: 0,
      xanchor: 'left',
      yanchor: 'top',
      y: legendBelowY(plotHeight),
    };
  }
  return layout;
}

/**
 * How far in px a drawn plot area may sit from its target before it is corrected. It keeps the
 * correction loop from chasing Plotly's sub-pixel rounding.
 */
export const HEIGHT_TOLERANCE_PX = 2;

/**
 * The most height corrections to apply after one draw. A legend below the plot widens the bottom
 * margin again each time the plot grows, so it takes two in practice; the cap stops a loop.
 */
export const MAX_HEIGHT_PASSES = 3;

/** Quiet time in ms before a resize redraws, so dragging a window edge redraws once. */
export const RESIZE_DEBOUNCE_MS = 150;

/** A Plotly relayout update for the figure height, and the legend y when the legend is below. */
export type HeightCorrection = { height: number; 'legend.y'?: number };

/**
 * The relayout update that brings a drawn plot area to targetPlotHeight, or null if it is
 * within HEIGHT_TOLERANCE_PX already.
 *
 * Plotly widens the margins after the first draw to fit the legend and the tick labels, so the
 * component measures the plot area drawn (gd._fullLayout._size) and corrects the figure height.
 * A legend below the plot is placed in plot-area fractions, so each correction re-places it.
 */
export function heightCorrection(
  size: { w: number; h: number; t: number; b: number },
  figureHeight: number,
  room: number,
  legendBelow: boolean
): HeightCorrection | null {
  const target = targetPlotHeight(size.w, size.t + size.b, room);
  if (Math.abs(size.h - target) <= HEIGHT_TOLERANCE_PX) return null;
  const correction: HeightCorrection = { height: Math.round(figureHeight + target - size.h) };
  if (legendBelow) correction['legend.y'] = legendBelowY(target);
  return correction;
}
