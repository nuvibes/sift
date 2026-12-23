// SPDX-License-Identifier: AGPL-3.0-or-later
/* The caption buttons painted in the page's own colours, where there is a window to paint. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { dressTitleBar } from './titlebar.svelte';

const root = document.documentElement;
/** A color as the window takes it, from its channels. */
const hex = (...channels: number[]) =>
	'#' + channels.map((one) => one.toString(16).padStart(2, '0')).join('');
const SURFACE = hex(30, 32, 36);
const INK = hex(250, 250, 250);
const paint = vi.fn(async () => true);

beforeEach(() => {
	paint.mockClear();
	root.style.setProperty('--sift-surface-1', 'rgb(30, 32, 36)');
	root.style.setProperty('--sift-ink', INK);
});

afterEach(() => {
	delete window.sift;
	root.removeAttribute('style');
});

it('hands the window the surface and the ink of the page, both as hex', async () => {
	window.sift = { setTitleBar: paint };
	expect(await dressTitleBar()).toBe(true);
	expect(paint).toHaveBeenCalledWith({ color: SURFACE, symbolColor: INK });
});

it('paints nothing where either colour cannot be read', async () => {
	window.sift = { setTitleBar: paint };
	root.style.setProperty('--sift-ink', 'rgba(250, 250, 250, 0.5)');
	expect(await dressTitleBar()).toBe(false);
	root.style.setProperty('--sift-ink', INK);
	root.style.removeProperty('--sift-surface-1');
	expect(await dressTitleBar()).toBe(false);
	expect(paint).not.toHaveBeenCalled();
});

it('paints nothing in a browser', async () => {
	expect(await dressTitleBar()).toBe(false);
});
