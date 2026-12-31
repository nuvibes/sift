/* What this browser remembers: an arrangement of one screen, not a preference. */

/** Null if nothing is stored or storage cannot say. */
export function readStored(key: string): string | null {
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

export function writeStored(key: string, value: string): void {
	try {
		localStorage.setItem(key, value);
	} catch {
		// Storage refused: it will not be remembered.
	}
}

export function clearStored(key: string): void {
	try {
		localStorage.removeItem(key);
	} catch {
		// Storage refused: it will not be remembered.
	}
}

/* HOW MANY ROWS A LIST HAD when this browser last read it, where the number is the library's and
 * not the screen's. A hint for the room a placeholder keeps, never drawn as rows of anything, and
 * no more than a screen holds: a stale one costs one move, once. */
const ROWS = 'sift.rows.';
const MOST_ROWS = 12;

export function rememberedRows(list: string, fallback: number): number {
	const stored = readStored(ROWS + list);
	const rows = stored === null ? Number.NaN : Number(stored);
	return Number.isInteger(rows) && rows >= 0 ? Math.min(rows, MOST_ROWS) : fallback;
}

export function rememberRows(list: string, rows: number): void {
	writeStored(ROWS + list, String(Math.min(Math.max(rows, 0), MOST_ROWS)));
}

/* HOW TALL something stood when this browser last drew it, where its height is the read's answer:
 * a queue's tabs and sentence, a wall's first card, a list's first row. Numbers of pixels and the
 * window's width they were taken at, for the room a placeholder keeps and nothing else: no word
 * and no thing is drawn from them. A height is true only near the width it was measured at, so
 * one taken at another width is not used; a stale one costs one move, once. */
const ROOM = 'sift.room.';
const MOST_ROOM = 4000;
const SAME_WIDTH = 40;

export function rememberedRoom(what: string, parts = 1): number[] | null {
	const kept = (readStored(ROOM + what) ?? '').split(',').map(Number);
	if (kept.length !== parts + 1 || kept.some((one) => !Number.isFinite(one))) return null;
	if (Math.abs(window.innerWidth - kept[parts]) > SAME_WIDTH) return null;
	return kept.slice(0, parts).map((one) => Math.min(Math.max(one, 0), MOST_ROOM));
}

export function rememberRoom(what: string, ...heights: number[]): void {
	writeStored(ROOM + what, [...heights.map(Math.round), window.innerWidth].join(','));
}

export function rememberedFlag(key: string, fallback: boolean) {
	const stored = readStored(key);
	let value = $state(stored === null ? fallback : stored === 'yes');

	return {
		get on(): boolean {
			return value;
		},
		set on(next: boolean) {
			value = next;
			writeStored(key, next ? 'yes' : 'no');
		}
	};
}

/*
 * Whether this browser skips the SECOND, permanent-delete question; the first dialog always opens.
 * Per browser: somebody who deletes all day at their desk has not agreed to skip it everywhere.
 */
const DELETE_NO_CONFIRM = 'sift.delete.noConfirm';

const deleteSecondQuestion = rememberedFlag(DELETE_NO_CONFIRM, false);

export function deleteConfirmationSkipped(): boolean {
	return deleteSecondQuestion.on;
}

export function rememberDeleteConfirmation(): void {
	deleteSecondQuestion.on = true;
}

/** The way back: a guard that can be switched off must come back on. */
export function forgetDeleteConfirmation(): void {
	deleteSecondQuestion.on = false;
	// Both: clearing the key puts the browser back to "never said".
	clearStored(DELETE_NO_CONFIRM);
}
