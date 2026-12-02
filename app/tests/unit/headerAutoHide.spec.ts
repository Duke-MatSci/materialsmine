/**
 * Pure helper tests: no DOM needed, and the jsdom environment cannot boot in
 * the client image (canvas native binding is unbuilt there).
 *
 * @jest-environment node
 */
import { HEADER_OFFSET, nextHeaderHidden } from '@/composables/useHeaderAutoHide';

const WIDE = 1024;

describe('nextHeaderHidden', () => {
  describe('viewport width', () => {
    it('shows the header below 650 px wide, even if it was hidden', () => {
      // A header hidden before the window narrowed must be able to come back.
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 300, scrollRange: 500, viewportWidth: 649 })
      ).toBe(false);
      expect(
        nextHeaderHidden({ hidden: false, scrollTop: 300, scrollRange: 500, viewportWidth: 649 })
      ).toBe(false);
    });

    it('auto-hides at exactly 650 px wide', () => {
      expect(
        nextHeaderHidden({ hidden: false, scrollTop: 150, scrollRange: 500, viewportWidth: 650 })
      ).toBe(true);
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 300, scrollRange: 500, viewportWidth: 650 })
      ).toBe(true);
    });
  });

  describe('when the header is shown', () => {
    it('hides only once scrollTop is past 100', () => {
      expect(
        nextHeaderHidden({ hidden: false, scrollTop: 100, scrollRange: 600, viewportWidth: WIDE })
      ).toBe(false);
      expect(
        nextHeaderHidden({ hidden: false, scrollTop: 101, scrollRange: 600, viewportWidth: WIDE })
      ).toBe(true);
    });

    it('stays shown when hiding would leave no scroll past 100', () => {
      // Hiding grows the panel by 74 px, so the page must overflow by more than 174 px.
      expect(
        nextHeaderHidden({ hidden: false, scrollTop: 150, scrollRange: 174, viewportWidth: WIDE })
      ).toBe(false);
      expect(
        nextHeaderHidden({ hidden: false, scrollTop: 150, scrollRange: 175, viewportWidth: WIDE })
      ).toBe(true);
    });
  });

  describe('when the header is hidden', () => {
    it('shows once scrollTop is back to 50 or less', () => {
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 50, scrollRange: 300, viewportWidth: WIDE })
      ).toBe(false);
    });

    it('stays hidden between 50 and 100 so small wobbles cannot toggle it', () => {
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 51, scrollRange: 300, viewportWidth: WIDE })
      ).toBe(true);
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 70, scrollRange: 300, viewportWidth: WIDE })
      ).toBe(true);
    });

    it('shows when the page shrinks to a range of exactly 100 while it is hidden', () => {
      // The guard would never have hidden it on this page, so it must not stay hidden on it.
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 80, scrollRange: 100, viewportWidth: WIDE })
      ).toBe(false);
    });

    it('shows when the page shrinks well under 100 and clamps scrollTop to the range', () => {
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 60, scrollRange: 60, viewportWidth: WIDE })
      ).toBe(false);
    });

    it('stays hidden between 50 and 100 on a range of 101, just over the hide point', () => {
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: 80, scrollRange: 101, viewportWidth: WIDE })
      ).toBe(true);
    });
  });

  describe('reaching the shown header', () => {
    it('shows the header at scrollTop 0 from either state, at any range and width', () => {
      const failures: string[] = [];
      for (const hidden of [false, true]) {
        for (const scrollRange of [0, 100, 174, 175, 600]) {
          for (const viewportWidth of [650, WIDE]) {
            if (nextHeaderHidden({ hidden, scrollTop: 0, scrollRange, viewportWidth })) {
              failures.push(`hidden=${hidden} range=${scrollRange} width=${viewportWidth}`);
            }
          }
        }
      }
      expect(failures).toEqual([]);
    });

    it('shows the header on elastic overscroll above the top', () => {
      expect(
        nextHeaderHidden({ hidden: true, scrollTop: -30, scrollRange: 300, viewportWidth: WIDE })
      ).toBe(false);
      expect(
        nextHeaderHidden({ hidden: false, scrollTop: -30, scrollRange: 300, viewportWidth: WIDE })
      ).toBe(false);
    });
  });

  describe('no jitter', () => {
    const scrollTops: number[] = [];
    for (let t = 0; t <= 400; t += 10) scrollTops.push(t);
    const scrollRanges: number[] = [];
    for (let r = 0; r <= 600; r += 10) scrollRanges.push(r);

    it('stays hidden after the browser clamps scroll for a header it just hid', () => {
      // Hiding grows the panel, which shrinks the range and may pull scrollTop back.
      const failures: string[] = [];
      let hides = 0;
      for (const scrollTop of scrollTops) {
        for (const scrollRange of scrollRanges) {
          const shown = { hidden: false, scrollTop, scrollRange, viewportWidth: WIDE };
          if (!nextHeaderHidden(shown)) continue;
          hides += 1;
          const rangeAfter = scrollRange - HEADER_OFFSET;
          const topAfter = Math.min(scrollTop, rangeAfter);
          const after = {
            hidden: true,
            scrollTop: topAfter,
            scrollRange: rangeAfter,
            viewportWidth: WIDE,
          };
          if (!nextHeaderHidden(after)) failures.push(`(${scrollTop}, ${scrollRange})`);
        }
      }
      expect(hides).toBeGreaterThan(0);
      expect(failures).toEqual([]);
    });

    it('stays shown after a header it just showed shrinks the panel', () => {
      // Showing the header gives the range back, at the same scrollTop.
      const failures: string[] = [];
      let shows = 0;
      for (const scrollTop of scrollTops) {
        for (const scrollRange of scrollRanges) {
          const hidden = { hidden: true, scrollTop, scrollRange, viewportWidth: WIDE };
          if (nextHeaderHidden(hidden)) continue;
          shows += 1;
          const after = {
            hidden: false,
            scrollTop,
            scrollRange: scrollRange + HEADER_OFFSET,
            viewportWidth: WIDE,
          };
          if (nextHeaderHidden(after)) failures.push(`(${scrollTop}, ${scrollRange})`);
        }
      }
      expect(shows).toBeGreaterThan(0);
      expect(failures).toEqual([]);
    });
  });
});
