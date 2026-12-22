/* Open in Explorer: an admin's, in the Sift app only, for one file that is not a locked tile. */

import { afterEach, describe, expect, it, vi } from 'vitest';

const shown = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: shown } }));

import type { VerbPick } from '$lib/components/common/verbs';
import { NOT_SHOWN, showFile } from './show-file';
import { barVerbs, fileVerbs, flatVerbs, menuVerbs, type FileVerbHandlers } from './verbs';

const NOTHING = () => {};
const PICK: VerbPick = {
	kind: 'tag',
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async () => 'landed'
};
const HANDLERS: FileVerbHandlers = {
	tag: PICK,
	collect: PICK,
	assign: PICK,
	site: PICK,
	photoSet: PICK,
	song: PICK,
	favorite: NOTHING,
	rate: NOTHING,
	move: NOTHING,
	rename: NOTHING,
	compress: NOTHING,
	edit: NOTHING,
	share: NOTHING,
	hide: NOTHING,
	save: NOTHING,
	link: NOTHING,
	explorer: NOTHING,
	autoEnrich: NOTHING,
	enrich: NOTHING,
	remove: NOTHING
};
const SAVING = { label: () => 'Save', icon: () => 'download' as const };
const FILE = { media_type: 'video', favorite: false, concealed: false };

function ids(overrides: Partial<Parameters<typeof fileVerbs>[0]> = {}): string[] {
	const all = fileVerbs(
		{
			isAdmin: true,
			canSave: true,
			showingHidden: false,
			count: 1,
			subject: FILE,
			handlers: HANDLERS,
			...overrides
		},
		SAVING
	);
	return flatVerbs(menuVerbs(all)).map((verb) => verb.id);
}

afterEach(() => {
	delete window.sift;
	shown.mockReset();
});

describe('Open in Explorer', () => {
	it('is never offered in an ordinary browser', () => {
		expect(ids()).not.toContain('explorer');
	});

	it('sits beside Copy link and Save in the Sift app, for one file only', () => {
		window.sift = { showFile: vi.fn() };
		const listed = ids();

		expect(listed.slice(listed.indexOf('link'), listed.indexOf('link') + 3)).toEqual([
			'link',
			'explorer',
			'save'
		]);
		const all = fileVerbs(
			{ isAdmin: true, canSave: true, showingHidden: false, count: 3, handlers: HANDLERS },
			SAVING
		);
		expect(barVerbs(all).map((verb) => verb.id)).not.toContain('explorer');
	});

	it('is an admin-s, and never on a locked tile', () => {
		window.sift = { showFile: vi.fn() };

		expect(ids({ isAdmin: false })).not.toContain('explorer');
		expect(ids({ subject: { ...FILE, concealed: true } })).not.toContain('explorer');
		expect(ids({ subject: null, allLocked: true })).not.toContain('explorer');
		expect(ids({ handlers: { ...HANDLERS, explorer: undefined } })).not.toContain('explorer');
	});

	it('sends the id and says why in plain words when it is not shown', async () => {
		const ask = vi.fn().mockResolvedValue('shown');
		window.sift = { showFile: ask };
		await showFile('A1');
		expect(ask).toHaveBeenCalledWith('A1');
		expect(shown).not.toHaveBeenCalled();

		for (const outcome of ['elsewhere', 'missing', 'unavailable', 'a word not known'] as const) {
			ask.mockResolvedValueOnce(outcome);
			await showFile('A1');
		}
		expect(shown.mock.calls.map((call) => call[0])).toEqual([
			"This file isn't on this device, so Explorer can't open its folder",
			NOT_SHOWN.missing,
			NOT_SHOWN.unavailable,
			NOT_SHOWN.unavailable
		]);
	});
});
