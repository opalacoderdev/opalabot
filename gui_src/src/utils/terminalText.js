// Reading what an xterm terminal shows, beyond what its selection offers.

/** The last web address in *lines*, `{ text, isWrapped }` as xterm holds them: a long one
 *  runs over several rows, each marked as the continuation of the one before. */
export function lastLink(lines) {
  const whole = [];
  for (const line of lines) {
    if (line.isWrapped && whole.length) whole[whole.length - 1] += line.text;
    else whole.push(line.text);
  }
  const links = whole.flatMap(text => text.match(/https?:\/\/[^\s"'<>]+/g) || []);
  return links.at(-1) || '';
}

/** The rows of *term*'s screen and scrollback, for `lastLink`. */
export function terminalLines(term) {
  const buffer = term.buffer.active;
  return Array.from({ length: buffer.length }, (_, row) => {
    const line = buffer.getLine(row);
    // A row that continues on the next one is full: its end is not padding.
    const goesOn = Boolean(buffer.getLine(row + 1)?.isWrapped);
    return { text: line.translateToString(!goesOn), isWrapped: line.isWrapped };
  });
}

