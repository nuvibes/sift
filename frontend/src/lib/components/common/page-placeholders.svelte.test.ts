/* The placeholders a loading page stands on: one busy region, and pieces that keep still and quiet. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type Component } from 'svelte';

import { justify, GRID_GUTTER } from '$lib/grid/justify';
import CardSkeleton from './CardSkeleton.svelte';
import HeaderSkeleton from './HeaderSkeleton.svelte';
import Loading from './Loading.svelte';
import RowSkeleton from './RowSkeleton.svelte';
import Skeleton from './Skeleton.svelte';
import TileSkeleton from './TileSkeleton.svelte';

const ACROSS = 1200;
let host: HTMLElement;
let drawn: ReturnType<typeof mount> | undefined;

beforeEach(() => {
	vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(ACROSS);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	host.remove();
	vi.restoreAllMocks();
});

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function draw(piece: Component<any>, props: Record<string, unknown> = {}): HTMLElement {
	drawn = mount(piece, { target: host, props });
	flushSync();
	return host;
}

const px = (value: string) => Number.parseFloat(value);

it('declares one busy region, named', () => {
	const children = createRawSnippet(() => ({ render: () => '<i>block</i>' }));
	const region = draw(Loading, { children }).querySelector('[role=status]');
	expect(region?.getAttribute('aria-busy')).toBe('true');
	expect(region?.getAttribute('aria-label')).toBe('Loading');
	expect(region?.classList.contains('page')).toBe(true);
});

it('is busy once on a page whose parts are read apart, and the next takes over when it is done', () => {
	const children = createRawSnippet(() => ({ render: () => '<i>block</i>' }));
	const first = mount(Loading, { target: host, props: { children, scope: 'part', label: 'One' } });
	const second = mount(Loading, { target: host, props: { children, scope: 'part', label: 'Two' } });
	flushSync();
	const busy = () =>
		[...host.querySelectorAll('[aria-busy="true"]')].map((one) => one.getAttribute('aria-label'));
	expect(host.querySelectorAll('.loading')).toHaveLength(2);
	expect(busy()).toEqual(['One']);

	void unmount(first);
	flushSync();
	expect(busy()).toEqual(['Two']);
	void unmount(second);
});

it('draws a setting with the line under its help where the pane says its rows have one', () => {
	const plain = draw(RowSkeleton, { look: 'setting', rows: 2 });
	expect(plain.querySelectorAll('.setting')).toHaveLength(2);
	expect(plain.querySelector('.foot')).toBeNull();
	if (drawn) void unmount(drawn);

	const footed = draw(RowSkeleton, { look: 'setting', rows: 2, foot: true });
	expect(footed.querySelectorAll('.setting.footed .foot')).toHaveLength(2);
});

it('draws a card with what its wall says its cards carry', () => {
	const plain = draw(CardSkeleton, { shape: 'card' });
	expect(plain.querySelectorAll('.card .under')).toHaveLength(1);
	expect(plain.querySelector('.card .press')).toBeNull();
	if (drawn) void unmount(drawn);

	const line = draw(CardSkeleton, { shape: 'card', more: 'line' });
	expect(line.querySelectorAll('.card .under')).toHaveLength(2);
	if (drawn) void unmount(drawn);

	const answers = draw(CardSkeleton, { shape: 'card', more: 'answers' });
	expect(answers.querySelectorAll('.card .link, .card .press')).toHaveLength(2);
	if (drawn) void unmount(drawn);

	const question = draw(CardSkeleton, { shape: 'decision' });
	expect(question.querySelectorAll('.pile.asked .purpose')).toHaveLength(2);
	if (drawn) void unmount(drawn);

	const face = draw(CardSkeleton, { shape: 'face', more: 'line' });
	expect(face.querySelectorAll('.one .said')).toHaveLength(2);
	expect(face.querySelectorAll('.one .said.pressed')).toHaveLength(1);
});

it('fills the box it stands in only when asked', () => {
	expect(draw(Skeleton, { shape: 'block' }).querySelector('.fill')).toBeNull();
	draw(Skeleton, { shape: 'block', fill: true });
	expect(host.querySelector('.stack.fill .bone.block')).not.toBeNull();
});

it('lays tiles edge to edge at the row height, in mixed widths, past the foot', () => {
	const rowHeight = 200;
	const rows = [...draw(TileSkeleton, { rowHeight }).querySelectorAll<HTMLElement>('.row')];
	let down = 0;
	const widths = new Set<number>();
	for (const row of rows) {
		const tiles = [...row.querySelectorAll<HTMLElement>('.tile')].map((one) => px(one.style.width));
		tiles.forEach((one) => widths.add(one));
		const wide = tiles.reduce((sum, one) => sum + one, 0) + GRID_GUTTER * (tiles.length - 1);
		expect(wide).toBe(ACROSS);
		expect(px(row.style.height)).toBeLessThanOrEqual(rowHeight);
		expect(px(row.style.height)).toBeGreaterThan(rowHeight * 0.7);
		down += px(row.style.height) + GRID_GUTTER;
	}
	expect(widths.size).toBeGreaterThan(2);
	expect(down).toBeGreaterThanOrEqual(window.innerHeight);
	expect(justify([], { containerWidth: ACROSS, targetHeight: 1, gutter: 0 })).toEqual([]);
});

it('stands a row on the list its data will use, in the columns it declared', () => {
	const columns = [
		{ id: 'name', width: '1fr' },
		{ id: 'size', width: '8rem', align: 'end' as const }
	];
	draw(RowSkeleton, { rows: 3, columns, cells: { name: 'words', size: 'figure' } });
	const rows = [...host.querySelectorAll('li.line .row')];
	expect(rows).toHaveLength(3);
	expect(rows[0].querySelectorAll('.cell')).toHaveLength(2);
	expect(rows[0].querySelector('.cell.end .figure')).not.toBeNull();
	expect(host.querySelector('[inert][aria-hidden=true]')).not.toBeNull();
});

it('stands a row without columns: what leads, its words, and what ends it', () => {
	draw(RowSkeleton, { rows: 1, lead: 'mark', ends: ['figure', 'press'], lines: 1 });
	expect(host.querySelector('.subject .mark')).not.toBeNull();
	expect(host.querySelector('.under')).toBeNull();
	expect(host.querySelectorAll('.trailing > span')).toHaveLength(2);
});

it('stands a row as a settings pane draws one', () => {
	draw(RowSkeleton, { rows: 2, look: 'setting' });
	expect(host.querySelectorAll('.setting .press')).toHaveLength(2);
	expect(host.querySelector('li')).toBeNull();
});

it('draws a card whole, and a phone row as a row', () => {
	draw(CardSkeleton);
	for (const part of ['.face', '.name', '.under', '.marks'])
		expect(host.querySelector(`.card ${part}`), part).not.toBeNull();
	host.replaceChildren();
	draw(CardSkeleton, { shape: 'row' });
	expect(host.querySelector('.card')).toBeNull();
	expect(host.querySelector('.line .round')).not.toBeNull();
});

it.each([
	['board', 12, 2],
	['faces', 12, 1],
	['face', 1, 0]
])('draws a card of Organize, %s', (shape, stills, purposes) => {
	draw(CardSkeleton, { shape });
	expect(host.querySelectorAll('.still')).toHaveLength(stills);
	expect(host.querySelectorAll('.purpose .bone')).toHaveLength(purposes);
	expect(host.querySelectorAll('.press')).toHaveLength(purposes ? 1 : 0);
});

it.each([
	['whole', 1, 2],
	['small', 1, 1],
	['away', 0, 0],
	['tabs', 0, 0]
])('draws the head %s, over its tabs', (look, pictures, words) => {
	draw(HeaderSkeleton, { look, tabs: 4 });
	expect(host.querySelectorAll('.picture')).toHaveLength(pictures);
	expect(host.querySelectorAll('.said')).toHaveLength(words);
	expect(host.querySelectorAll('.tab')).toHaveLength(4);
});

it('keeps a part exactly as tall as it last stood while it is read again, and no taller', async () => {
	const { default: HeldRoom } = await import('./HeldRoom.svelte');
	const { createRawSnippet } = await import('svelte');
	const children = createRawSnippet(() => ({ render: () => '<p>rows</p>' }));
	localStorage.setItem('sift.room.some.part', `412,${window.innerWidth}`);

	const waiting = draw(HeldRoom, { what: 'some.part', waiting: true, children });
	expect(waiting.querySelector<HTMLElement>('div')?.style.blockSize).toBe('412px');
	if (drawn) void unmount(drawn);

	// Read: as tall as what stands in it.
	const read = draw(HeldRoom, { what: 'some.part', waiting: false, children });
	expect(read.querySelector<HTMLElement>('div')?.style.blockSize).toBe('');
	if (drawn) void unmount(drawn);

	// Nothing kept, or kept at another width: as tall as what stands in it.
	localStorage.setItem('sift.room.some.part', `412,${window.innerWidth + 400}`);
	const stale = draw(HeldRoom, { what: 'some.part', waiting: true, children });
	expect(stale.querySelector<HTMLElement>('div')?.style.blockSize).toBe('');
});
