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

it('keeps the room of its tabs and sentence while the board is not read, and gives it up after', async () => {
	const { heldBoard } = await import('$lib/organize/organize.svelte');
	const board = heldBoard.found;
	let answer: () => void = () => {};
	const asking = new Promise<void>((done) => (answer = done));
	const held = heldBoard as unknown as { found: unknown; ensure: () => Promise<void> };
	const ensure = held.ensure;
	[held.found, held.ensure] = [null, () => asking];
	try {
		drawn = mount(OrganizeHeader, { target: document.body, props: { queue: 'faces' } });
		flushSync();
		expect(document.body.querySelector('.tab-line .strip')).not.toBeNull();
		expect(document.body.querySelector('[role="tablist"], nav')).toBeNull();

		answer();
		await asking;
		await Promise.resolve();
		flushSync();
		expect(document.body.querySelector('.tab-line .strip')).toBeNull();
	} finally {
		[held.found, held.ensure] = [board, ensure];
	}
});
