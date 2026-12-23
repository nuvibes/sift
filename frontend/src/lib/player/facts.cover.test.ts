// SPDX-License-Identifier: AGPL-3.0-or-later
/* What is held ahead of a playhead that stands where nothing is loaded. */
import { expect, it } from 'vitest';
import { bufferedAhead } from './facts';

function holding(...ranges: [number, number][]): HTMLVideoElement {
	const buffered = {
		length: ranges.length,
		start: (at: number) => ranges[at][0],
		end: (at: number) => ranges[at][1]
	};
	return { buffered } as unknown as HTMLVideoElement;
}

it('is nothing between two loaded stretches, and past the last of them', () => {
	const video = holding([0, 5], [60, 90]);
	expect(bufferedAhead(video, 30)).toBe(0);
	expect(bufferedAhead(video, 95)).toBe(0);
});
