// SPDX-License-Identifier: AGPL-3.0-or-later
/* One group reviewed and left for another: a No still on its way is about the group it was pressed
 * in, and takes nothing off the one on screen; an answer for a whole group moves nobody who left. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

type Params = { person: string; pile: string };

const mocks = vi.hoisted(() => ({
	at: null as unknown as { params: { person: string; pile: string } },
	faceGroup: vi.fn(),
	rejectFace: vi.fn(),
	confirmGroups: vi.fn(),
	rejectGroups: vi.fn(),
	goto: vi.fn(),
	post: vi.fn(),
	show: vi.fn()
}));

vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const at = reactiveProps<{ params: Params }>({ params: { person: 'ada', pile: 'one' } });
	mocks.at = at;
	return {
		navigating: { to: null },
		page: {
			state: {},
			url: new URL('http://localhost/organize/may-be/ada/one'),
			get params() {
				return at.params;
			}
		}
	};
});
vi.mock('$app/navigation', () => ({ goto: mocks.goto, replaceState: vi.fn(), pushState: vi.fn() }));
vi.mock('$lib/api/client', async (original) => {
	const actual = await original<{ api: object }>();
	return { ...actual, api: { ...actual.api, post: mocks.post } };
});
vi.mock('$lib/people/faces.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	faceGroup: mocks.faceGroup,
	rejectFace: mocks.rejectFace,
	confirmGroups: mocks.confirmGroups,
	rejectGroups: mocks.rejectGroups
}));
vi.mock('$lib/people/people.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	people: {
		one: async (id: string) => ({ id, name: id === 'ada' ? 'Ada Byron' : 'Bryn Calloway' })
	}
}));
vi.mock('$lib/organize/organize.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	heldBoard: { found: null, ensure: async () => {}, refresh: async () => null }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

await import('$app/state');
const { words } = await import('$lib/design/testing.svelte');
const MayBeReview = (await import('./MayBeReview.svelte')).default;

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	mocks.at.params = { person: 'ada', pile: 'one' };
	mocks.goto.mockClear();
	mocks.show.mockClear();
	mocks.faceGroup.mockClear();
	mocks.faceGroup.mockImplementation(async (pile: string) => ({
		group: {
			id: pile,
			size: 3,
			status: 'open',
			faces: [1, 2, 3].map((n) => ({
				track_id: `${pile}-${n}`,
				asset_id: `asset-${n}`,
				started_ms: 0,
				ended_ms: 0,
				picture_ms: 0,
				person_id: null,
				attribution: null
			}))
		},
		offset: 0,
		total: 3
	}));
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(MayBeReview, { target: host }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

it('counts a No that lands late against nothing in the group now open', async () => {
	await settle();
	let land: (answer: unknown) => void = () => {};
	mocks.rejectFace.mockReturnValue(new Promise((done: (answer: unknown) => void) => (land = done)));
	host
		.querySelector<HTMLButtonElement>(`button[aria-label="No, this face isn't Ada Byron"]`)!
		.click();
	mocks.at.params = { person: 'bryn', pile: 'two' };
	flushSync();
	expect(host.querySelectorAll('.faces li'), "the last group's faces are gone").toHaveLength(0);
	await settle();
	/* No later read may put the count right for it. */
	mocks.faceGroup.mockRejectedValue(new Error('dropped'));

	land({ changed: 1, decision_id: 'receipt-1' });
	await settle();

	expect(mocks.rejectFace).toHaveBeenCalledWith('one-1', 'ada');
	expect(words(host.querySelector('.page-header h1'))).toBe('3 faces that may be Bryn Calloway');
	expect(host.querySelectorAll('.faces li')).toHaveLength(3);
	expect(JSON.stringify(mocks.show.mock.calls)).toContain('Ada Byron');
	expect(JSON.stringify(mocks.show.mock.calls)).not.toContain('Bryn Calloway');

	/* Its Undo is about that group too: this one is not read again for it. */
	mocks.post.mockResolvedValue({ undone: true, put_back: 1, of: 1 });
	const reads = mocks.faceGroup.mock.calls.length;
	mocks.show.mock.calls[0][1].action.run();
	await settle();
	expect(mocks.post).toHaveBeenCalledWith('/workbench/decisions/receipt-1/undo', {});
	expect(mocks.show).toHaveBeenLastCalledWith('That decision is undone');
	expect(mocks.faceGroup.mock.calls).toHaveLength(reads);
});

describe.each([
	['a Yes on one face', 'confirmGroups', '/organize/known-people/ada?show=suggested&via=faces'],
	['a No for the whole group', 'rejectGroups', '/organize/faces']
] as const)('%s', (_what, door, next) => {
	async function press(): Promise<() => Promise<void>> {
		await settle();
		let land: (answer: unknown) => void = () => {};
		mocks[door].mockReturnValue(new Promise((done: (answer: unknown) => void) => (land = done)));
		if (door === 'confirmGroups') {
			host
				.querySelector<HTMLButtonElement>('button[aria-label="Yes, this face is Ada Byron"]')!
				.click();
		} else {
			host.querySelector<HTMLButtonElement>('.page-header button[aria-haspopup]')!.click();
			await vi.waitFor(() => {
				flushSync();
				const no = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
					words(one).includes('No, none of this group')
				);
				expect(no).toBeTruthy();
				no!.click();
			});
		}
		await settle();
		expect(mocks[door]).toHaveBeenCalled();
		return async () => {
			land({ changed: 1, offered: 2, decision_id: 'receipt-1' });
			await settle();
			expect(mocks.show).toHaveBeenCalledOnce();
		};
	}

	it('moves on to the next screen from the group it was pressed in', async () => {
		const land = await press();
		await land();
		expect(mocks.goto).toHaveBeenCalledExactlyOnceWith(next);
	});

	it.each(['the screen left', 'another group open'])('moves nobody with %s', async (how) => {
		const land = await press();
		if (how === 'the screen left') {
			void unmount(drawn!);
			drawn = undefined;
		} else mocks.at.params = { person: 'bryn', pile: 'two' };
		flushSync();
		await land();
		expect(mocks.goto).not.toHaveBeenCalled();
	});
});
