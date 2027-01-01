import type { SettingEntry } from '$lib/settings-ui/settings';

type ControlKind = 'menu' | 'toggle' | 'slider' | 'number' | 'time' | 'text' | 'unknown';

export const PERCENT = '%';

const CLOCK = /^([01]\d|2[0-3]):[0-5]\d$/;

export function controlFor(entry: SettingEntry): ControlKind {
	if (entry.choices !== undefined && entry.choices !== null) return 'menu';

	const shape = entry.default ?? entry.value;
	if (typeof shape === 'boolean') return 'toggle';
	if (typeof shape === 'number') return entry.unit === PERCENT ? 'slider' : 'number';
	if (typeof shape === 'string') return CLOCK.test(shape) ? 'time' : 'text';
	return 'unknown';
}

export function optionsFor(entry: SettingEntry): { value: string; label: string; note?: string }[] {
	const values = entry.choices ?? [];
	const names = entry.choice_labels ?? [];
	const notes = entry.choice_notes ?? [];
	return values.map((value, index) => {
		const note = notes[index];
		return {
			value: String(value),
			label: names[index] ?? String(value),
			...(note ? { note } : {})
		};
	});
}

export function choiceFor(entry: SettingEntry, picked: string): unknown {
	return (entry.choices ?? []).find((choice) => String(choice) === picked);
}
