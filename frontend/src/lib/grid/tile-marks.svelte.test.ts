import { beforeEach, describe, expect, it, vi } from 'vitest';

const fetchSettingValues = vi.fn();
const saveSettings = vi.fn();

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: (...args: unknown[]) => fetchSettingValues(...args),
	saveSettings: (...args: unknown[]) => saveSettings(...args),
	onSettingsSaved: vi.fn()
}));

const {
	ALWAYS,
	DURATION_MARK,
	FAVORITE_MARK,
	MARK_KEYS,
	NEVER,
	ON_HOVER,
	ON_HOVER_CLASS,
	VIEWS_MARK,
	tileMarks
} = await import('./tile-marks.svelte');

beforeEach(() => {
	tileMarks.follow({ [VIEWS_MARK]: ALWAYS, [DURATION_MARK]: ALWAYS, [FAVORITE_MARK]: ON_HOVER });
	fetchSettingValues.mockReset();
	saveSettings.mockReset();
});

describe('a mark answered somewhere else', () => {
	it('is taken', () => {
		tileMarks.follow({ [DURATION_MARK]: NEVER });

		expect(tileMarks.answer(DURATION_MARK)).toBe(NEVER);
		expect(tileMarks.shows(DURATION_MARK)).toBe(false);
	});

	it('leaves alone the marks the change did not mention', () => {
		tileMarks.follow({ [VIEWS_MARK]: NEVER, [FAVORITE_MARK]: ALWAYS });

		tileMarks.follow({ [DURATION_MARK]: ON_HOVER });

		expect(tileMarks.answer(DURATION_MARK)).toBe(ON_HOVER);
		expect(tileMarks.answer(VIEWS_MARK)).toBe(NEVER);
		expect(tileMarks.answer(FAVORITE_MARK)).toBe(ALWAYS);
	});

	it('ignores an answer this version does not know', () => {
		tileMarks.follow({ [VIEWS_MARK]: NEVER });

		tileMarks.follow({ [VIEWS_MARK]: 'whenever-it-rains' });

		expect(tileMarks.answer(VIEWS_MARK)).toBe(NEVER);
	});

	it('ignores a setting that is not a mark at all', () => {
		tileMarks.follow({ 'playback.volume': 40 });

		for (const key of MARK_KEYS) expect(tileMarks.answer(key)).not.toBe(undefined);
		expect(tileMarks.answer(VIEWS_MARK)).toBe(ALWAYS);
	});

	it('reveals on hover rather than hiding, when that is the answer', () => {
		tileMarks.follow({ [DURATION_MARK]: ON_HOVER });

		expect(tileMarks.shows(DURATION_MARK)).toBe(true);
		expect(tileMarks.revealed(DURATION_MARK)).toBe(ON_HOVER_CLASS);
		expect(tileMarks.revealed(VIEWS_MARK)).toBe('');
	});
});
