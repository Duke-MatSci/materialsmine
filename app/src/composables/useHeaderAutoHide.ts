/**
 * Decides whether the explorer's app toolbar is hidden after a scroll of the content panel.
 *
 * Hiding the toolbar gives the panel HEADER_OFFSET more pixels of height, which shrinks the
 * scroll range by the same amount. On a page that overflows by HEADER_HIDE_AT + HEADER_OFFSET
 * pixels or less, the browser would then clamp scrollTop back under the hide point and the
 * toolbar would come straight back, so the toolbar jitters. The toolbar therefore hides only
 * when the page would still scroll past the hide point after it is gone.
 *
 * Pure TypeScript: every input is an argument, so the rule can be tested without a DOM.
 */

/** The toolbar hides once the panel has scrolled past this many pixels. */
export const HEADER_HIDE_AT = 100;

/** Lower than the hide point, so small scroll wobbles near it cannot toggle the toolbar. */
export const HEADER_SHOW_AT = 50;

/** The toolbar height: the layout slides it up by this much, and the panel grows by as much. */
export const HEADER_OFFSET = 74;

/** Below this window width the toolbar never hides. */
export const MIN_AUTOHIDE_WIDTH = 650;

export interface HeaderScrollState {
  hidden: boolean;
  scrollTop: number;
  scrollRange: number;
  viewportWidth: number;
}

export function nextHeaderHidden({
  hidden,
  scrollTop,
  scrollRange,
  viewportWidth
}: HeaderScrollState): boolean {
  if (viewportWidth < MIN_AUTOHIDE_WIDTH) return false;
  if (scrollTop <= HEADER_SHOW_AT) return false;
  if (hidden) return true;
  return scrollTop > HEADER_HIDE_AT && scrollRange - HEADER_OFFSET > HEADER_HIDE_AT;
}
