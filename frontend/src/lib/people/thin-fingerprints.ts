// SPDX-License-Identifier: AGPL-3.0-or-later

import type { PickChoice } from '$lib/components/common/verbs';

const THIN = new Set(['weak', 'fair', 'good']);

export function thinSaid(confirmed: number): string {
	const faces = confirmed === 1 ? '1 face' : `${confirmed.toLocaleString()} faces`;
	return `Sift has only learned from ${faces}, so it's less accurate for this Person`;
}

export function thinChoice<T extends PickChoice>(
	choice: T,
	person: { faces: number; verdict?: string | null }
): T {
	const band = person.verdict ?? '';
	if (!THIN.has(band)) return choice;
	return { ...choice, strength: { band, said: thinSaid(person.faces) } };
}

export function heldFaces(faces: number, confirmed?: number | null): string {
	const counted = faces === 1 ? '1 face' : `${faces.toLocaleString()} faces`;
	if (confirmed === null || confirmed === undefined) return counted;
	if (confirmed === faces) {
		return `learned from ${counted}`;
	}
	return `${counted}, learned from ${confirmed.toLocaleString()}`;
}
