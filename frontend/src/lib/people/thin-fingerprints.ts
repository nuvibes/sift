// SPDX-License-Identifier: AGPL-3.0-or-later
/* A person whose facial fingerprints are thin, said where they are chosen to leave this library:
 * the export's Choose People sheet and a swap's facial fingerprints sheet. */

import type { PickChoice } from '$lib/components/common/verbs';

/** The bands under twenty faces learned from, the ones a chooser marks. */
const THIN = new Set(['weak', 'fair', 'good']);

/** What the row says: how many faces Sift learned from, and what that means for whoever takes them. */
export function thinSaid(confirmed: number): string {
	const faces = confirmed === 1 ? '1 face' : `${confirmed.toLocaleString()} faces`;
	return `Sift has only learned from ${faces}, so it's less accurate for this Person`;
}

/** A chooser's row for a known person, marked with the page's band where it is under twenty. */
export function thinChoice<T extends PickChoice>(
	choice: T,
	person: { faces: number; verdict?: string | null }
): T {
	const band = person.verdict ?? '';
	if (!THIN.has(band)) return choice;
	return { ...choice, strength: { band, said: thinSaid(person.faces) } };
}

/** How many faces a held entry brought, and how many faces the file said Sift learned from for they had:
 *  "learned from 3 faces" where it gave all it had, "64 faces, learned from 210" where it gave the
 *  best of more, and "4 faces" where it said nothing (a folder, or an older file). */
export function heldFaces(faces: number, confirmed?: number | null): string {
	const counted = faces === 1 ? '1 face' : `${faces.toLocaleString()} faces`;
	if (confirmed === null || confirmed === undefined) return counted;
	if (confirmed === faces) {
		return `learned from ${counted}`;
	}
	return `${counted}, learned from ${confirmed.toLocaleString()}`;
}
