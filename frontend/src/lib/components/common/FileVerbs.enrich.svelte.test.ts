/*
 * The enrich rows over files: Enrich and Auto-enrich over a selection, and the two marks that keep
 * a file from leaving, Don't enrich and Don't swap, each reversing its own row once answered.
 * Driven through the doors the host hands its children, as `FileVerbs.add-to` does.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { Actionable } from '$lib/grid/actions.svelte';
import Probe from './FileVerbsDoorsProbe.test.svelte';
import { Selection } from './selection.svelte';
import type { Verb } from './verbs';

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

describe('Enrich over a selection', () => {
	it('asks the stash-boxes about every file picked, and lets the selection go', async () => {
		vi.mocked(api.post).mockResolvedValue({ asked: 2, skipped: 0 });
		draw();
		selection.toggleAll(TWO);

		row('enrich', TWO).run?.(TWO);
		await settle();

		expect(api.post).toHaveBeenCalledWith('/stash-boxes/scan', { body: { assets: TWO } });
		expect(said()[0]).toContain('Looking up');
		expect(selection.count).toBe(0);
	});

	it('asks with exact matches filled in on Auto-enrich', async () => {
		vi.mocked(api.post).mockResolvedValue({ asked: 2, skipped: 0 });
		draw();

		// The first menu asks what its flyout offers; the one after carries it.
		row('auto-enrich', TWO);
		await settle();
		const every = row('auto-enrich', TWO).children?.find((one) => one.id === 'enrich-all');
		expect(every?.label).toBe('All stash-boxes');

		every?.run?.(TWO);
		await settle();

		expect(api.post).toHaveBeenCalledWith('/stash-boxes/scan', {
			body: { assets: TWO, box: 'all', auto: true }
		});
		expect(said()[0]).toContain('Sift applies exact matches automatically.');
	});

	it('keeps the selection when the stash-boxes could not be asked', async () => {
		vi.mocked(api.post).mockRejectedValue(new Error('down'));
		draw();
		selection.toggleAll(TWO);

		row('enrich', TWO).run?.(TWO);
		await settle();

		expect(said()).toContain("Sift couldn't look up those files on your stash-boxes");
		expect(selection.count).toBe(2);
	});
});

describe("Don't enrich", () => {
	it('keeps the file local, says so, and offers the way back on the same row', async () => {
		vi.mocked(api.put).mockResolvedValue({ kept_local: true });
		draw();
		const keep = row('keep-local', [ONE]);
		expect(keep.label).toBe("Don't enrich");

		keep.run?.([ONE]);
		await settle();

		expect(api.put).toHaveBeenCalledWith(`/stash-boxes/enrichment/asset/${ONE}/keep-local`, {
			body: { kept_local: true }
		});
		expect(said()[0]).toContain("Sift won't look up this file");
		expect(row('keep-local', [ONE]).label).toBe('Allow enrichment');
	});

	it('says so when the mark could not be changed, and keeps the selection', async () => {
		vi.mocked(api.put).mockRejectedValue(new Error('down'));
		draw();
		selection.toggleAll(TWO);

		row('keep-local', TWO).run?.(TWO);
		await settle();

		expect(said()).toContain("Sift couldn't change the enrichment choice");
		expect(selection.count).toBe(2);
	});
});

describe("Don't swap", () => {
	it('keeps the file out of swaps, says so, and offers the way back on the same row', async () => {
		vi.mocked(api.put).mockResolvedValue({ id: ONE, kept_out_here: true });
		draw();
		const keep = row('keep-from-swaps', [ONE]);
		expect(keep.label).toBe("Don't swap");

		keep.run?.([ONE]);
		await settle();

		expect(api.put).toHaveBeenCalledWith(`/swap/keep-out/asset/${ONE}`, {
			body: { kept_out: true }
		});
		expect(said()).toContain('Kept out of Swaps');
		expect(row('keep-from-swaps', [ONE]).label).toBe('Allow swapping');
	});

	it('says so when the mark could not be changed', async () => {
		vi.mocked(api.put).mockRejectedValue(new Error('down'));
		draw();

		row('keep-from-swaps', [ONE]).run?.([ONE]);
		await settle();

		expect(said()).toContain("Sift couldn't change whether this stays out of Swaps. Try again.");
	});
});
