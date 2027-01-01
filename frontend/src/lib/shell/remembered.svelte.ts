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
	} catch {}
}

export function clearStored(key: string): void {
	try {
		localStorage.removeItem(key);
	} catch {}
}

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

const DELETE_NO_CONFIRM = 'sift.delete.noConfirm';

const deleteSecondQuestion = rememberedFlag(DELETE_NO_CONFIRM, false);

export function deleteConfirmationSkipped(): boolean {
	return deleteSecondQuestion.on;
}

export function rememberDeleteConfirmation(): void {
	deleteSecondQuestion.on = true;
}

export function forgetDeleteConfirmation(): void {
	deleteSecondQuestion.on = false;
	clearStored(DELETE_NO_CONFIRM);
}
