import { describe, expect, it } from 'vitest';

import { ANIMATION_LOOPS, PICTURE_SECONDS, restFor } from './dwell.svelte';

const ON = { pictures: true };
const OFF = { pictures: false };

describe('what a run does with each kind of file', () => {
	it('leaves a video alone, because a video ends by itself', () => {
		expect(restFor('video', 30_000, ON)).toBeNull();
		expect(restFor('video', 30_000, OFF)).toBeNull();
	});

	it('plays a GIF through once and then moves on', () => {
		expect(ANIMATION_LOOPS).toBe(1);
		expect(restFor('gif', 4_000, OFF)).toBe(4_000);
		expect(restFor('gif', 4_000, ON)).toBe(4_000);
	});

	it('holds a photograph for two seconds while the account includes photos', () => {
		expect(PICTURE_SECONDS).toBe(2);
		expect(restFor('image', null, OFF)).toBeNull();
		expect(restFor('image', null, ON)).toBe(2_000);
	});

	it('treats a GIF of unknown length as a photograph', () => {
		expect(restFor('gif', null, OFF)).toBeNull();
		expect(restFor('gif', 0, ON)).toBe(PICTURE_SECONDS * 1000);
	});
});
