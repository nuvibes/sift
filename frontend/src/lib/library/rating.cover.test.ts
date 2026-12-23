// SPDX-License-Identifier: AGPL-3.0-or-later
/* Which star a stored rating is showing. */
import { afterEach, expect, it, vi } from 'vitest';
import { ratingScale } from './rating.svelte';

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(),
	onSettingsSaved: vi.fn()
}));

afterEach(() => ratingScale.forget());

const showing = (stored: number | null) =>
	Array.from({ length: ratingScale.stars }, (_, at) => at + 1).filter((star) =>
		ratingScale.isShowing(stored, star)
	);

it('is the one star that stands for it at five, an odd rating rounded up', () => {
	expect([showing(7), showing(8), showing(1)]).toEqual([[4], [4], [1]]);
});

it('is the rating itself at ten', () => {
	ratingScale.stars = 10;
	expect([showing(7), showing(8)]).toEqual([[7], [8]]);
});

it('is no star at all for a file nobody has rated', () => {
	expect(showing(null)).toEqual([]);
});
