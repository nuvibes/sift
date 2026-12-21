/*
 * The everyday rows over files, pressed: the heart, a rating, Hide, the link, the similar-files
 * wall and the sheets that Share, Rename and Delete open. Driven through the doors the host hands
 * its children, as `FileVerbs.add-to` does.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { goto } from '$app/navigation';

import { api } from '$lib/api/client';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { Actionable } from '$lib/grid/actions.svelte';
import Probe from './FileVerbsDoorsProbe.test.svelte';
import { Selection } from './selection.svelte';
import type { Verb } from './verbs';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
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
const TWO = ['f-otter', 'f-heron'];
const FILES = TWO.map(file);

let instance: ReturnType<typeof mount> | null = null;
let menu: ((ids: string[], subjectId?: string) => Verb[]) | null = null;
let selection: Selection;

function draw() {
	if (instance) unmount(instance);
	selection = new Selection();
	instance = mount(Probe, {
		target: document.body,
		props: {
			items: FILES,
			selection,
			ondoors: (given: { menu: (ids: string[], subjectId?: string) => Verb[] }) =>
				(menu = given.menu)
		}
	});
	flushSync();
	if (menu === null) throw new Error('the host drew nothing');
}

/** A row anywhere in the menu over these files, flyouts included. */
function row(id: string, ids: string[]): Verb {
	const walk = (verbs: readonly Verb[]): Verb | undefined => {
		for (const verb of verbs) {
			if (verb.id === id) return verb;
			const inside = verb.children ? walk(verb.children) : undefined;
			if (inside) return inside;
		}
		return undefined;
	};
	const found = walk(menu!(ids, ids.length === 1 ? ids[0] : undefined));
	if (!found) throw new Error(`no ${id} row over ${ids.join(', ')}`);
	return found;
}

async function settle() {
	for (let round = 0; round < 6; round += 1) {
		await Promise.resolve();
		flushSync();
	}
}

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
	vi.mocked(api.put).mockReset();
	vi.mocked(api.get).mockReset();
	/* The stash-boxes and the song lookup are read once for the session, so they are answered
	   the same way in every test: no box, and a lookup that is ready. */
	vi.mocked(api.get).mockImplementation(async (path: string) => {
		if (path === '/stash-boxes') return { boxes: [] };
		if (path.startsWith('/sharing')) return [];
		if (path === '/music/lookup') return { source: 'lookup', label: 'Song lookup', ready: true };
		return {};
	});
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	menu = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
	vi.restoreAllMocks();
});

const WROTE = { changed: 1, skipped: 0, reason: null, reason_many: null, vault_locked: false };

const dialogTitle = () =>
	document
		.querySelector('[role="dialog"] .title, [role="alertdialog"] .title')
		?.textContent?.trim();

describe('the heart and the stars', () => {
	it('hearts the files picked in one write', async () => {
		vi.mocked(api.post).mockResolvedValue(WROTE);
		draw();

		row('favorite', TWO).run?.(TWO);
		await settle();

		expect(api.post).toHaveBeenCalledWith('/assets/favorite', {
			body: { asset_ids: TWO, favorite: true }
		});
	});

	it('rates the files picked with the stars chosen', async () => {
		vi.mocked(api.post).mockResolvedValue(WROTE);
		draw();
		const stars = row('rate', TWO);
		expect(stars.stars).toBe(true);

		stars.rate?.(TWO, 4);
		await settle();

		expect(api.post).toHaveBeenCalledWith('/assets/rating', {
			body: { asset_ids: TWO, rating: 4 }
		});
	});
});

describe('Hide', () => {
	it('puts the files picked in the vault', async () => {
		vi.mocked(api.post).mockResolvedValue(WROTE);
		vi.mocked(api.put).mockResolvedValue({});
		draw();

		row('hide', TWO).run?.(TWO);
		await settle();

		const wrote = [...vi.mocked(api.post).mock.calls, ...vi.mocked(api.put).mock.calls].map(
			([path]) => path
		);
		expect(wrote.some((path) => String(path).includes('vault'))).toBe(true);
	});
});

describe('the rows that go somewhere', () => {
	it('opens the wall of files like this one', async () => {
		draw();

		row('similar', [ONE]).run?.([ONE]);
		await settle();

		expect(vi.mocked(goto).mock.calls.at(-1)?.[0]).toContain(ONE);
	});

	it('says when the link could not be copied', async () => {
		Object.defineProperty(navigator, 'clipboard', {
			configurable: true,
			value: { writeText: vi.fn(async () => Promise.reject(new Error('denied'))) }
		});
		draw();

		row('link', [ONE]).run?.([ONE]);
		await settle();

		expect(said()).toContain("The link couldn't be copied");
	});
});

describe('the rows that open a sheet', () => {
	it('opens Share on the files picked', async () => {
		draw();

		row('share', TWO).run?.(TWO);
		await settle();

		expect(document.querySelector('[role="dialog"], [role="alertdialog"]')).not.toBeNull();
	});

	it('asks before deleting the files picked', async () => {
		draw();

		row('delete', TWO).run?.(TWO);
		await settle();

		expect(dialogTitle()).toMatch(/2 files/);
		expect(api.del).not.toHaveBeenCalled();
	});
});
