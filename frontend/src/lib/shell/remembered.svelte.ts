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
