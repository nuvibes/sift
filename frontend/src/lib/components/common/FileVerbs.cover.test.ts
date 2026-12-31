// SPDX-License-Identifier: AGPL-3.0-or-later
/* The verbs carried through to what they send: each sheet answered, each refusal said, and what
   the surface under them is asked to do afterwards. */
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { pressWithMouse } from '../../../test-setup';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {
		status = 0;
		detail: string | null = null;
	},
	fetchInSession: vi.fn(),
	setCsrfToken: vi.fn()
}));

import { api, fetchInSession } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { KEPT_LOCAL_SAID } from '$lib/entity/enrichment.svelte';
import type { Actionable } from '$lib/grid/actions.svelte';
import { FOLDERS_UNREAD } from '$lib/library/destinations.svelte';
import { movable } from '$lib/library/movable.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { OrganizeAsk } from '$lib/organize/copies';
import { vaultPrompt } from '$lib/shell/vault.svelte';
import { swapAsk } from '$lib/swap/ask.svelte';
import FileVerbs from './FileVerbs.svelte';
import { Selection } from './selection.svelte';
import { flatVerbs, type Verb } from './verbs';

/* jsdom has no pointer capture, and the primitives release it on the way down. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const ONE = 'f-otter';
const TWO = ['f-otter', 'f-heron'];
const WROTE = { changed: 2, skipped: 0, reason: null, reason_many: null, vault_locked: false };

function file(id: string, over: Partial<Actionable> = {}): Actionable {
	return {
		id,
		media_type: 'video',
		favorite: false,
		rating: null,
		concealed: false,
		original_filename: `${id}.mp4`,
		...over
	};
}

type Around = Omit<Parameters<typeof FileVerbs>[1]['around'], 'selection'>;
type Doors = {
	menu: (ids: string[], subjectId?: string) => Verb[];
	bar: (ids: string[]) => Verb[];
};

let instance: ReturnType<typeof mount> | null = null;
let doors: Doors;
let selection: Selection;
let reads: Record<string, unknown>;
let writes: Record<string, unknown>;

/** An answer by path; an `Error` is a refusal, and a path nobody named answers empty. */
function answering(from: () => Record<string, unknown>) {
	return async (path: string): Promise<never> => {
		const found = from()[path] ?? {};
		if (found instanceof Error) throw found;
		return found as never;
	};
}

function draw(
	items: Actionable[] = TWO.map((id) => file(id)),
	around: Around = {},
	more: { showingHidden?: boolean; pinnable?: boolean; organizing?: OrganizeAsk } = {}
): void {
	selection = new Selection();
	instance = mount(FileVerbs, {
		target: document.body,
		props: {
			items,
			around: { selection, ...around },
			...more,
			children: createRawSnippet((given: () => Doors) => {
				doors = given();
				return { render: () => '<i></i>' };
			})
		}
	});
	flushSync();
}

function row(id: string, ids: string[]): Verb {
	const walk = (verbs: readonly Verb[]): Verb | undefined => {
		for (const verb of verbs) {
			if (verb.id === id) return verb;
			const inside = verb.children ? walk(verb.children) : undefined;
			if (inside) return inside;
		}
		return undefined;
	};
	const found = walk(doors.menu(ids, ids.length === 1 ? ids[0] : undefined));
	if (!found) throw new Error(`no ${id} row over ${ids.join(', ')}`);
	return found;
}

