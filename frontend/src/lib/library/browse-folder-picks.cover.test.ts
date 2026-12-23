// SPDX-License-Identifier: AGPL-3.0-or-later
/* Several folders picked on Browse and told one thing: which rows are offered, what each press
   sends, and the picks let go once it has landed. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const held = vi.hoisted(() => ({ session: { isAdmin: true } }));
vi.mock('$lib/shell/session.svelte', () => ({ session: held.session }));

import { api } from '$lib/api/client';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { toasts } from '$lib/shell/toasts.svelte';
import { swapAsk } from '$lib/swap/ask.svelte';
import { swapMode } from '$lib/swap/mode.svelte';
import { BrowseFolderPicks } from './browse-folder-picks.svelte';
import type { Zip } from './folder-photo-sets';
import type { Folder } from './tree';

const post = vi.spyOn(api, 'post');
const put = vi.spyOn(api, 'put');
const show = vi.spyOn(toasts, 'show');
const share = vi.fn();
const reload = vi.fn(async () => undefined);

const folder = (id: string, more: Partial<Folder> = {}): Folder =>
	({ id, name: `${id} folder`, parent_id: 'top', root_id: 'root', ...more }) as Folder;

const ZIP: Zip = { folder_id: 'top', name: 'dunes.zip' } as Zip;
let folders: Folder[];

function picks(...picked: string[]): BrowseFolderPicks {
	const made = new BrowseFolderPicks({
		folder: (id) => folders.find((one) => one.id === id),
		zip: (id) => (id === 'zip:dunes.zip' ? ZIP : undefined),
		drawn: () => folders.map((one) => one.id),
		share,
		reload
	});
	for (const id of picked) made.selection.toggle(id);
	return made;
}

const labels = (made: BrowseFolderPicks, ids: string[]) => made.verbs(ids).map((one) => one.label);

/** One press, and everything it sets going, the picks let go last. */
async function press(made: BrowseFolderPicks, ids: string[], label: string): Promise<void> {
	const verb = made.verbs(ids).find((one) => one.label === label);
	if (!verb?.run) throw new Error(`no ${label} among ${labels(made, ids).join(', ')}`);
	verb.run(ids);
	await vi.waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
	expect(made.selection.count, 'the picks were kept after the press').toBe(0);
}

const said = () => show.mock.calls.map(([words]) => wordsOf(words));

beforeEach(() => {
	held.session.isAdmin = true;
	folders = [folder('top', { parent_id: null }), folder('a'), folder('b')];
	post.mockReset().mockResolvedValue({});
	put.mockReset().mockResolvedValue({});
	show.mockReset().mockReturnValue(0);
	share.mockReset();
	reload.mockClear();
	swapMode.leave();
	swapAsk.open = false;
});

describe('what a menu acts on', () => {
	it('is every pick in the order drawn from a picked row, and that row alone from another', () => {
		const made = picks('b', 'a');
		expect(made.targets('a')).toEqual(['a', 'b']);
		expect(made.targets('top')).toEqual(['top']);
	});
});

describe('the rows offered', () => {
	it('are everything for an admin, and only who sees it and asking for anybody else', () => {
		const made = picks('a', 'b');
		expect(labels(made, ['a', 'b'])).toEqual([
			'Create a Photo Set',
			'Auto-enrich',
			'Scan now',
			'Hide',
			'Share',
			"Don't enrich",
			"Don't swap",
			'Offer in a swap'
		]);
		held.session.isAdmin = false;
		expect(labels(made, ['a', 'b'])).toEqual(['Scan now', 'Ask for a swap', 'Hide']);
	});

	it('offer the way back only where every folder picked is marked so', () => {
		const marks = { hidden: true, keep_local: true, keep_from_swaps: true };
		folders = [folder('a', marks), folder('b')];
		expect(labels(picks(), ['a', 'b'])).toEqual(
			expect.arrayContaining(['Hide', "Don't enrich", "Don't swap"])
		);
		expect(labels(picks(), ['a'])).toEqual(
			expect.arrayContaining(['Unhide', 'Allow enrichment', 'Allow swapping'])
		);
		expect(labels(picks(), ['a', 'gone'])).toContain('Hide');
	});

	it('are the one a ZIP file can take where one is among them, and none for a guest', () => {
		expect(labels(picks(), ['a', 'zip:dunes.zip'])).toEqual(['Create a Photo Set']);
		held.session.isAdmin = false;
		expect(labels(picks(), ['a', 'zip:dunes.zip'])).toEqual([]);
	});
});

