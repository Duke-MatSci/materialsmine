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
