/* A press on many files, on the history of the page they were added to. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import EntityHistory from './EntityHistory.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const file = (at: number) => ({
	kind: 'asset',
	id: `f${at}`,
	name: `reed ${at}.mp4`,
	href: null,
	gone: false
});
const said = 'You added 7 files to it';
const PRESS = {
	at: 1757000000,
	actor: 'you',
	actor_name: 'You',
	kind: 'linked',
	what: said,
	undo: null,
	reversed: false,
	pieces: [{ text: said, kind: null, id: null, href: null, gone: false, rest: [], lead: '' }],
	means: '',
	detail: [{ kind: 'asset', words: '5 of 7 files', entries: [0, 1, 2, 3, 4].map(file) }],
	via: null,
	how: null,
	receipt: null,
	since: null,
	away: null,
	more: '',
	more_pieces: [],
	press: 'p1',
	files: 7
};

async function draw(subject: 'collection' | 'photo_set' | 'site' | 'song' | 'person' | 'tag') {
	mocks.get.mockImplementation(async (path: string) =>
		path.endsWith('/files')
			? { items: [file(5), file(6)] }
			: { items: [PRESS], total: 1, offset: 0 }
	);
	drawn = mount(EntityHistory, {
		target: document.body,
		props: { subject, id: 'c1', name: 'beach' }
	}) as Record<string, unknown>;
	await vi.waitFor(() => {
		flushSync();
		expect(document.body.textContent).toContain(said);
	});
	await tick();
}

const more = () =>
	[...document.querySelectorAll('button')].find((one) => words(one) === 'Show 2 more');

it.each([
	['collection', '/collections/c1/history/p1/files'],
	['person', '/people/c1/history/p1/files'],
	['photo_set', '/photo-sets/c1/history/p1/files'],
	['site', '/sites/c1/history/p1/files'],
	['song', '/songs/c1/history/p1/files']
] as const)('of a %s reads the rest of the files from that page', async (subject, path) => {
	await draw(subject);

	more()!.click();

	await vi.waitFor(() => {
		flushSync();
		expect(document.body.textContent).toContain('reed 6.mp4');
	});
	expect(mocks.get).toHaveBeenLastCalledWith(path, { query: { offset: 5 } });
});

it('of a tag offers only the files it was sent', async () => {
	await draw('tag');

	expect(more()).toBeUndefined();
});
