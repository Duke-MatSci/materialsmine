/**
 * Decides whether the explorer's app toolbar is hidden after a scroll of the content panel.
 *
 * Hiding the toolbar gives the panel HEADER_OFFSET more pixels of height, which can shrink the
 * scroll range by up to that amount (on some pages it does not shrink at all). On a page that
 * overflows by HEADER_HIDE_AT + HEADER_OFFSET pixels or less, the browser could then clamp
 * scrollTop back under the hide point and the toolbar would come straight back, so the toolbar
 * jitters. The toolbar therefore hides only when the page would still scroll past the hide
 * point after it is gone, whatever the shrink.
 *
 * A hidden toolbar also comes back, on the next scroll or resize, once the page has shrunk to a
 * scroll range of HEADER_HIDE_AT or less, since the rule above would never have hidden it on
 * such a page.
 *
 * Pure TypeScript: every input is an argument, so the rule can be tested without a DOM. The
 * handlers that apply it are in pages/explorer/Base.vue and pages/ns/Base.vue.
 *
 * Alternative worth trying on a Vue or vue-materials upgrade: vue-material's own
 * `<md-app md-mode="reveal">` hides the toolbar on scroll down and brings it back on scroll up.
 * It moves the toolbar with a transform instead of resizing the panel, so it cannot cause this
 * clamp, and it would replace this module and both handlers. The fork in use (0.0.840) already
 * has the mode (MdAppMixin's handleRevealMode), but the layouts have never been tried with it.
 */

/**
 * The toolbar hides once the panel has scrolled past this many pixels, and a hidden toolbar
 * comes back once the scroll range is this many pixels or less.
 */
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
  if (hidden) return scrollRange > HEADER_HIDE_AT;
  return scrollTop > HEADER_HIDE_AT && scrollRange - HEADER_OFFSET > HEADER_HIDE_AT;
}
