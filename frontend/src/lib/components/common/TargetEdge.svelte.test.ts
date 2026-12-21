/* The moving dashed edge: it walks while somebody can see it, and stands still under reduced motion
   and in a hidden tab. What moves, and that it never repaints the picture, is the stylesheet's,
   read off the source since jsdom paints nothing. */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import TargetEdge from './TargetEdge.svelte';
import { motion } from '$lib/shell/motion.svelte';

let host: HTMLElement | undefined;
let running: Record<string, unknown> | undefined;

function draw(props: Record<string, unknown> = {}): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	running = mount(TargetEdge, { target: host, props });
	flushSync();
	const edge = host.querySelector<HTMLElement>('[data-target-edge]');
	if (!edge) throw new Error('no edge was drawn');
	return edge;
}

function hide(hidden: boolean): void {
	vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(hidden ? 'hidden' : 'visible');
	document.dispatchEvent(new Event('visibilitychange'));
	flushSync();
}

afterEach(() => {
	if (running) void unmount(running);
	running = undefined;
	host?.remove();
	motion.preference = 'full';
	vi.restoreAllMocks();
	document.dispatchEvent(new Event('visibilitychange'));
});

describe('the edge on whatever is about to be acted on', () => {
	it('walks while it can be seen', () => {
		expect(draw().classList.contains('moving')).toBe(true);
	});

	it('stands still under reduced motion', () => {
		motion.preference = 'reduce';
		expect(draw().classList.contains('moving')).toBe(false);
	});

	it('stops while the tab is hidden, and walks again when it comes back', () => {
		const edge = draw();
		hide(true);
		expect(edge.classList.contains('moving'), 'a hidden tab kept the edge walking').toBe(false);
		hide(false);
		expect(edge.classList.contains('moving')).toBe(true);
	});

	it('takes no pointer, and is washed only when asked', () => {
		expect(draw().classList.contains('wash')).toBe(false);
		if (running) void unmount(running);
		host?.remove();
		expect(draw({ wash: true }).classList.contains('wash')).toBe(true);
	});

	it('moves the dashes of its own layer on one slow token, never a border', () => {
		const here = dirname(fileURLToPath(import.meta.url));
		const source = readFileSync(join(here, 'TargetEdge.svelte'), 'utf8');
		const css = readFileSync(join(here, '..', '..', '..', 'app.css'), 'utf8');
		expect(source).toContain('animation: march var(--dur-march) linear infinite;');
		expect(source).toContain('will-change: transform;');
		expect(source).toContain('pointer-events: none;');
		expect(css).toMatch(/--dur-march: \d{4,}ms;/);
		expect(css).toContain('stroke-dashoffset: calc(-1 * var(--march-dash));');
		// The line turns the corner of the thing it edges, which straight strips cannot.
		expect(source).toContain('rx: max(0px, calc(var(--edge-radius) - var(--focus-width) / 2));');
	});
});
