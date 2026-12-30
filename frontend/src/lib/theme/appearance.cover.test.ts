/* The units and the clock: read once for an account, never carried over to the next, and a choice
 * put back where it was refused. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CLOCK_KEY, clock } from '$lib/shell/clock.svelte';
import { appearance, IMPORTING_TILES_KEY, UNITS_KEY } from './appearance.svelte';

const mocks = vi.hoisted(() => ({ values: vi.fn(), save: vi.fn() }));

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: mocks.values,
	saveSettings: mocks.save
}));

const METRIC = new Map<string, unknown>([
	[UNITS_KEY, 'metric'],
	[CLOCK_KEY, '24']
]);
const drawn = () => [appearance.units, clock.hours, appearance.loaded];

beforeEach(() => appearance.forget());
afterEach(() => {
	appearance.forget();
	vi.resetAllMocks();
});

describe('reading them', () => {
	it('takes the units and the clock, and asks once for everybody who needs them', async () => {
		mocks.values.mockResolvedValue(METRIC);
		expect(drawn()).toEqual(['imperial', '12', false]);

		await Promise.all([appearance.load(), appearance.load()]);

		expect(drawn()).toEqual(['metric', '24', true]);
		expect(mocks.values).toHaveBeenCalledTimes(1);
	});

	it('keeps the defaults, ready to draw, where they could not be read', async () => {
		mocks.values.mockRejectedValue(new Error('no'));

		await appearance.load();

		expect(drawn()).toEqual(['imperial', '12', true]);
	});

	it('drops an answer that lands after the account changed', async () => {
		let land!: (values: typeof METRIC) => void;
		mocks.values.mockReturnValueOnce(new Promise((done) => (land = done)));
		const reading = appearance.load();

		appearance.forget();
		land(METRIC);
		await reading;

		expect(drawn()).toEqual(['imperial', '12', false]);
	});
});

it('draws the units chosen at once, and puts them back when they are refused', async () => {
	mocks.save.mockRejectedValue(new Error('no'));

	const saving = appearance.setUnits('metric');
	expect(appearance.units).toBe('metric');
	expect(mocks.save.mock.calls).toEqual([[{ [UNITS_KEY]: 'metric' }]]);

	await expect(saving).rejects.toThrow('no');
	expect(appearance.units).toBe('imperial');
});

it('draws importing tiles only for a user who turned them on, and follows a change', async () => {
	mocks.values.mockResolvedValue(new Map([[IMPORTING_TILES_KEY, true]]));
	expect(appearance.importingTiles).toBe(false);

	await appearance.load();
	expect(appearance.importingTiles).toBe(true);

	appearance.follow({ [IMPORTING_TILES_KEY]: false });
	expect(appearance.importingTiles).toBe(false);
	appearance.follow({ [IMPORTING_TILES_KEY]: true });
	appearance.follow({ [UNITS_KEY]: 'metric' });
	expect(appearance.importingTiles).toBe(true);

	appearance.forget();
	expect(appearance.importingTiles).toBe(false);
});
