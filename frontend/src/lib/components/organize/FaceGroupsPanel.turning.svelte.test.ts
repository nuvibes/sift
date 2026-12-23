/* Between a press and its answer: the list being left is off the screen, and its count is not said
 * of the list being opened. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { PagerProps } from '$lib/components/common/Pager.svelte';
import Panel from './FaceGroupsPanel.svelte';
import { noServerAt } from '../../../test-setup';

noServerAt('/api/people', '/api/faces/fingerprints/offers', '/api/faces/work-left');

const mocks = vi.hoisted(() => ({
	toCheck: vi.fn(),
	watching: [] as (() => void)[],
	at: null as unknown as { params: { queue: string }; url: URL }
}));
vi.mock('$app/state', () => ({
	page: {
		get params() {
			return mocks.at.params;
		},
		get url() {
			return mocks.at.url;
		},
		state: {}
	},
	navigating: { to: null }
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/people/faces.svelte')>()),
	toCheck: mocks.toCheck
}));
vi.mock('$lib/library/changes.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/changes.svelte')>()),
	reloadOnLibraryChange: (again: () => void) => void mocks.watching.push(again)
}));

const LISTED = { waiting: 135, small: 900, ignored: 40 };
type Show = keyof typeof LISTED;

let host: HTMLElement;
let panel: Record<string, unknown>;
let pager: PagerProps | null;
/** Each list asked for and not answered yet. */
let owed: { answer: () => void; refuse: () => void }[];

beforeEach(() => {
	owed = [];
	mocks.watching.length = 0;
	const at = $state({
		params: { queue: 'faces-to-name' },
		url: new URL('http://sift.test/organize/faces-to-name')
	});
	mocks.at = at;
	mocks.toCheck.mockReset();
	mocks.toCheck.mockImplementation(
		(query: { limit: number; offset?: number }, show: Show) =>
			new Promise((done, fail) => {
				const offset = query.offset ?? 0;
				owed.push({
					refuse: () => fail(new Error('refused')),
					answer: () =>
						done({
							items: Array.from({ length: query.limit }, (_one, at) => ({
								kind: 'group',
								id: `${show}-${offset + at}`,
								size: 9,
								status: show === 'ignored' ? 'ignored' : 'open',
								faces: []
							})),
							total: LISTED[show],
							offset,
							small_groups: LISTED.small
						})
				});
			})
	);
	host = document.body.appendChild(document.createElement('div'));
	panel = mount(Panel, {
		target: host,
		props: { onpaging: (now: PagerProps | null) => void (pager = now) }
	});
	flushSync();
});

afterEach(() => {
	void unmount(panel);
	host.remove();
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}
async function answered(how: 'answer' | 'refuse' = 'answer') {
	owed.shift()![how]();
	await settle();
}
const goes = (address: string, queue = 'faces-to-name') => {
	mocks.at.params = { queue };
	mocks.at.url = new URL(`http://sift.test/organize/${address}`);
	flushSync();
};
const groups = () => [...host.querySelectorAll('.wall > li')].length;
const loading = () => host.querySelector('[aria-busy="true"]') !== null;

it('says it is loading before the first answer, and says no count', async () => {
	expect(loading()).toBe(true);
	expect(pager).toMatchObject({ total: 0, loading: true });
	await answered();
	expect([groups(), loading()]).toEqual([24, false]);
	expect(pager).toMatchObject({ total: 135, loading: false, noun: 'unnamed groups' });
});

it.each([
	['the small groups', 'faces-to-name?show=small', 'faces-to-name', 'small groups', 900],
	['the discarded groups', 'discarded-faces', 'discarded-faces', 'discarded groups', 40]
])(
	'takes the groups down when %s are opened, and says no count until theirs comes',
	async (_what, address, queue, noun, total) => {
		await answered();
		goes(address, queue);
		expect([groups(), loading()]).toEqual([0, true]);
		expect(pager).toMatchObject({ total: 0, shown: 0, loading: true, noun });
		await answered();
		expect([groups(), loading()]).toEqual([24, false]);
		expect(pager).toMatchObject({ total, loading: false, noun });

		goes('faces-to-name');
		expect([groups(), loading()]).toEqual([0, true]);
		expect(pager).toMatchObject({ total: 0, loading: true, noun: 'unnamed groups' });
	}
);

it('takes a page down when another is asked for, and keeps the count, which is the same list', async () => {
	await answered();
	pager!.onnext();
	flushSync();
	expect([groups(), loading()]).toEqual([0, true]);
	expect(pager).toMatchObject({ offset: 24, total: 135, loading: false });
	await answered();
	expect([groups(), loading()]).toEqual([24, false]);
});

it('keeps the groups on screen while the same page is read again', async () => {
	await answered();
	mocks.watching.forEach((again) => again());
	flushSync();
	expect(owed).toHaveLength(1);
	expect([groups(), loading()]).toEqual([24, false]);
});

it('says so when the list opened could not be read, and leaves no count of the other', async () => {
	await answered();
	goes('faces-to-name?show=small');
	await answered('refuse');
	expect(host.querySelector('[role="alert"]')?.textContent).toContain(
		"The groups couldn't be loaded. Reload the page to try again."
	);
	expect([groups(), loading()]).toEqual([0, false]);
	expect(pager).toMatchObject({ total: 0 });

	goes('discarded-faces', 'discarded-faces');
	expect(host.querySelector('[role="alert"]')).toBeNull();
	expect(loading()).toBe(true);
	await answered();

	goes('faces-to-name');
	expect(host.querySelector('[role="alert"]')).toBeNull();
	await answered();
	expect(groups()).toBe(24);
});

it('says nothing of a list left before its read was refused', async () => {
	await answered();
	goes('faces-to-name?show=small');
	goes('discarded-faces', 'discarded-faces');
	await answered('refuse');
	expect(host.querySelector('[role="alert"]')).toBeNull();
	expect([groups(), loading()]).toEqual([0, true]);
	await answered();
	expect(groups()).toBe(24);
});

it('keeps the groups when reading the same page again is refused', async () => {
	await answered();
	mocks.watching.forEach((again) => again());
	await answered('refuse');
	expect(host.querySelector('[role="alert"]')).toBeNull();
	expect(groups()).toBe(24);
});
