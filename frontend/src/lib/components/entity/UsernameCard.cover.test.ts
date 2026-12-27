/* A username said to be somebody: told to the screen once it is so, and said where it is not. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { pressWithMouse } from '../../../test-setup';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { words } from '$lib/design/testing.svelte';
import type { Username } from '$lib/people/usernames.svelte';
import UsernameCard from './UsernameCard.svelte';

const mocks = vi.hoisted(() => ({ attach: vi.fn(), ask: vi.fn(), show: vi.fn(), joined: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: async () => ({ items: [], total: 0 }), post: async () => ({}), put: async () => ({}) }
}));
vi.mock('$lib/people/usernames.svelte', () => ({ usernames: { attach: mocks.attach } }));
vi.mock('$lib/people/people-picker', () => ({ askPeople: mocks.ask, makePerson: vi.fn() }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

for (const name of ['hasPointerCapture', 'setPointerCapture', 'releasePointerCapture'] as const)
	HTMLElement.prototype[name] ??= (() => false) as never;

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

beforeEach(async () => {
	mocks.ask.mockResolvedValue({ choices: [{ id: 'p1', name: 'marram' }], more: 0 });
	drawn = mount(UsernameCard, {
		target: document.body,
		props: {
			one: { id: 'u1', username: 'quillmoss', display_name: null, number: null } as Username,
			detail: '3 files',
			onjoined: mocks.joined
		}
	}) as Record<string, unknown>;
	flushSync();
});

async function choose() {
	const door = [...document.querySelectorAll<HTMLElement>('button')].find(
		(one) => words(one) === 'Choose person'
	)!;
	pressWithMouse(door);
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[data-choice-id="p1"]')).not.toBeNull();
	});
	document.querySelector<HTMLElement>('[data-choice-id="p1"]')!.click();
	await settle();
}

it('says who it is, and has the screen read itself again', async () => {
	mocks.attach.mockResolvedValue({ person_id: 'p1', person_name: 'marram' });

	await choose();

	expect(mocks.attach.mock.calls).toEqual([['u1', { personId: 'p1' }]]);
	expect(wordsOf(mocks.show.mock.calls[0][0])).toBe('quillmoss is marram');
	expect(mocks.joined).toHaveBeenCalledOnce();
});

it('says it could not be assigned, and leaves the screen as it is', async () => {
	mocks.attach.mockRejectedValue(new Error('no'));

	await choose();

	expect(mocks.show.mock.calls).toEqual([
		["That username couldn't be assigned", { tone: 'error', failure: expect.anything() }]
	]);
	expect(mocks.joined).not.toHaveBeenCalled();
});
