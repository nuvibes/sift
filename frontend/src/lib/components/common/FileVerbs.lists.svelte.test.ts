/*
 * The lists under Add to, past the pick itself: which of them the files are already on, taking the
 * files back off, and creating a new one from the typed name. Driven through the doors the host
 * hands its children, as `FileVerbs.add-to` does.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { collections } from '$lib/library/collections.svelte';
import { people, sites } from '$lib/people/people.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { songs } from '$lib/entity/songs.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { tags } from '$lib/entity/tags.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { Actionable } from '$lib/grid/actions.svelte';
import Probe from './FileVerbsDoorsProbe.test.svelte';
import { Selection } from './selection.svelte';
import type { Verb, VerbPick } from './verbs';

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({})),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {
		status = 0;
		detail: string | null = null;
	},
	setCsrfToken: vi.fn()
}));

const WROTE = { changed: 1, skipped: 0, reason: null, reason_many: null, vault_locked: false };

function file(id: string): Actionable {
	return {
		id,
		media_type: 'video',
		favorite: false,
		rating: null,
		concealed: false,
		original_filename: `${id}.mp4`
	};
}

const ONE = 'f-otter';
const FILES = [file(ONE), file('f-heron')];
const CHOICE = { id: 'thing-1', name: 'Marram' };

let instance: ReturnType<typeof mount> | null = null;

function lists(): (id: string) => VerbPick {
	if (instance) unmount(instance);
	let handed: ((ids: string[], subjectId?: string) => Verb[]) | null = null;
	instance = mount(Probe, {
		target: document.body,
		props: {
			items: FILES,
			selection: new Selection(),
			ondoors: (given: { menu: (ids: string[], subjectId?: string) => Verb[] }) =>
				(handed = given.menu)
		}
	});
	flushSync();
	if (handed === null) throw new Error('the host drew nothing');
	const add = (handed as (ids: string[], subjectId?: string) => Verb[])([ONE], ONE).find(
		(verb) => verb.id === 'add'
	);
	return (id) => {
		const pick = add?.children?.find((one) => one.id === id)?.pick;
		if (!pick) throw new Error(`no list behind ${id}`);
		return pick;
	};
}

const list = (id: string): VerbPick => lists()(id);

const memberships = (over: Record<string, { all: string[]; some: string[] }> = {}) => ({
	people: { all: [], some: [] },
	sites: { all: [], some: [] },
	collections: { all: [], some: [] },
	photo_sets: { all: [], some: [] },
	tags: { all: [], some: [] },
	songs: { all: [], some: [] },
	favorite: 'none',
	...over
});

/** Every toast's text, a link's words joined in. */
function said(): string[] {
	return vi
		.mocked(toasts.show)
		.mock.calls.map(([message]) =>
			typeof message === 'string'
				? message
				: (message as (string | { text: string })[])
						.map((part) => (typeof part === 'string' ? part : part.text))
						.join('')
		);
}

beforeEach(() => {
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
	vi.spyOn(toasts, 'show').mockImplementation(() => 0 as never);
	vi.mocked(api.post).mockReset();
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
	vi.restoreAllMocks();
});

describe('which lists the files are already on', () => {
	it('asks the server once and marks every list as all or some of the files', async () => {
		vi.mocked(api.post).mockResolvedValue(
			memberships({ tags: { all: ['t-dune'], some: ['t-reed'] } })
		);
		const tag = list('tag');

		expect(await tag.already?.([ONE, 'f-heron'])).toEqual({ 't-dune': 'all', 't-reed': 'some' });
		expect(api.post).toHaveBeenCalledWith('/assets/memberships', {
			body: { asset_ids: [ONE, 'f-heron'] }
		});
	});

	it('answers a second list over the same files from the one question', async () => {
		vi.mocked(api.post).mockResolvedValue(
			memberships({ collections: { all: ['c-1'], some: [] }, songs: { all: [], some: ['s-1'] } })
		);
		const both = lists();
		await both('collect').already?.([ONE]);
		const song = both('song');

		expect(await song.already?.([ONE])).toEqual({ 's-1': 'some' });
		expect(api.post).toHaveBeenCalledTimes(1);
	});

	it('splits a selection past the server cap and joins the answers', async () => {
		const many = Array.from({ length: 501 }, (_, at) => `f-${at}`);
		vi.mocked(api.post)
			.mockResolvedValueOnce(
				memberships({ people: { all: ['p-both', 'p-first'], some: ['p-some'] } })
			)
			.mockResolvedValueOnce(memberships({ people: { all: ['p-both'], some: [] } }));
		const person = list('assign');

		const marks = await person.already?.(many);

		expect(api.post).toHaveBeenCalledTimes(2);
		expect(vi.mocked(api.post).mock.calls[0][1]).toEqual({
			body: { asset_ids: many.slice(0, 500) }
		});
		expect(vi.mocked(api.post).mock.calls[1][1]).toEqual({ body: { asset_ids: ['f-500'] } });
		expect(marks).toEqual({ 'p-both': 'all', 'p-first': 'some', 'p-some': 'some' });
	});

	it('marks nothing when the question fails, rather than marking wrongly', async () => {
		vi.mocked(api.post).mockRejectedValue(new Error('down'));
		const site = list('site');

		expect(await site.already?.([ONE])).toEqual({});
	});

	it('asks again after a list was changed', async () => {
		vi.mocked(api.post).mockResolvedValue(memberships());
		vi.spyOn(tags, 'assign').mockResolvedValue(WROTE);
		const tag = list('tag');
		await tag.already?.([ONE]);

		await tag.unpick?.([ONE], CHOICE);
		await tag.already?.([ONE]);

		expect(api.post).toHaveBeenCalledTimes(2);
	});
});

