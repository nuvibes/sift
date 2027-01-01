import { appearance } from '$lib/theme/appearance.svelte';
import { imports } from '$lib/library/imports.svelte';
import { ratingScale } from '$lib/library/rating.svelte';
import { theme } from '$lib/theme/theme.svelte';
import { tileMarks } from '$lib/grid/tile-marks.svelte';

const PREFERENCES = [theme, ratingScale, tileMarks, appearance];

export function loadAccountScopedPreferences(): void {
	for (const store of PREFERENCES) void store.load();
}

export function forgetAccountScopedPreferences(): void {
	stopAccountScopedReaders();
	for (const store of PREFERENCES) store.forget();
}

const READERS = [imports];
let turn = 0;

export function accountTurn(): number {
	return turn;
}

export function stopAccountScopedReaders(): void {
	turn += 1;
	for (const reader of READERS) reader.stop();
}
