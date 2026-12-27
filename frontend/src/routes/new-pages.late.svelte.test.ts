// SPDX-License-Identifier: AGPL-3.0-or-later
/* Creating a thing and leaving before the answer: the thing is created and said by name, and the
 * person stays on the screen opened since. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';

const mocks = vi.hoisted(() => ({
	goto: vi.fn(),
	show: vi.fn(),
	create: vi.fn(),
	cover: vi.fn(),
	navigating: { to: null as null | { url: URL } },
	oncreate: null as unknown as (draft: object, cover: File | null) => Promise<void>
}));

vi.mock('$app/navigation', () => ({
	goto: mocks.goto,
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: mocks.navigating,
	page: { params: {}, state: {}, url: new URL('http://localhost/new') }
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
/* Every page hands the shared form its own `create`. */
vi.mock('$lib/components/entity/NewEntity.svelte', () => ({
	default: (_anchor: unknown, props: { oncreate: typeof mocks.oncreate }) => {
		mocks.oncreate = props.oncreate;
	}
}));
/* What only a guest is shown, and the heaviest to load. */
vi.mock('$lib/components/common', () => ({ Empty: () => {} }));
vi.mock('$lib/components/shell/PageFrame.svelte', () => ({ default: () => {} }));
vi.mock('$lib/api/client', () => ({ api: { put: vi.fn(), post: mocks.cover, get: vi.fn() } }));
vi.mock('$lib/entity/entity-tags.svelte', () => ({ entityTags: { set: vi.fn() } }));
vi.mock('$lib/components/entity/record-draft', () => ({ recordFrom: () => ({}) }));
const creates = { create: mocks.create, update: vi.fn(), uploadCover: mocks.cover };
vi.mock('$lib/people/people.svelte', () => ({ people: creates, sites: creates }));
vi.mock('$lib/entity/tags.svelte', () => ({ tags: creates }));
vi.mock('$lib/entity/songs.svelte', () => ({ songs: creates }));
vi.mock('$lib/library/photo-sets.svelte', () => ({ photoSets: creates }));
vi.mock('$lib/library/collections.svelte', () => ({ collections: creates }));

const PAGES = {
	people: (await import('./people/new/+page.svelte')).default,
	sites: (await import('./sites/new/+page.svelte')).default,
	tags: (await import('./tags/new/+page.svelte')).default,
	'photo-sets': (await import('./photo-sets/new/+page.svelte')).default,
	songs: (await import('./songs/new/+page.svelte')).default,
	collections: (await import('./collections/new/+page.svelte')).default
};

let drawn: ReturnType<typeof mount> | undefined;
let land: (made: object) => void;

beforeEach(() => {
	mocks.navigating.to = null;
	mocks.create.mockReturnValue(new Promise((done) => (land = done)));
});
afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	vi.clearAllMocks();
});

describe.each(Object.entries(PAGES))('a new thing on %s', (kind, Page) => {
	function press(cover: File | null = null): Promise<void> {
		drawn = mount(Page, { target: document.body });
		flushSync();
		return mocks.oncreate({ name: 'Harbor' }, cover);
	}

	it('opens once it is created', async () => {
		const done = press();
		land({ id: 'n1' });
		await done;
		expect(mocks.goto).toHaveBeenCalledExactlyOnceWith(`/${kind}/n1`);
	});

	it.each(['left', 'leaving'])('is said by name and not opened for somebody %s', async (how) => {
		const done = press();
		if (how === 'left') {
			unmount(drawn!);
			drawn = undefined;
		} else mocks.navigating.to = { url: new URL('http://localhost/browse') };
		land({ id: 'n1' });
		await done;
		expect(JSON.stringify(mocks.show.mock.calls)).toContain('"text":"Harbor"');
		expect(mocks.goto).not.toHaveBeenCalled();
	});

	it('is said to be added, with what stopped its picture kept beside the words', async () => {
		const failure = new Error('no');
		mocks.cover.mockRejectedValueOnce(failure);
		const done = press(new File([], 'cover.jpg'));
		land({ id: 'n1' });
		await done;
		const [said, how] = mocks.show.mock.calls[0];
		expect(wordsOf(said)).toMatch(/^Harbor was added, but /);
		expect(how).toEqual({ tone: 'error', partFailure: failure });
	});
});
