/* Back closes the newest open layer and nothing under it, at a phone's width, where the browser
 * says so; anywhere else it stays the page's. */
import { flushSync, tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { closesOnBack } from './close-on-back.svelte';
import { hasCloseWatcher, pressBack, watching } from './close-watcher.fixtures';

let stops: (() => void)[] = [];

/** A layer drawn by a component of its own, open or shut by `state.open`. */
function layer(open: boolean, close?: (state: { open: boolean }) => void) {
	const state = $state({ open });
	const closed = vi.fn(() => (close ? close(state) : void (state.open = false)));
	stops.push(
		$effect.root(() => {
			closesOnBack({ open: () => state.open, close: closed });
		})
	);
	flushSync();
	return { state, closed };
}

beforeEach(() => {
	phoneWidth.yes = true;
	hasCloseWatcher();
});

afterEach(() => {
	for (const stop of stops) stop();
	stops = [];
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
});

describe('Back at a phone width', () => {
	it("closes the newest layer, then the one under it, then is the page's", async () => {
		const menu = layer(true);
		const question = layer(true);

		expect(pressBack()).toBe(true);
		await tick();
		expect(question.state.open).toBe(false);
		expect(menu.closed).not.toHaveBeenCalled();

		expect(pressBack()).toBe(true);
		await tick();
		expect(menu.state.open).toBe(false);
		expect(pressBack()).toBe(false);
	});

	it('goes by which opened last, not by which was drawn last', async () => {
		const first = layer(false);
		const second = layer(true);
		first.state.open = true;
		flushSync();

		pressBack();
		await tick();
		expect(first.state.open).toBe(false);
		expect(second.state.open).toBe(true);
	});

	it('asks a layer that stepped back inside itself again', async () => {
		const steps = layer(true, () => {});
		pressBack();
		await tick();
		pressBack();
		expect(steps.closed).toHaveBeenCalledTimes(2);
	});

	it("is the page's again once a layer closed by itself or was taken away", () => {
		const one = layer(true);
		layer(true);
		expect(watching()).toBe(1);
		one.state.open = false;
		flushSync();
		expect(watching(), 'the layer still open lost its Back').toBe(1);
		stops.pop()!();
		expect(watching()).toBe(0);
	});
});

describe('everywhere else', () => {
	it('is not heard on a wide window', () => {
		phoneWidth.yes = false;
		layer(true);
		expect(watching()).toBe(0);
	});

	it('is let go of when the window grows wide', () => {
		layer(true);
		phoneWidth.yes = false;
		flushSync();
		expect(watching()).toBe(0);
	});

	it('does nothing where the browser has no CloseWatcher', () => {
		vi.unstubAllGlobals();
		const { state } = layer(true);
		state.open = false;
		expect(() => flushSync()).not.toThrow();
		expect(watching()).toBe(0);
	});
});