async function settle(): Promise<void> {
	for (let round = 0; round < 12; round += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function press(id: string, ids: string[]): Promise<void> {
	selection.toggleAll(ids);
	row(id, ids).run?.(ids);
	await settle();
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

const sheet = () => document.querySelector<HTMLElement>('[role="dialog"], [role="alertdialog"]');

/** A button in the open sheet, once it can be pressed. */
async function button(label: string): Promise<HTMLButtonElement> {
	return vi.waitFor(() => {
		flushSync();
		const found = [...(sheet()?.querySelectorAll('button') ?? [])].find(
			(one) => words(one) === label
		);
		if (!found || found.disabled) throw new Error(`no live "${label}" in: ${words(sheet())}`);
		return found;
	});
}

const sent = (path: string) =>
	vi
		.mocked(api.post)
		.mock.calls.filter(([to]) => to === path)
		.map(([, options]) => (options as { body: unknown }).body);

beforeEach(() => {
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
	vi.spyOn(toasts, 'show').mockImplementation(() => 0 as never);
	movable.forget();
	reads = {
		'/library/roots': { roots: [{ id: 'r1', name: 'Library' }] },
		'/library/folders': {
			folders: [
				{ id: 'd1', root_id: 'r1', parent_id: null, name: 'Evenings', rel_path: 'Evenings' }
			]
		},
		'/stash-boxes': { boxes: [] },
		'/music/lookup': { source: 'acoustid', label: 'AcoustID', ready: true },
		'/importing/run-now': {
			groups: [
				{
					family: 'pictures',
					label: 'Pictures',
					every: { key: 'pictures', label: 'Every picture' },
					passes: [{ key: 'thumbs', label: 'Thumbnails' }]
				}
			]
		},
		'/records/fields': { subjects: { asset: [] } },
		'/assets/f-otter/organize': { copies: [] }
	};
	writes = {};
	vi.mocked(api.get).mockImplementation(answering(() => reads));
	vi.mocked(api.post).mockImplementation(answering(() => writes));
	vi.mocked(api.put).mockImplementation(answering(() => ({})));
});

afterEach(async () => {
	if (instance) await unmount(instance, { outro: false });
	instance = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
	vaultPrompt.asking = false;
	swapAsk.open = false;
	delete (window as { sift?: unknown }).sift;
	vi.restoreAllMocks();
	vi.mocked(api.post).mockReset();
	vi.mocked(api.get).mockReset();
});

describe('a file in a folder Sift may not write in', () => {
	const offered = (ids: string[]) =>
		flatVerbs(doors.menu(ids, ids.length === 1 ? ids[0] : undefined)).map((verb) => verb.id);

	it('is offered neither Move nor Rename, as on its own page, while others are', async () => {
		reads['/assets/f-otter/organize'] = { can_organize: false, reason: 'No.', copies: [] };
		await movable.ensure();
		draw();
		expect(offered(['f-otter'])).toContain('move');
		await settle();
		expect(offered(['f-otter'])).not.toContain('move');
		expect(offered(['f-otter'])).not.toContain('rename');
		expect(offered(TWO)).toContain('move');
		expect(offered(TWO)).toContain('rename');
	});

	it('takes the answer the screen already asked for, and asks nothing itself', async () => {
		await movable.ensure();
		draw(undefined, undefined, {
			organizing: {
				id: 'f-otter',
				read: Promise.resolve({ can_organize: false } as Awaited<OrganizeAsk['read']>)
			}
		});
		offered(['f-otter']);
		await settle();
		expect(offered(['f-otter'])).not.toContain('move');
		expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).not.toContain(
			'/assets/f-otter/organize'
		);
	});
});

describe('what the surface is asked to do', () => {
	it('reads itself again once files are pinned, since the pin orders it', async () => {
		writes['/assets/pin'] = WROTE;
		const refresh = vi.fn();
		draw(undefined, { refresh }, { pinnable: true });
		await press('pin', TWO);
		expect(sent('/assets/pin')).toEqual([{ asset_ids: TWO, pinned: true }]);
		expect(refresh).toHaveBeenCalledTimes(1);
		expect(selection.count).toBe(0);
	});

	it('lets go of unhidden files on the screen of hidden ones', async () => {
		writes['/assets/vault'] = WROTE;
		const forget = vi.fn();
		draw(undefined, { forget, showingHidden: () => true }, { showingHidden: true });
		expect(row('hide', TWO).label).toBe('Unhide');
		await press('hide', TWO);
		expect(sent('/assets/vault')).toEqual([{ asset_ids: TWO, vault: false }]);
		expect(forget.mock.calls.map(([id]) => id)).toEqual(TWO);
	});

	it('keeps unhidden files on a screen that is not the hidden one', async () => {
		writes['/assets/vault'] = WROTE;
		const forget = vi.fn();
		draw(
			TWO.map((id) => file(id, { hidden: true })),
			{ forget }
		);
		await press('hide', TWO);
		expect(sent('/assets/vault')).toEqual([{ asset_ids: TWO, vault: false }]);
		expect(forget).not.toHaveBeenCalled();
	});
});

describe('the lists under Add to', () => {
	const LISTS = [
		{ id: 'assign', path: '/people' },
		{ id: 'site', path: '/sites' },
		{ id: 'collect', path: '/collections' },
		{ id: 'photo_set', path: '/photo-sets' },
		{ id: 'song', path: '/songs' }
	];

	for (const list of LISTS) {
		it(`reads ${list.path} by the letters typed and says how many more there are`, async () => {
			reads[list.path] = { items: [{ id: 'x1', name: 'Marram' }], total: 3 };
			draw();
			const page = await row(list.id, [ONE]).pick?.ask('mar');
			expect(page?.choices.map(({ id, name }) => ({ id, name }))).toEqual([
				{ id: 'x1', name: 'Marram' }
			]);
			expect(page?.more).toBe(2);
			const asked = vi.mocked(api.get).mock.calls.find(([path]) => path === list.path);
			expect(asked?.[1]?.query).toMatchObject({ prefix: 'mar' });
		});
	}

	it('marks the Photo Sets the files are on already', async () => {
		writes['/assets/memberships'] = { photo_sets: { all: ['s1'], some: ['s2'] } };
		draw();
		expect(await row('photo_set', TWO).pick?.already?.(TWO)).toEqual({ s1: 'all', s2: 'some' });
	});
});

describe('Move', () => {
	it('asks where to, by the name of the one file, and moves it there', async () => {
		writes['/assets/move'] = { ...WROTE, changed: 1, queued: 0, left: [] };
		draw();
		await settle();
		await press('move', [ONE]);
		expect(words(sheet())).toContain('Move f-otter.mp4?');
		expect(sent('/assets/move')).toEqual([]);
		pressWithMouse(sheet()?.querySelector('.ui-select'));
		await settle();
		pressWithMouse(document.querySelector('.ui-select-item'));
		await settle();
		(await button('Move')).click();
		await settle();
		expect(sent('/assets/move')).toEqual([{ asset_ids: [ONE], folder_id: 'd1' }]);
		expect(said()).toEqual(['Moved f-otter.mp4 to Evenings']);
	});

	it('says every folder is read-only when none is left to move to', async () => {
		draw();
		await settle();
		const move = row('move', TWO);
		movable.forget();
		reads['/library/folders'] = { folders: [] };
		move.run?.(TWO);
		await settle();
		expect(said()).toEqual([
			"Sift can't move files because all of your library folders are read-only. Allow Sift to change files in at least one of them first."
		]);
		expect(sheet()).toBeNull();
	});

	it('says the folders could not be read, and opens nothing', async () => {
		draw();
		await settle();
		const move = row('move', TWO);
		movable.forget();
		reads['/library/folders'] = new Error('down');
		move.run?.(TWO);
		await settle();
		expect(said()).toEqual([FOLDERS_UNREAD]);
		expect(sheet()).toBeNull();
	});
});

describe('the sheets that make or rename files', () => {
	beforeEach(async () => {
		draw([file(ONE), file('f-heron')]);
		await settle();
	});

	it('plans new names for the files picked', async () => {
		writes['/organize/rename/preview'] = { rows: [], total: 2, renaming: 0, words: {} };
		await press('rename', TWO);
		expect(words(sheet())).toContain('Rename 2 files');
		await vi.waitFor(() => expect(sent('/organize/rename/preview')).toHaveLength(1));
		expect(sent('/organize/rename/preview')[0]).toMatchObject({ asset_ids: TWO });
	});

	it('compresses the files picked, and lets the selection go once they are queued', async () => {
		writes['/compress/preflight'] = {
			audio_conversion_count: 0,
			copy_only_count: 0,
			eligible_count: 2,
			files: [],
			suggested_target_bytes: null,
			target_bytes: null,
			unreachable_count: 0
		};
		writes['/compress'] = { started: 2 };
		await press('compress', TWO);
		const go = await button('Compress 2 files');
		expect(selection.count, 'opening the sheet dropped the selection').toBe(2);
		go.click();
		await settle();
		expect(sent('/compress')).toEqual([
			expect.objectContaining({ asset_ids: TWO, preset: 'standard', force: false })
		]);
		expect(selection.count).toBe(0);
	});

	const WHOLE = {
		id: ONE,
		media_type: 'video',
		width: 640,
		height: 360,
		duration_ms: 4000,
		filename: 'f-otter.mp4',
		art: null,
		sprite: null
	};

	for (const [id, operation] of [
		['edit', 'trim'],
		['gif', 'gif']
	]) {
		it(`saves a ${operation} of the file the sheet was opened on`, async () => {
			reads[`/assets/${ONE}`] = WHOLE;
			writes[`/assets/${ONE}/edit/preflight`] = { allowed: true, output_filename: 'out.mp4' };
			writes[`/assets/${ONE}/edit`] = { output_filename: 'out.mp4' };
			await press(id, [ONE]);
			(await button('Save a copy')).click();
			await settle();
			expect(sent(`/assets/${ONE}/edit`)).toEqual([
				expect.objectContaining({ steps: [{ operation, start_ms: 0, duration_ms: 4000 }] })
			]);
			expect(selection.count).toBe(0);
		});
	}

	it('says so when the file to trim cannot be read', async () => {
		reads[`/assets/${ONE}`] = new Error('gone');
		await press('edit', [ONE]);
		expect(said()).toEqual(["Sift couldn't open this file to edit"]);
		expect(sheet()).toBeNull();
	});
});

describe('Enrich', () => {
	it('opens the matches of one file, and lets the selection go once they are applied', async () => {
		reads['/stash-boxes/matches'] = {
			total: 1,
			matches: [
				{
					asset_id: ONE,
					box_id: 'box-1',
					box_name: 'Example box',
					remote_id: 'r-1',
					grade: 'certain',
					state: 'waiting',
					found_at: 1,
					decided_at: null,
					art: null,
					record: { name: 'Low tide', fields: {} },
					changes: [
						{
							key: 'title',
							outcome: 'write',
							mine: null,
							theirs: 'Low tide',
							needs: [],
							stands: true
						}
					],
					creates: []
				}
			]
		};
		writes['/stash-boxes/matches/apply'] = { files: 1, fields: 1, created: 0, decision_id: 'd' };
		draw();
		await press('enrich', [ONE]);
		const apply = await button('Apply');
		expect(selection.count).toBe(1);
		apply.click();
		await settle();
		expect(sent('/stash-boxes/matches/apply')).toEqual([
			{ matches: [{ asset_id: ONE, box_id: 'box-1' }], create: [], settle: [] }
		]);
		expect(selection.count).toBe(0);
	});

	for (const id of ['enrich', 'enrich-all']) {
		it(`says a file has lookups turned off rather than sending it, for ${id}`, async () => {
			reads[`/stash-boxes/enrichment/asset/${ONE}`] = { kept_local: true, refused: true, runs: [] };
			draw();
			/* A menu over both files reads the rows' names, and asks nothing of either file. */
			doors.menu(TWO);
			await settle();
			const early = row(id, [ONE]);
			await settle();
			expect(row('enrich', [ONE]).disabled, 'the refusal never arrived').toBe(true);
			early.run?.([ONE]);
			await settle();
			expect(said()).toEqual([KEPT_LOCAL_SAID]);
			expect(sheet()).toBeNull();
			expect(vi.mocked(api.post)).not.toHaveBeenCalled();
		});
	}
});

describe('the song lookup and the tasks', () => {
	beforeEach(async () => {
		draw();
		/* The rows are offered once their one read has landed. */
		doors.menu(TWO);
		await settle();
	});

	it('asks for the songs of the files picked, and again only when told to', async () => {
		writes['/music/lookup/files'] = { queued: 2, said: 'Asking AcoustID about 2 files' };
		await press('enrich-acoustid', TWO);
		expect(sent('/music/lookup/files')).toEqual([{ asset_ids: TWO }]);
		expect(selection.count).toBe(0);
		await press('enrich-acoustid-again', TWO);
		expect(sent('/music/lookup/files')[1]).toEqual({ asset_ids: TWO, again: true });
	});

	it('keeps the selection when the songs could not be asked about', async () => {
		writes['/music/lookup/files'] = new Error('down');
		await press('enrich-acoustid', TWO);
		expect(said()).toEqual(["Sift couldn't look up those files on AcoustID"]);
		expect(selection.count).toBe(2);
	});

	it('runs the one task pressed over the files picked', async () => {
		writes['/assets/run'] = { said: 'Creating thumbnails for 2 files' };
		await press('run-now:pictures:thumbs', TWO);
		expect(sent('/assets/run')).toEqual([{ run: 'thumbs', asset_ids: TWO }]);
		expect(said()).toEqual(['Creating thumbnails for 2 files']);
		expect(selection.count).toBe(0);
	});

	it('runs it over a thousand files with one message, and says the most for more', async () => {
		writes['/assets/run'] = { said: 'Creating thumbnails for 1,000 files' };
		const many = Array.from({ length: 1001 }, (_, at) => `f${at}`);
		await press('run-now:pictures:thumbs', many.slice(1));
		expect(sent('/assets/run')).toEqual([{ run: 'thumbs', asset_ids: many.slice(1) }]);
		expect(said()).toEqual(['Creating thumbnails for 1,000 files']);

		await press('run-now:pictures:thumbs', many);
		expect(sent('/assets/run')).toHaveLength(1);
		expect(said()[1]).toBe('Select 1,000 files or fewer to run a task on them');
		expect(selection.count).toBe(1001);
	});
});

describe('the rows that hand over to something else', () => {
	it("asks a guest's one question about the files, by name, letting them go once sent", () => {
		session.viewer = { role: 'guest', can_save_to_device: false } as unknown as Viewer;
		draw([file(ONE), file('f-heron', { concealed: true })]);
		selection.toggleAll(TWO);
		row('ask', TWO).run?.(TWO);
		expect(swapAsk.open).toBe(true);
		expect(swapAsk.asking.files).toEqual(TWO);
		expect(swapAsk.asking.names).toEqual(['f-otter.mp4', null]);
		expect(selection.count).toBe(2);
		swapAsk.asking.done?.();
		expect(selection.count).toBe(0);
	});

	it('asks for the PIN from Unlock over locked tiles', async () => {
		draw(TWO.map((id) => file(id, { concealed: true })));
		await press('unlock', TWO);
		expect(vaultPrompt.asking).toBe(true);
	});

	it('shows one file in its folder, and says why when it could not', async () => {
		const showFile = vi.fn(async () => 'missing');
		(window as { sift?: unknown }).sift = { showFile };
		draw();
		await press('explorer', [ONE]);
		expect(showFile).toHaveBeenCalledWith(ONE);
		expect(said()).toEqual([
			"Sift can't find the file in its folder. Its drive may not be connected."
		]);
	});

	it('saves the one file to this device', async () => {
		vi.mocked(fetchInSession).mockResolvedValue({ status: 404 } as Response);
		draw();
		await press('save', [ONE]);
		expect(fetchInSession).toHaveBeenCalledWith(`/api/assets/${ONE}/save-to-device`, {
			method: 'HEAD'
		});
		expect(said()).toHaveLength(1);
		expect(said()[0]).toContain('f-otter.mp4');
		expect(selection.count).toBe(0);
	});
});

describe('Remove', () => {
	it('removes the files only once the question is answered', async () => {
		writes['/assets/delete'] = { ...WROTE, left: [], job_id: null };
		writes['/assets/delete/check'] = { inside_archives: 0, why: null };
		draw();
		await press('delete', TWO);
		expect(sent('/assets/delete')).toEqual([]);
		(await button('Remove from Sift')).click();
		await settle();
		expect(sent('/assets/delete')).toEqual([{ asset_ids: TWO, mode: 'sift' }]);
		expect(selection.count).toBe(0);
	});
});
