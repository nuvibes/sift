import { describe, expect, it } from 'vitest';
import { choiceFor, controlFor, optionsFor, PERCENT } from './control';
import type { SettingEntry } from '$lib/settings-ui/settings';

function entry(over: Partial<SettingEntry> = {}): SettingEntry {
	return { key: 'test.setting', value: undefined, ...over };
}

describe('the control a setting gets', () => {
	it('gives a number a number field, and never a toggle', () => {
		expect(controlFor(entry({ default: 100, minimum: 1, maximum: 100000 }))).toBe('number');
		expect(controlFor(entry({ default: 0 }))).toBe('number');
	});

	it('gives a percentage a slider, because it is a proportion tuned by feel', () => {
		expect(controlFor(entry({ default: 50, minimum: 10, maximum: 100, unit: PERCENT }))).toBe(
			'slider'
		);
	});

	it('gives a boolean a toggle', () => {
		expect(controlFor(entry({ default: true }))).toBe('toggle');
		expect(controlFor(entry({ default: false }))).toBe('toggle');
	});

	it('gives a fixed set of options a menu, whatever type the options are', () => {
		expect(controlFor(entry({ default: 'cpu', choices: ['cpu', 'nvidia'] }))).toBe('menu');
		expect(controlFor(entry({ default: 1080, choices: [480, 720, 1080] }))).toBe('menu');
	});

	it('gives text a text field', () => {
		expect(controlFor(entry({ default: '' }))).toBe('text');
	});

	it('gives a clock time a clock, read off the default and not off a list of keys', () => {
		expect(controlFor(entry({ default: '23:00' }))).toBe('time');
		expect(controlFor(entry({ default: '07:00' }))).toBe('time');
		expect(controlFor(entry({ default: '00:00' }))).toBe('time');
	});

	it('is not fooled by a string that merely has a colon in it', () => {
		expect(controlFor(entry({ default: '24:00' }))).toBe('text');
		expect(controlFor(entry({ default: '12:60' }))).toBe('text');
		expect(controlFor(entry({ default: '16:9' }))).toBe('text');
		expect(controlFor(entry({ default: '10.0.0.4:5171' }))).toBe('text');
	});

	it('says so rather than guessing when it does not know', () => {
		expect(controlFor(entry({ default: null }))).toBe('unknown');
		expect(controlFor(entry({ default: [1, 2] }))).toBe('unknown');
	});

	it('reads the declared default, not the stored value', () => {
		expect(controlFor(entry({ default: 60, value: undefined }))).toBe('number');
		expect(controlFor(entry({ default: 60, value: true }))).toBe('number');
	});
});

describe('the slider', () => {
	it('is what a percentage gets, and only a percentage', () => {
		expect(controlFor(entry({ default: 50, minimum: 0, maximum: 100, unit: PERCENT }))).toBe(
			'slider'
		);
		expect(controlFor(entry({ default: 50, minimum: 0, maximum: 100, unit: 'seconds' }))).toBe(
			'number'
		);
		expect(controlFor(entry({ default: 50, minimum: 0, maximum: 100 }))).toBe('number');
	});
});

describe('what a menu shows', () => {
	it('shows the names the setting declared, not the values it stores', () => {
		const device = entry({
			default: 'cpu',
			choices: ['cpu', 'nvidia'],
			choice_labels: ['CPU', 'GPU']
		});
		expect(optionsFor(device)).toEqual([
			{ value: 'cpu', label: 'CPU' },
			{ value: 'nvidia', label: 'GPU' }
		]);
	});

	it('falls back to the stored word when a name is missing, visibly', () => {
		const older = entry({ default: 'fully_gone', choices: ['fully_gone', 'placeholder'] });
		expect(optionsFor(older)[0].label).toBe('fully_gone');
	});

	it('gives each option the second line declared for it, and none where none was', () => {
		const device = entry({
			default: 'auto',
			choices: ['auto', 'cpu'],
			choice_labels: ['Automatic', 'CPU'],
			choice_notes: ['Any GPU, else the CPU', null]
		});
		expect(optionsFor(device)).toEqual([
			{ value: 'auto', label: 'Automatic', note: 'Any GPU, else the CPU' },
			{ value: 'cpu', label: 'CPU' }
		]);
	});
});

describe('the way back from an option to the choice', () => {
	it('returns the declared choice in its declared type', () => {
		const height = entry({ default: 1080, choices: [480, 720, 1080] });
		expect(choiceFor(height, '720')).toBe(720);
		expect(choiceFor(entry({ default: 'cpu', choices: ['cpu', 'nvidia'] }), 'nvidia')).toBe(
			'nvidia'
		);
	});

	it('returns nothing for a string no choice answers to', () => {
		expect(choiceFor(entry({ default: 1080, choices: [480, 720, 1080] }), '721')).toBeUndefined();
	});
});
