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
