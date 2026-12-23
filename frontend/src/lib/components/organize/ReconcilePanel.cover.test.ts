/* An answer taken back: the question returns, and the page re-reads a record that was written. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import ReconcilePanel from './ReconcilePanel.svelte';

const mocks = vi.hoisted(() => ({ read: vi.fn(), settle: vi.fn(), decided: vi.fn() }));

vi.mock('$lib/entity/reconcile.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/reconcile.svelte')>()),
	disagreementsOf: mocks.read,
	settle: mocks.settle
}));
vi.mock('$lib/entity/records.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/records.svelte')>()),
	fields: { one: () => null }
}));
vi.mock('$lib/organize/organize.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/organize/organize.svelte')>()),
	decided: mocks.decided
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

const ROW = {
	subject: 'person',
	local_id: 'p1',
	name: 'Bryn Calloway',
	box_id: 'b1',
	box_name: 'the box',
	key: 'hair',
	mine: 'brown',
	theirs: 'black',
	mine_said: null,
	theirs_said: null
};

it.each([
	['Take theirs', 1, 1],
	['Keep yours', 0, 0]
])('after %s, the undo draws the question again', async (press, fields, reread) => {
	mocks.read.mockResolvedValueOnce([ROW]).mockResolvedValueOnce([]).mockResolvedValue([ROW]);
	mocks.settle.mockResolvedValue({ fields, decision_id: 'd1' });
	const onwritten = vi.fn();
	drawn = mount(ReconcilePanel, {
		target: document.body,
		props: { subject: 'person', localId: 'p1', onwritten }
	}) as Record<string, unknown>;
	await settle();
	[...document.querySelectorAll<HTMLButtonElement>('button')]
		.find((one) => words(one) === press)!
		.click();
	await settle();
	expect(document.querySelector('table')).toBeNull();
	expect(onwritten).toHaveBeenCalledTimes(reread);

	await mocks.decided.mock.calls[0][2].after();
	flushSync();

	expect(words(document.querySelector('tbody'))).toContain('brown');
	expect(onwritten).toHaveBeenCalledTimes(reread * 2);
});
