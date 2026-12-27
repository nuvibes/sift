/* What a count stands for, read only when it is opened, and again where the read failed. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import ShowWhich from './ShowWhich.svelte';
import { LIST_UNREAD } from './swap';

const mocks = vi.hoisted(() => ({ read: vi.fn(), show: vi.fn() }));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function press() {
	document.querySelector<HTMLButtonElement>('button[aria-expanded]')!.click();
	await settle();
}

it('says the list could not be loaded, and reads it when opened once more', async () => {
	mocks.read.mockRejectedValueOnce(new Error('no'));
	drawn = mount(ShowWhich<string>, {
		target: document.body,
		props: {
			total: 2,
			read: mocks.read,
			row: createRawSnippet<[string]>((name) => ({ render: () => `<span>${name()}</span>` }))
		}
	}) as Record<string, unknown>;
	flushSync();
	expect(mocks.read).not.toHaveBeenCalled();

	await press();
	expect(mocks.show.mock.calls).toEqual([
		[LIST_UNREAD, { tone: 'error', failure: expect.anything() }]
	]);
	expect(document.querySelectorAll('li')).toHaveLength(0);

	mocks.read.mockResolvedValue({ files: ['reed', 'dune'] });
	await press();
	await press();
	expect([...document.querySelectorAll('li')].map(words)).toEqual(['reed', 'dune']);
	expect(mocks.read.mock.calls).toEqual([[0], [0]]);
});
