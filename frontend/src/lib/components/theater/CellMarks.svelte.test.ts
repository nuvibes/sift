/* A cell's number and edge: the number shows while the cell is pointed at or aimed at, and for a
   moment on every cell after a number key; the edge is drawn for each reason a cell is about to be
   acted on. */
import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import CellMarks from './CellMarks.svelte';

let host: HTMLElement | undefined;
let running: Record<string, unknown> | undefined;

const AT_REST = {
	number: 3,
	numbered: true,
	quiet: false,
	marked: false,
	chosen: false,
	aimed: false,
	hovered: false,
	told: null as number | null,
	flashing: null as number | null,
	onflashed: () => {},
	waits: false,
	echo: null as null
};

function draw(props: Partial<typeof AT_REST> = {}): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	running = mount(CellMarks, { target: host, props: { ...AT_REST, ...props } });
	flushSync();
	return host;
}

afterEach(() => {
	if (running) void unmount(running);
	running = undefined;
	host?.remove();
});

describe("a cell's number", () => {
	it('is hidden on a cell nobody points at', () => {
		const at = draw().querySelector('.at');
		expect(at?.classList.contains('shown')).toBe(false);
	});

	it('shows while the cell is pointed at, and while a control aims at it', () => {
		expect(draw({ hovered: true }).querySelector('.at')?.classList.contains('shown')).toBe(true);
		if (running) void unmount(running);
		host?.remove();
		expect(draw({ aimed: true }).querySelector('.at')?.classList.contains('shown')).toBe(true);
	});

	it('is said for a moment on every cell when a number key chose one', () => {
		expect(draw({ told: 4 }).querySelector('.at.told')?.textContent?.trim()).toBe('3');
	});

	it('is not drawn in the corner panel, which no keyboard reaches', () => {
		expect(draw({ numbered: false, hovered: true }).querySelector('.at')).toBeNull();
	});

	it('moves beside the sound square while the square is up, pointed at or said by a key', () => {
		const lit = draw({ marked: true, hovered: true, told: 4 });
		expect(lit.querySelector('.at.shown')?.classList.contains('beside')).toBe(true);
		expect(lit.querySelector('.at.told')?.classList.contains('beside')).toBe(true);
		if (running) void unmount(running);
		host?.remove();
		const unlit = draw({ hovered: true, told: 4 });
		expect(unlit.querySelector('.at.shown')?.classList.contains('beside')).toBe(false);
		expect(unlit.querySelector('.at.told')?.classList.contains('beside')).toBe(false);
	});
});

describe("a cell's edge", () => {
	const edge = (from: HTMLElement) => from.querySelector('.edge [data-target-edge]');

	it('is drawn for a pointed-at cell, lit by the hover layer', () => {
		const drawn = draw({ hovered: true });
		expect(edge(drawn)).not.toBeNull();
		expect(drawn.querySelector('.lit')).not.toBeNull();
	});

	it('is washed while a control aims at the cell', () => {
		expect(edge(draw({ aimed: true }))?.classList.contains('wash')).toBe(true);
	});

	it('is drawn for the chosen cell while the chrome is up, and not for a cell at rest', () => {
		expect(edge(draw({ chosen: true }))).not.toBeNull();
		if (running) void unmount(running);
		host?.remove();
		expect(edge(draw())).toBeNull();
	});
});
