/* Which control a setting gets, decided from what the setting itself declares. */

import type { SettingEntry } from '$lib/settings-ui/settings';

type ControlKind = 'menu' | 'toggle' | 'slider' | 'number' | 'time' | 'text' | 'unknown';

/** The suffix that means "this is a proportion", and so the one number that gets a slider. */
export const PERCENT = '%';

/* A clock time, read off the DEFAULT's shape (two digits, a colon, two digits) rather than a
 * list of keys the server owns, so a text box never accepts `11pm`. */
const CLOCK = /^([01]\d|2[0-3]):[0-5]\d$/;

export function controlFor(entry: SettingEntry): ControlKind {
	if (entry.choices !== undefined && entry.choices !== null) return 'menu';

	/* The DEFAULT decides the type: a stored value may be absent or an older version's leftover,
	   while the default is declared beside its validator. */
	const shape = entry.default ?? entry.value;
	if (typeof shape === 'boolean') return 'toggle';
	if (typeof shape === 'number') return entry.unit === PERCENT ? 'slider' : 'number';
	if (typeof shape === 'string') return CLOCK.test(shape) ? 'time' : 'text';
	return 'unknown';
}

/** The options for a menu, in the order they were declared, under the names they were given, each
 * with the second line its declaration gave it. */
export function optionsFor(entry: SettingEntry): { value: string; label: string; note?: string }[] {
	const values = entry.choices ?? [];
	const names = entry.choice_labels ?? [];
	const notes = entry.choice_notes ?? [];
	return values.map((value, index) => {
		const note = notes[index];
		return {
			value: String(value),
			/* Reached only with an older server, which registered choices without names: the
			   stored word shows plainly that something is out of step. */
			label: names[index] ?? String(value),
			...(note ? { note } : {})
		};
	});
}

/** The declared choice a picked option stands for, in the TYPE it was declared in. */
export function choiceFor(entry: SettingEntry, picked: string): unknown {
	return (entry.choices ?? []).find((choice) => String(choice) === picked);
}
