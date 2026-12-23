/* Whether a finger is the main pointer, read as the page opens and followed as it changes. */
import { afterEach, expect, it, vi } from 'vitest';

afterEach(() => {
	vi.unstubAllGlobals();
	vi.resetModules();
});

it.each([true, false])(
	'is the browser reading, and follows it, given %s at first',
	async (matches) => {
		const listeners: ((event: { matches: boolean }) => void)[] = [];
		const asked = vi.fn(() => ({
			matches,
			addEventListener: (_what: string, told: (typeof listeners)[number]) =>
				void listeners.push(told)
		}));
		vi.stubGlobal('matchMedia', asked);
		vi.resetModules();
		const { finger } = await import('./finger.svelte');

		expect(asked.mock.calls).toEqual([['(pointer: coarse)']]);
		expect(finger.yes).toBe(matches);

		for (const told of listeners) told({ matches: !matches });
		expect(finger.yes).toBe(!matches);
	}
);