describe('taking the files back off a list', () => {
	const OFF: { id: string; wrote: () => unknown; says: string }[] = [
		{
			id: 'tag',
			wrote: () => vi.spyOn(tags, 'assign').mockResolvedValue(WROTE),
			says: 'f-otter.mp4 is no longer tagged Marram'
		},
		{
			id: 'assign',
			wrote: () =>
				vi.spyOn(people, 'assign').mockResolvedValue({
					...WROTE,
					only: { id: ONE, name: 'f-otter.mp4' },
					decision_ids: ['d1'],
					faces: 0
				}),
			says: 'f-otter.mp4 was removed from Marram'
		},
		{
			id: 'site',
			wrote: () =>
				vi.spyOn(people, 'filedUnder').mockResolvedValue({ ...WROTE, decision_ids: ['d2'] }),
			says: 'f-otter.mp4 was removed from the Site Marram'
		},
		{
			id: 'collect',
			wrote: () => vi.spyOn(collections, 'removeItems').mockResolvedValue(WROTE),
			says: 'f-otter.mp4 was removed from the Collection Marram'
		},
		{
			id: 'photo_set',
			wrote: () => vi.spyOn(photoSets, 'remove').mockResolvedValue(WROTE),
			says: 'f-otter.mp4 was removed from the Photo Set Marram'
		},
		{
			id: 'song',
			wrote: () => vi.spyOn(songs, 'remove').mockResolvedValue(WROTE),
			says: 'f-otter.mp4 was removed from the Song Marram'
		}
	];

	for (const place of OFF) {
		it(`takes the file off and says so, for ${place.id}`, async () => {
			// No face in the file carries the name, so a person comes off with no question.
			vi.mocked(api.post).mockResolvedValueOnce({ faces: 0, files: [] });
			const store = place.wrote();
			const pick = list(place.id);

			expect(await pick.unpick?.([ONE], CHOICE)).toBe('landed');

			expect(store).toHaveBeenCalledTimes(1);
			expect(said()).toEqual([place.says]);
		});
	}

	it('offers an Undo for the Site it came off, and none for a tag', async () => {
		vi.spyOn(people, 'filedUnder').mockResolvedValue({ ...WROTE, decision_ids: ['d2'] });
		vi.spyOn(tags, 'assign').mockResolvedValue(WROTE);

		await list('site').unpick?.([ONE], CHOICE);
		await list('tag').unpick?.([ONE], CHOICE);

		const [site, tag] = vi.mocked(toasts.show).mock.calls.map(([, how]) => how?.action);
		expect(tag).toBeUndefined();
		expect(site?.label).toBe('Undo');
		site?.run();
		await vi.waitFor(() =>
			expect(vi.mocked(api.post).mock.calls.map(([path]) => path)).toContain(
				'/workbench/decisions/d2/undo'
			)
		);
	});

	it('names the file as a link, and the one of several the server names', async () => {
		vi.spyOn(tags, 'assign')
			.mockResolvedValueOnce(WROTE)
			.mockResolvedValueOnce({ ...WROTE, only: { id: 'f-heron', name: 'f-heron.mp4' } })
			.mockResolvedValueOnce({ ...WROTE, skipped: 1, reason: 'It is not tagged.' });
		await list('tag').unpick?.([ONE], CHOICE);
		expect(vi.mocked(toasts.show).mock.calls[0][0]).toContainEqual({
			text: 'f-otter.mp4',
			kind: 'asset',
			id: ONE
		});

		await list('tag').unpick?.([ONE, 'f-heron'], CHOICE);
		expect(said()[1]).toBe('f-heron.mp4 is no longer tagged Marram');

		// Of two sent, one was tagged: an answer that names none is still counted as it was.
		await list('tag').unpick?.([ONE, 'f-heron'], CHOICE);
		expect(said()[2]).toBe('One file is no longer tagged Marram');
	});

	it('counts several files in the sentence', async () => {
		vi.spyOn(tags, 'assign').mockResolvedValue({ ...WROTE, changed: 2 });
		const tag = list('tag');

		await tag.unpick?.([ONE, 'f-heron'], CHOICE);

		expect(said()).toEqual(['2 files are no longer tagged Marram']);
	});

	it('says what was left on, and only that, when nothing came off', async () => {
		vi.spyOn(songs, 'remove').mockResolvedValue({ ...WROTE, changed: 0, skipped: 1 });
		const song = list('song');

		expect(await song.unpick?.([ONE], CHOICE)).toBe('refused');

		expect(said()).toEqual(["One file couldn't be included."]);
	});

	it('says so when the write fails', async () => {
		vi.spyOn(collections, 'removeItems').mockRejectedValue(new Error('down'));
		const collect = list('collect');

		expect(await collect.unpick?.([ONE], CHOICE)).toBe('refused');

		expect(said()).toEqual(["Sift couldn't remove Marram. Try again."]);
	});

	it('refuses an empty set without a write', async () => {
		const store = vi.spyOn(tags, 'assign').mockResolvedValue(WROTE);
		const tag = list('tag');

		expect(await tag.unpick?.([], CHOICE)).toBe('refused');
		expect(store).not.toHaveBeenCalled();
	});
});

