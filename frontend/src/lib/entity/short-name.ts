// SPDX-License-Identifier: AGPL-3.0-or-later
/* A file name cut in its middle, so both what it opens with and its ending can still be read. */

/** The longest name drawn whole: two lines of a message on a phone. */
const MOST = 32;
/** What is kept of the end: the extension, and enough before it to tell two files apart. */
const TAIL = 10;

export function shortName(name: string): string {
	const letters = Array.from(name);
	if (letters.length <= MOST) return name;
	return `${letters.slice(0, MOST - TAIL - 1).join('')}\u2026${letters.slice(-TAIL).join('')}`;
}
