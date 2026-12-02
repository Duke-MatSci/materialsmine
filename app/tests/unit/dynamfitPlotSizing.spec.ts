/**
 * Pure helper tests — no DOM needed, and the jsdom environment cannot boot in
 * the client image (canvas native binding is unbuilt there).
 *
 * @jest-environment node
 */
import { groupNoticeParts } from '@/composables/useDynamfitPlotSizing';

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