describe('creating a list from the typed name', () => {
	it.each([
		['tag', tags, 'tag'],
		['assign', people, 'person']
	] as const)('sends a typed %s with the files, in one write', async (which, store, kind) => {
		const made = vi.spyOn(store, 'create');
		const who = { id: 'x-new', name: 'Sedge', made: true };
		const write = vi
			.spyOn(store, 'assign')
			.mockResolvedValue({ ...WROTE, decision_ids: ['d1'], [kind]: who } as never);

		const row = await list(which).create?.('sedge');
		expect(made).not.toHaveBeenCalled();
		expect(await list(which).pick(['a'], row!)).toBe('landed');

		expect(write).toHaveBeenCalledWith(['a'], [], true, 'sedge');
		// The picker remembers the pick by the id the write answered.
		expect(row).toEqual({ id: 'x-new', name: 'Sedge' });
	});

	it('creates a song and answers it as a row', async () => {
		vi.spyOn(songs, 'create').mockResolvedValue({ id: 's-new', name: 'Sedge' } as never);

		expect(await list('song').create?.('Sedge')).toEqual({ id: 's-new', name: 'Sedge' });
	});

	it('hands a Site, a collection and a Photo Set to their own store', async () => {
		const site = vi.spyOn(sites, 'create').mockResolvedValue({ id: 'x', name: 'Sedge' } as never);
		const coll = vi
			.spyOn(collections, 'create')
			.mockResolvedValue({ id: 'y', name: 'Sedge' } as never);
		const set = vi
			.spyOn(photoSets, 'create')
			.mockResolvedValue({ id: 'z', name: 'Sedge' } as never);

		const all = lists();
		await all('site').create?.('Sedge');
		await all('collect').create?.('Sedge');
		await all('photo_set').create?.('Sedge');

		expect(site).toHaveBeenCalledWith('Sedge');
		expect(coll).toHaveBeenCalledWith('Sedge');
		expect(set).toHaveBeenCalledWith('Sedge');
	});
});

describe('the rows a list asks for', () => {
	it('reads one page of tags and says how many more did not fit', async () => {
		vi.spyOn(tags, 'choices').mockResolvedValue({
			items: [{ id: 't-dune', name: 'Dune' }],
			total: 4
		} as never);

		const page = await list('tag').ask('du');

		expect(page.choices.map((one) => one.name)).toEqual(['Dune']);
		expect(page.more).toBe(3);
	});
});
