/* A tile's mark chosen in Settings: on the walls at once, and put back where it was refused. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ALWAYS, NEVER, ON_HOVER, RATING_MARK, tileMarks, VIEWS_MARK } from './tile-marks.svelte';

const mocks = vi.hoisted(() => ({ save: vi.fn() }));

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	saveSettings: mocks.save
}));

beforeEach(() => tileMarks.forget());
afterEach(() => vi.resetAllMocks());

it('is drawn by its new answer before the server has it, and stays', async () => {
	let land!: () => void;
	mocks.save.mockReturnValue(new Promise<void>((done) => (land = done)));

	const saving = tileMarks.set(VIEWS_MARK, ALWAYS);

	expect(tileMarks.answer(VIEWS_MARK)).toBe(ALWAYS);
	expect(mocks.save.mock.calls).toEqual([[{ [VIEWS_MARK]: ALWAYS }]]);
	land();
	await saving;
	expect(tileMarks.answer(VIEWS_MARK)).toBe(ALWAYS);
	expect(tileMarks.answer(RATING_MARK)).toBe(ON_HOVER);
});

it('goes back to what it was when it is refused, and whoever chose it is told', async () => {
	tileMarks.follow({ [RATING_MARK]: ALWAYS });
	mocks.save.mockRejectedValue(new Error('no'));

	const saving = tileMarks.set(VIEWS_MARK, NEVER);
	expect(tileMarks.shows(VIEWS_MARK)).toBe(false);

	await expect(saving).rejects.toThrow('no');
	expect(tileMarks.answer(VIEWS_MARK)).toBe(ON_HOVER);
	expect(tileMarks.answer(RATING_MARK)).toBe(ALWAYS);
});
