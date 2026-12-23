import { expect, it } from 'vitest';

import { resolveAddress } from '$lib/settings-ui/sections';
import { SMART_SEARCH_PANE, whyGreyed, type SmartSearchGreyed } from './why-greyed';

const EVERY: SmartSearchGreyed[] = [
	'unsupported',
	'off',
	'held_off',
	'no_models',
	'gpu_stopped',
	'runtime',
	'device',
	'no_answer'
];

it('gives every reason its own sentence, for an admin and for a guest', () => {
	for (const admin of [true, false]) {
		const said = EVERY.map((why) => whyGreyed(why, admin).why);
		expect(new Set(said).size).toBe(EVERY.length);
	}
});

it('sends an admin to a row on the Smart Search pane, and a guest nowhere', () => {
	for (const why of EVERY) {
		expect(whyGreyed(why, false).setting).toBeUndefined();
		const { setting } = whyGreyed(why, true);
		if (why === 'no_answer') expect(setting).toBeUndefined();
		else
			expect(resolveAddress(SMART_SEARCH_PANE, setting)).toEqual({
				section: 'semantic',
				key: setting
			});
	}
});

it('never asks a guest for what only an admin can do', () => {
	for (const why of EVERY) expect(whyGreyed(why, false).why).not.toMatch(/Settings/);
});
