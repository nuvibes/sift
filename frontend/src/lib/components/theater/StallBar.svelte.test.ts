/*
 * The wall's one bar, at the sizes and in the states a wall actually reaches: four cells, a cell
 * with nothing playing, and the wall changing shape while the bar is up.
 *
 * A cell's number is on the cell (`CellMarks`), so the bar holds All alone.
 *
 * Not here, because jsdom cannot answer it: the bar's height, which is layout, measured in a
 * browser.
 */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) }
}));

import StallBar from './StallBar.svelte';
import { Wall } from '$lib/theater/wall.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function draw(wall: Wall) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(StallBar, {
		target: host,
		props: { wall, up: true }
	}) as Record<string, unknown>;
	flushSync();
	return wall;
}

/** The presses that say which cell the bar controls, in the order they are drawn. */
function pickers(): string[] {
	return [
		...host.querySelectorAll('[role="group"][aria-label="Which cell to control"] button')
	].map((one) => one.getAttribute('aria-label') ?? '');
}

beforeEach(() => {
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
	vi.restoreAllMocks();
});

it('holds only All, however many cells the wall has', () => {
	const wall = new Wall();
	wall.setLayout('grid');
	draw(wall);

	expect(wall.cells, 'four is the wall').toHaveLength(4);
	expect(pickers(), 'a number came back to the bar').toEqual(['Controls for all cells']);
});

it('is drawn for a cell with nothing playing at all', () => {
	/* A wall opens with every cell empty and the bar comes up with it. It draws one cell's clock and
	   one cell's transport, and neither exists yet, so this is the state the bar is in first. */
	const wall = new Wall();
	wall.setLayout('single');
	draw(wall);

	expect(wall.cells[0].playing, 'the fixture was not the empty case after all').toBeNull();
	expect(
		host.querySelector('.stage-bar'),
		'the bar drew nothing over an empty wall'
	).not.toBeNull();
	expect(pickers()).toEqual(['Controls for all cells']);
});

it('is not drawn at all while there is no wall to control', () => {
	// The positive control for the two above: a bar that always drew would satisfy every one.
	const wall = new Wall();
	wall.setLayout('single');
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(StallBar, {
		target: host,
		props: { wall, up: false }
	}) as Record<string, unknown>;
	flushSync();

	expect(host.querySelector('.stage-bar')).toBeNull();
});

it('sends the bar to every cell on All, and back to the chosen cell when pressed again', () => {
	const wall = new Wall();
	wall.setLayout('grid');
	wall.focus(2);
	draw(wall);
	const all = () =>
		host.querySelector<HTMLButtonElement>('button[aria-label="Controls for all cells"]');

	all()?.click();
	flushSync();
	expect(wall.everyCell).toBe(true);

	all()?.click();
	flushSync();
	expect(wall.everyCell).toBe(false);
	expect(wall.focused, 'All let go onto another cell than the chosen one').toBe(2);
});

it('marks the wall beside All while a phone drives it, and only then', async () => {
	const { screenOffer } = await import('$lib/remote/offer.svelte');
	draw(new Wall());
	const mark = () => host.querySelector('.picker .controlled [aria-label]');
	expect(mark(), 'nobody is driving it').toBeNull();

	screenOffer.controlledSurface = 'theater';
	screenOffer.controlledBy = ['Safari on an iPhone or iPad'];
	flushSync();
	expect(mark()?.getAttribute('aria-label')).toBe(
		'Remote controlled from Safari on an iPhone or iPad'
	);

	/* A phone driving a player in this tab is not driving the wall. */
	screenOffer.controlledSurface = 'player';
	flushSync();
	expect(mark(), 'the phone is on a player').toBeNull();

	screenOffer.controlledSurface = 'theater';
	screenOffer.controlledBy = [];
	flushSync();
	expect(mark(), 'the phone let go').toBeNull();
	screenOffer.controlledSurface = null;
});
