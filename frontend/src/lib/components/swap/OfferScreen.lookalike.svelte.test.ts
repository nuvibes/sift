/* The offer screen's files already here: the very same file is never taken, and one that only
 * looks like a file here is unticked and can be ticked, which reaches the answer and its weighing. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import OfferScreen from './OfferScreen.svelte';
import type { OfferScreen as Screen } from './swap';

const api = vi.hoisted(() => ({ weighAnswer: vi.fn() }));

vi.mock('./swap', async (real) => ({
	...(await real<typeof import('./swap')>()),
	weighAnswer: (...args: unknown[]) => api.weighAnswer(...args)
}));

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	vi.clearAllMocks();
});

const SCREEN: Screen = {
	layout: 'rows',
	rows: [],
	everyone: [],
	offered_files: 3,
	offered_bytes: 3000,
	files: 1,
	bytes: 1000,
	shared: 0,
	shared_file: null,
	unfiled_files: 1,
	unfiled_bytes: 1000,
	uncompared: 0,
	held: [
		{ key: 'same-1', title: 'clip one', reason: 'same' },
		{ key: 'look-1', title: 'clip two', reason: 'near' }
	]
};

function press(words: string): void {
	const button = [...host.querySelectorAll('button')].find(
		(one) => words === (one.querySelector('.label') ?? one).textContent?.replace(/\s+/g, ' ').trim()
	);
	if (!button) throw new Error(`no "${words}" button`);
	button.click();
	flushSync();
}

function box(name: string): HTMLButtonElement {
	const found = host.querySelector<HTMLButtonElement>(`[role="checkbox"][aria-label="${name}"]`);
	if (!found) throw new Error(`no "${name}" box`);
	return found;
}

describe('a file that only looks like one here', () => {
	it('is unticked and can be ticked, and the very same file cannot', async () => {
		api.weighAnswer.mockResolvedValue({ files: 1, bytes: 1000, left_out: [], left_out_other: 0 });
		const taken: unknown[][] = [];
		host = document.createElement('div');
		document.body.append(host);
		shown = mount(OfferScreen, {
			target: host,
			props: {
				screen: SCREEN,
				sessionId: 'S1',
				ontake: (...answer: unknown[]) => taken.push(answer)
			}
		});
		flushSync();
		expect(host.textContent).toContain(
			'of these files looks like one you already have. Select a file to receive it anyway.'
		);
		press('Show the files you already have (2)');

		expect(box('clip one, not selected').disabled).toBe(true);
		const look = box('Take clip two');
		expect(look.disabled).toBe(false);
		expect(look.getAttribute('aria-checked')).toBe('false');

		press('Receive selected files');
		look.click();
		flushSync();
		expect(box('Take clip two').getAttribute('aria-checked')).toBe('true');
		await Promise.resolve();
		expect(api.weighAnswer).toHaveBeenLastCalledWith('S1', [], [], [], ['look-1']);
		press('Receive selected files');

		expect(taken).toEqual([
			[[], [], [], []],
			[[], [], [], ['look-1']]
		]);
	});
});
