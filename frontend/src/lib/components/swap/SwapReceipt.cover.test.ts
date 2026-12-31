/* A receipt that could not be read, kept apart from one that was never written. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { jobChanges } from '$lib/library/changes.svelte';
import { GUEST_RECEIPT } from './samples';
import SwapReceipt from './SwapReceipt.svelte';

const mocks = vi.hoisted(() => ({ read: vi.fn() }));

vi.mock('./receipt', async (importOriginal) => ({
	...(await importOriginal<typeof import('./receipt')>()),
	readReceipt: mocks.read
}));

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

function draw() {
	const props = reactiveProps({ sessionId: 's1' });
	drawn = mount(SwapReceipt, { target: document.body, props }) as Record<string, unknown>;
	return props;
}

it('says so, and is read afresh for another swap', async () => {
	mocks.read.mockRejectedValueOnce(new Error('no'));
	const props = draw();
	await settle();

	expect(words(document.body)).toBe("Sift couldn't load the receipt. Try again later.");

	mocks.read.mockResolvedValue({ ...GUEST_RECEIPT, session_id: 's2' });
	props.sessionId = 's2';
	await settle();
	expect(mocks.read.mock.calls).toEqual([['s1'], ['s2']]);
	expect(words(document.body)).not.toContain("couldn't be read");
});

it('stays as it was while its undo runs, where one look at it failed', async () => {
	mocks.read.mockResolvedValueOnce({ ...GUEST_RECEIPT, session_id: 's1', undoing: true });
	draw();
	await settle();
	const before = words(document.body);
	mocks.read.mockRejectedValue(new Error('no'));

	jobChanges.changed();
	await settle();

	expect(mocks.read).toHaveBeenCalledTimes(2);
	expect(words(document.body)).toBe(before);
});