describe('a press over the picks', () => {
	it('scans the folders that hold the rest, a library folder as a whole', async () => {
		await press(picks('top', 'a'), ['top', 'a'], 'Scan now');
		expect(post.mock.calls).toEqual([
			['/library/roots/root/rescan', { query: { scan_only: true } }]
		]);
		expect(said()).toEqual(['Checking top folder for new files']);
	});

	it('scans a folder inside a library folder alone', async () => {
		await press(picks('a'), ['a'], 'Scan now');
		expect(post.mock.calls).toEqual([
			['/library/roots/root/rescan', { query: { folder_id: 'a', scan_only: true } }]
		]);
	});

	it('names a folder that has left the screen as one, rather than by its id', async () => {
		await press(picks('a'), ['gone'], 'Scan now');
		expect(post).not.toHaveBeenCalled();
		expect(said()).toEqual(["A folder couldn't be scanned"]);
	});

	it('asks the stash-boxes about each', async () => {
		await press(picks('a', 'b'), ['a', 'b'], 'Auto-enrich');
		expect(post.mock.calls).toEqual([
			['/stash-boxes/scan', { body: { folder: 'a', auto: true } }],
			['/stash-boxes/scan', { body: { folder: 'b', auto: true } }]
		]);
	});

	it("puts Don't enrich and Don't swap on each", async () => {
		await press(picks('a', 'b'), ['a', 'b'], "Don't enrich");
		expect(put.mock.calls).toEqual(
			['a', 'b'].map((id) => [
				`/stash-boxes/enrichment/folder/${id}/keep-local`,
				{ body: { kept_local: true } }
			])
		);
		put.mockClear();
		reload.mockClear();
		await press(picks('a'), ['a'], "Don't swap");
		expect(put.mock.calls).toEqual([['/swap/keep-out/folder/a', { body: { kept_out: true } }]]);
	});

	it('hides the deepest first and brings the one holding them back first', async () => {
		await press(picks('top', 'a'), ['top', 'a'], 'Hide');
		expect(put.mock.calls).toEqual([
			['/folders/a/vault', { body: { vault: true } }],
			['/folders/top/vault', { body: { vault: true } }]
		]);
		expect(said()).toEqual(['Hid 2 folders. Unlock Hidden to see what you hid.']);

		folders = folders.map((one) => ({ ...one, hidden: true }));
		put.mockClear();
		reload.mockClear();
		await press(picks('top', 'a'), ['top', 'a'], 'Unhide');
		expect(put.mock.calls.map(([path]) => path)).toEqual([
			'/folders/top/vault',
			'/folders/a/vault'
		]);
	});

	it('makes a Photo Set of each folder and each ZIP file', async () => {
		post.mockResolvedValue({ created: [], left: [], receipt: null });
		await press(picks('a'), ['a', 'zip:dunes.zip'], 'Create a Photo Set');
		expect(post).toHaveBeenLastCalledWith('/photo-sets/from-folders', {
			body: { folder_ids: ['a'], zips: [{ folder_id: 'top', name: 'dunes.zip' }] }
		});
		reload.mockClear();
		await press(picks('a', 'b'), ['a', 'b'], 'Create a Photo Set');
		expect(post).toHaveBeenLastCalledWith('/photo-sets/from-folders', {
			body: { folder_ids: ['a', 'b'], zips: [] }
		});
	});
});

describe('a press that opens something', () => {
	const run = (label: string, ids: string[]) =>
		picks(...ids)
			.verbs(ids)
			.find((one) => one.label === label)!.run!(ids);

	it('hands the folders themselves to sharing, less any that has left the screen', () => {
		run('Share', ['a', 'gone', 'b']);
		expect(share.mock.calls.map(([some]) => some.map((one: Folder) => one.id))).toEqual([
			['a', 'b']
		]);
		expect(reload).not.toHaveBeenCalled();
	});

	it("asks a guest's question about the folders by name", () => {
		held.session.isAdmin = false;
		run('Ask for a swap', ['a', 'gone']);
		expect(swapAsk.open).toBe(true);
		expect(swapAsk.asking.things).toEqual([{ kind: 'folder', id: 'a', name: 'a folder' }]);
	});

	it('offers them in a swap, those already in it kept, and takes all of them out again', () => {
		swapMode.toggle({ kind: 'folder', id: 'a', name: 'a folder' });
		expect(swapMode.on).toBe(false);
		run('Offer in a swap', ['a', 'b']);
		expect(swapMode.on).toBe(true);
		expect(swapMode.picks).toEqual([
			{ kind: 'folder', id: 'a', name: 'a folder' },
			{ kind: 'folder', id: 'b', name: 'b folder' }
		]);
		run('Remove from the swap', ['a', 'b']);
		expect(swapMode.picks).toEqual([]);
	});
});
