// SPDX-License-Identifier: AGPL-3.0-or-later
const NAMES =
	/^(?:Sift|Smart Search|Sites?|Tags?|Songs?|Swaps?|Loops?|Person|People|Collections?|Photo Sets?|Theater|Favorites|Hidden|Stash)\b/;

export function withinSentence(label: string): string {
	return NAMES.test(label) ? label : `${label.charAt(0).toLowerCase()}${label.slice(1)}`;
}
