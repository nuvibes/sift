// SPDX-License-Identifier: AGPL-3.0-or-later
/** The names a label may open with, which keep their capital anywhere in a sentence. */
const NAMES =
	/^(?:Sift|Smart Search|Sites?|Tags?|Songs?|Swaps?|Loops?|Person|People|Collections?|Photo Sets?|Theater|Favorites|Hidden|Stash)\b/;

/** A label as it reads inside a sentence: "Files gone from disk" opens in lower case, and a name
 * in it stays as it is written. */
export function withinSentence(label: string): string {
	return NAMES.test(label) ? label : `${label.charAt(0).toLowerCase()}${label.slice(1)}`;
}
