/*
 * Every title under Organize wears a glyph: the one a screen names, or its queue's own. A detail
 * screen (a group, a may-be review) names its queue and no glyph, and wears the queue's.
 */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import codepoints from '$lib/generated/icon-codepoints.json';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';

vi.mock('$lib/organize/organize.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	heldBoard: {
		found: {
			queues: [
				{
					name: 'faces',
					title: 'Faces',
					icon: 'face',
					count: 3,
					band: 'decision',
					group: 'faces',
					group_title: 'Faces'
				},
				{
					name: 'known-people',
					title: 'People',
					icon: 'supervised_user_circle',
					count: 40,
					band: 'decision',
					group: 'faces',
					group_title: 'Faces'
				},
				{
					name: 'faces-to-name',
					title: 'Unnamed faces',
					icon: 'face',
					count: 34,
					band: 'record',
					group: 'faces',
					group_title: 'Faces'
				},
				...['duplicates', 'copies'].map((name) => ({
					name,
					title: name,
					icon: 'file_copy',
					count: 2,
					band: 'cleanup',
					group: 'duplicates',
					group_title: 'Duplicates'
				}))
			]
		},
		ensure: async () => {}
	}
}));

import OrganizeHeader from './OrganizeHeader.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	phoneWidth.yes = false;
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

function glyphOf(name: keyof typeof codepoints): string {
	return String.fromCodePoint(parseInt(codepoints[name], 16));
}

function titleGlyph(props: Record<string, unknown>): string | undefined {
	drawn = mount(OrganizeHeader, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	return document.body.querySelector('h1 .icon')?.textContent ?? undefined;
}

it("puts the queue's glyph beside a detail screen's title", () => {
	expect(titleGlyph({ queue: 'faces', here: '3 faces that may be Wren Halloway' })).toBe(
		glyphOf('face')
	);
});

it('keeps the glyph a screen names over its queue', () => {
	expect(titleGlyph({ queue: 'faces', here: 'Recent decisions', icon: 'history' })).toBe(
		glyphOf('history')
	);
});

it("counts what a search found on the lit tab, and the board's count on the others", () => {
	drawn = mount(OrganizeHeader, {
		target: document.body,
		props: { queue: 'known-people', litCount: 2 }
	}) as Record<string, unknown>;
	flushSync();

	const tabs = [...document.body.querySelectorAll('.tab-line a')].map((one) =>
		(one.textContent ?? '').replace(/\s+/g, ' ').trim()
	);
	expect(tabs).toEqual(['Faces3', 'People2', 'Unnamed faces34']);
});

function tabs(queue: string): string[] {
	drawn = mount(OrganizeHeader, { target: document.body, props: { queue } }) as never;
	flushSync();
	return [...document.body.querySelectorAll<HTMLAnchorElement>('.tab-line a')].map(
		(one) => one.getAttribute('href') ?? ''
	);
}

it('offers every tab of the page on a wide window', () => {
	expect(tabs('faces')).toEqual([
		'/organize/faces',
		'/organize/known-people',
		'/organize/faces-to-name'
	]);
});

it('offers no tab on a phone that a phone cannot draw', () => {
	phoneWidth.yes = true;
	expect(tabs('faces')).toEqual(['/organize/faces', '/organize/known-people']);
});

it('keeps the tab of the page somebody opened, whatever draws it', () => {
	phoneWidth.yes = true;
	expect(tabs('faces-to-name')).toContain('/organize/faces-to-name');
});

it('draws no line of tabs on a phone where one is all that is left', () => {
	phoneWidth.yes = true;
	expect(tabs('duplicates')).toEqual([]);
});

/* The board not read yet, as a queue opened by its address finds it. */
async function unreadBoard(): Promise<{ answer: () => Promise<void>; restore: () => void }> {
	const { heldBoard } = await import('$lib/organize/organize.svelte');
	const held = heldBoard as unknown as { found: unknown; ensure: () => Promise<void> };
	const [board, ensure] = [held.found, held.ensure];
	let done: () => void = () => {};
	const asking = new Promise<void>((resolve) => (done = resolve));
	[held.found, held.ensure] = [null, () => asking];
	return {
		answer: async () => {
			held.found = board;
			done();
			await asking;
			await Promise.resolve();
			flushSync();
		},
		restore: () => ([held.found, held.ensure] = [board, ensure])
	};
}

it('keeps the line of its sentence while the board is not read, and no tab line it was never seen with', async () => {
	localStorage.clear();
	const board = await unreadBoard();
	try {
		drawn = mount(OrganizeHeader, { target: document.body, props: { queue: 'faces' } });
		flushSync();
		expect(document.body.querySelector('p.lede .bone')).not.toBeNull();
		expect(document.body.querySelector('.tab-line')).toBeNull();

		await board.answer();
		expect(document.body.querySelector('p.lede .bone')).toBeNull();
	} finally {
		board.restore();
	}
});

it('keeps the room its tabs and its sentence took when this browser last read the board', async () => {
	localStorage.clear();
	drawn = mount(OrganizeHeader, { target: document.body, props: { queue: 'faces' } });
	flushSync();
	// Two numbers of pixels and nothing else: how tall its tabs and its sentence stood.
	expect(localStorage.getItem('sift.room.organize.head.faces')).toMatch(/^\d+,\d+,\d+$/);
	void unmount(drawn);
	localStorage.setItem('sift.room.organize.head.faces', `88,61,${window.innerWidth}`);

	const board = await unreadBoard();
	try {
		drawn = mount(OrganizeHeader, { target: document.body, props: { queue: 'faces' } });
		flushSync();
		// Its room, and no tab of the last visit drawn from the hint.
		expect(document.body.querySelector('.tab-line .strip')).not.toBeNull();
		expect(document.body.querySelector<HTMLElement>('.tab-line')?.style.minBlockSize).toBe('88px');
		expect(document.body.querySelector<HTMLElement>('p.lede')?.style.minBlockSize).toBe('61px');
		expect(document.body.querySelector('[role="tablist"]')).toBeNull();
		expect(document.body.textContent).not.toContain('People');

		await board.answer();
		expect(document.body.querySelector('.tab-line .strip')).toBeNull();
	} finally {
		board.restore();
	}
});

it('holds one line and no tab line for a hint that is no pair of numbers', async () => {
	localStorage.clear();
	localStorage.setItem('sift.room.organize.head.faces', 'yes');
	const board = await unreadBoard();
	try {
		drawn = mount(OrganizeHeader, { target: document.body, props: { queue: 'faces' } });
		flushSync();
		expect(document.body.querySelector('.tab-line')).toBeNull();
		expect(document.body.querySelector<HTMLElement>('p.lede')?.style.minBlockSize).toBe('');
	} finally {
		board.restore();
	}
});

it('does not use a hint taken at another width', async () => {
	localStorage.clear();
	localStorage.setItem('sift.room.organize.head.faces', `88,61,${window.innerWidth + 400}`);
	const board = await unreadBoard();
	try {
		drawn = mount(OrganizeHeader, { target: document.body, props: { queue: 'faces' } });
		flushSync();
		expect(document.body.querySelector('.tab-line')).toBeNull();
		expect(document.body.querySelector<HTMLElement>('p.lede')?.style.minBlockSize).toBe('');
	} finally {
		board.restore();
	}
});
