/* The lookalikes are asked for when their place comes near the screen, once per file. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import LooksLikeThis from './LooksLikeThis.svelte';
import type { SimilarPage } from '$lib/search/semantic.svelte';
import { forgetLookalikes, HELD_FILES, HELD_MS } from '$lib/player/lookalikes';
import { libraryChanges } from '$lib/library/changes.svelte';

const findSimilar = vi.fn<(id: string) => Promise<SimilarPage>>();
const signals: AbortSignal[] = [];

vi.mock('$lib/search/semantic.svelte', () => ({
	findSimilar: (id: string, signal?: AbortSignal) => {
		if (signal) signals.push(signal);
		return findSimilar(id);
	},
	SEMANTIC_ENABLED_KEY: 'semantic.enabled'
}));
vi.mock(import('$lib/settings-ui/settings'), async (importOriginal) => ({
	...(await importOriginal()),
	fetchSettingValues: async () => new Map()
}));
vi.mock('$lib/player/asset-view', () => ({ showStranger: vi.fn() }));

/* One observer stood in for: the test says when the place is near the screen. */
const watched: { tell: (near: boolean) => void }[] = [];
class FakeObserver {
	#callback: IntersectionObserverCallback;
	constructor(callback: IntersectionObserverCallback) {
		this.#callback = callback;
	}
	observe(target: Element) {
		watched.push({
			tell: (near) =>
				this.#callback(
					[{ target, isIntersecting: near } as IntersectionObserverEntry],
					this as unknown as IntersectionObserver
				)
		});
	}
	disconnect() {}
	unobserve() {}
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	watched.length = 0;
	vi.stubGlobal('IntersectionObserver', FakeObserver);
	findSimilar.mockResolvedValue({ tier: 'matches', items: [] });
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	findSimilar.mockReset();
	forgetLookalikes();
	signals.length = 0;
	vi.unstubAllGlobals();
});

/* The answer's promise settled and drawn. */
async function settled() {
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
}

function draw(props: { id: string }) {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(LooksLikeThis, { target: host, props });
	flushSync();
}

function near(yes: boolean) {
	watched.at(-1)?.tell(yes);
	flushSync();
}

describe('the lookalikes of a file', () => {
	it('are not asked for while their place is off the screen', () => {
		draw({ id: 'a' });

		expect(watched, 'nothing watched the place, so nothing is tested').toHaveLength(1);
		expect(findSimilar).not.toHaveBeenCalled();
	});

	it('are asked for once when their place comes near, and not again on scrolling past', () => {
		draw({ id: 'a' });

		near(true);
		near(false);
		near(true);

		expect(findSimilar).toHaveBeenCalledTimes(1);
		expect(findSimilar).toHaveBeenCalledWith('a');
	});

	it('are asked for immediately for the next file while the place is on screen, and not before', () => {
		const props = $state({ id: 'a' });
		draw(props);
		near(true);

		props.id = 'b';
		flushSync();
		expect(findSimilar).toHaveBeenLastCalledWith('b');

		near(false);
		props.id = 'c';
		flushSync();
		props.id = 'd';
		flushSync();
		expect(findSimilar).toHaveBeenCalledTimes(2);

		near(true);
		expect(findSimilar).toHaveBeenLastCalledWith('d');
		expect(findSimilar).toHaveBeenCalledTimes(3);
	});

	it('are not asked again for a file come back to while the library stands still', async () => {
		const props = $state({ id: 'a' });
		draw(props);
		near(true);
		await settled();
		props.id = 'b';
		flushSync();
		await settled();
		props.id = 'a';
		flushSync();
		await settled();

		expect(findSimilar.mock.calls.map(([id]) => id)).toEqual(['a', 'b']);
	});

	it('are not asked again when the strip is drawn afresh for the same file', async () => {
		draw({ id: 'a' });
		near(true);
		await settled();
		unmount(drawn!);
		drawn = null;
		host.remove();

		draw({ id: 'a' });
		near(true);
		await settled();

		expect(findSimilar).toHaveBeenCalledTimes(1);
	});

	it('are asked again once the library moves', async () => {
		draw({ id: 'a' });
		near(true);
		await settled();
		unmount(drawn!);
		drawn = null;
		host.remove();
		libraryChanges.changed();

		draw({ id: 'a' });
		near(true);
		await settled();

		expect(findSimilar).toHaveBeenCalledTimes(2);
	});

	it('are asked again once the held answer is old', async () => {
		const now = vi.spyOn(Date, 'now').mockReturnValue(1_000_000);
		draw({ id: 'a' });
		near(true);
		await settled();
		unmount(drawn!);
		drawn = null;
		host.remove();
		now.mockReturnValue(1_000_000 + HELD_MS);

		draw({ id: 'a' });
		near(true);
		await settled();
		now.mockRestore();

		expect(findSimilar).toHaveBeenCalledTimes(2);
	});

	it('call off the read for a file left before it answers, and for a strip that goes', () => {
		findSimilar.mockReturnValue(new Promise(() => {}));
		const props = $state({ id: 'a' });
		draw(props);
		near(true);
		props.id = 'b';
		flushSync();

		expect(signals.map((one) => one.aborted)).toEqual([true, false]);
		unmount(drawn!);
		drawn = null;
		expect(signals[1].aborted).toBe(true);
	});

	it('hold no more files than they may', async () => {
		const props = $state({ id: 'f0' });
		draw(props);
		near(true);
		for (let one = 1; one <= HELD_FILES; one += 1) {
			await settled();
			props.id = `f${one}`;
			flushSync();
		}
		await settled();
		props.id = 'f1';
		flushSync();
		await settled();
		props.id = 'f0';
		flushSync();
		await settled();

		const asked = findSimilar.mock.calls.map(([id]) => id);
		expect(asked.slice(-1)).toEqual(['f0']);
		expect(asked.filter((id) => id === 'f1')).toHaveLength(1);
	});
});
