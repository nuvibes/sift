// SPDX-License-Identifier: AGPL-3.0-or-later
/* One file taken back from a username, what is said when the server refuses, and the pile read
   again after a decision made elsewhere. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ filings: vi.fn(), takeBack: vi.fn(), undo: vi.fn() }));
vi.mock('$lib/search/suggestions.svelte', async (real) => ({
	...(await real<typeof import('$lib/search/suggestions.svelte')>()),
	filingsFromFilenames: mocks.filings,
	takeBackUsername: mocks.takeBack
}));
vi.mock('$lib/organize/organize.svelte', async (real) => ({
	...(await real<typeof import('$lib/organize/organize.svelte')>()),
	undo: mocks.undo
}));

import { words } from '$lib/design/testing.svelte';
import { answered } from '$lib/organize/organize.svelte';
import type { FiledFromName, FilenameGroup } from '$lib/search/suggestions.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import FilenamesPanel from './FilenamesPanel.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function file(at: number, more: Partial<FiledFromName> = {}): FiledFromName {
	return {
		asset_id: `asset-${at}`,
		filename: `quillmoss_${at}.mp4`,
		decision_id: `decision-${at}`,
		art: null,
		...more
	} as FiledFromName;
}

function group(shown: FiledFromName[], more: Partial<FilenameGroup> = {}): FilenameGroup {
	return {
		username_id: 'u1',
		username: 'quillmoss',
		site: 'SomeSite',
		person_id: null,
		files: shown.length,
		shown,
		...more
	} as FilenameGroup;
}

const pile = (...groups: FilenameGroup[]) => ({ groups, total: groups.length, offset: 0 });

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function draw(): Promise<void> {
	drawn = mount(FilenamesPanel, { target: host }) as Record<string, unknown>;
	flushSync();
	await settle();
}

const undoOf = (at: number) =>
	host.querySelector<HTMLButtonElement>(
		`[aria-label="Undo adding quillmoss_${at}.mp4 to quillmoss on SomeSite"]`
	);

async function unfold(): Promise<void> {
	host.querySelector<HTMLElement>('.disclose button[aria-expanded]')!.click();
	await settle();
}

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
	mocks.filings.mockResolvedValue(pile(group([file(0), file(1)])));
	mocks.undo.mockResolvedValue({ undone: true });
	vi.spyOn(toasts, 'show').mockImplementation(() => 0);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	for (const mock of Object.values(mocks)) mock.mockReset();
	vi.restoreAllMocks();
});

describe('the Undo of one file', () => {
	it('takes back that file alone, names the username it left, and reads the pile again', async () => {
		await draw();
		await unfold();
		mocks.filings.mockResolvedValue(pile(group([file(0)])));
		undoOf(1)!.click();
		await settle();
		expect(mocks.undo).toHaveBeenCalledExactlyOnceWith('decision-1');
		expect(mocks.takeBack).not.toHaveBeenCalled();
		expect(toasts.show).toHaveBeenCalledExactlyOnceWith([
			'Removed from ',
			{ text: 'quillmoss on SomeSite', kind: 'username', id: 'u1', href: '/browse?username=u1' }
		]);
		expect(mocks.filings).toHaveBeenCalledTimes(2);
		expect([...host.querySelectorAll('a.file')].map(words)).toEqual(['quillmoss_0.mp4']);
	});

	it('links the username to its person where one is known', async () => {
		mocks.filings.mockResolvedValue(pile(group([file(0)], { person_id: 'p9' })));
		await draw();
		await unfold();
		undoOf(0)!.click();
		await settle();
		expect(toasts.show).toHaveBeenCalledWith([
			'Removed from ',
			expect.objectContaining({ href: '/people/p9' })
		]);
	});

	it('says when it could not be done, keeps the file, and can be pressed again', async () => {
		mocks.undo.mockRejectedValue(new Error('down'));
		await draw();
		await unfold();
		undoOf(0)!.click();
		await settle();
		expect(toasts.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't undo that change", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(mocks.filings).toHaveBeenCalledTimes(1);
		undoOf(0)!.click();
		await settle();
		expect(mocks.undo).toHaveBeenCalledTimes(2);
	});

	it('is not offered where there is no decision to take back', async () => {
		mocks.filings.mockResolvedValue(pile(group([file(0, { decision_id: null }), file(1)])));
		await draw();
		await unfold();
		expect(undoOf(0)).toBeNull();
		expect(undoOf(1)).not.toBeNull();
	});
});

it('says when a whole username could not be taken back', async () => {
	mocks.takeBack.mockRejectedValue(new Error('down'));
	await draw();
	host
		.querySelector('.split .trail button')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await settle();
	[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
		.find((one) => words(one) === 'No, remove from this username')!
		.click();
	await settle();
	expect(mocks.takeBack).toHaveBeenCalledExactlyOnceWith('u1');
	expect(toasts.show).toHaveBeenCalledExactlyOnceWith(
		"Sift couldn't remove those files from the username",
		{ tone: 'error', failure: expect.anything() }
	);
	expect(words(host.querySelector('.username'))).toBe('quillmoss on SomeSite');
});

it('says the pile could not be loaded, not that it is empty', async () => {
	mocks.filings.mockRejectedValue(new Error('down'));
	await draw();
	expect(words(host)).toContain(
		"Sift couldn't load files enriched from filenames. Reload the page to try again."
	);
	expect(words(host)).not.toContain('No files enriched from filenames');
});

it('says what fills the pile while nothing is in it', async () => {
	mocks.filings.mockResolvedValue(pile());
	await draw();
	expect(words(host)).toContain('No files enriched from filenames');
	expect(words(host)).toContain(
		"When a filename contains a Site's username, post or ID, Sift assigns the file to that username and lists it here"
	);
});

it('reads the pile again after a decision made elsewhere', async () => {
	await draw();
	mocks.filings.mockResolvedValue(pile());
	answered.changed();
	await settle();
	expect(mocks.filings).toHaveBeenCalledTimes(2);
	expect(words(host)).toContain('No files enriched from filenames');
});

it('leaves a still that cannot be drawn out of the opened stills, its file still listed', async () => {
	await draw();
	await unfold();
	const stills = () => host.querySelectorAll('.stills img');
	expect(stills()).toHaveLength(2);
	stills()[0].dispatchEvent(new Event('error'));
	flushSync();
	expect(stills()).toHaveLength(1);
	expect(host.querySelectorAll('a.file')).toHaveLength(2);
});
