import { describe, expect, it } from 'vitest';

import { MAX_IDLE_MINUTES, idleMinutesFrom } from '$lib/shell/vault-preferences';

describe('reading a typed idle timeout', () => {
	it('leaves an empty box alone rather than reading it as never-lock', () => {
		expect(idleMinutesFrom(Number.NaN)).toBeNull();
	});

	it('keeps zero when it is actually typed, because zero is a real choice', () => {
		expect(idleMinutesFrom(0)).toBe(0);
	});

	it('clamps to what the server will accept at both ends', () => {
		expect(idleMinutesFrom(-5)).toBe(0);
		expect(idleMinutesFrom(MAX_IDLE_MINUTES + 1000)).toBe(MAX_IDLE_MINUTES);
	});

	it('takes whole minutes', () => {
		expect(idleMinutesFrom(12.9)).toBe(12);
	});
});
