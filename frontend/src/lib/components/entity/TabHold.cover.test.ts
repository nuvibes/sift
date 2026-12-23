/* The wall being left stays until the new one has finished coming in, and never waits on a
 * spinner, which has no end. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import TabHoldHarness from './TabHoldHarness.svelte';

let drawn: Record<string, unknown> | null = null;
let moving: { effect: object; finished: Promise<unknown> }[] = [];
const arrivals = new Map<string, () => void>();

const animation = (endTime: number, finished: Promise<unknown>) => ({
	effect: { getComputedTiming: () => ({ endTime }) },
	finished
});

beforeEach(() => {
	vi.stubGlobal('requestAnimationFrame', (then: () => void) => {
		then();
		return 0;
	});
	Object.defineProperty(Element.prototype, 'getAnimations', {
		configurable: true,
		value: () => moving
	});
});
afterEach(() => {
	if (drawn) void unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
	moving = [];
	arrivals.clear();
	Reflect.deleteProperty(Element.prototype, 'getAnimations');
	vi.unstubAllGlobals();
});

const walls = () =>
	[...document.querySelectorAll('.layer .wall')].map((wall) => wall.getAttribute('data-tab'));

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

/** The people wall chosen and answered, over the files wall. */
async function turn() {
	const props = reactiveProps({
		tab: 'files',
		onwall: (tab: string, arrived: () => void) => void arrivals.set(tab, arrived)
	});
	drawn = mount(TabHoldHarness, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	arrivals.get('files')!();
	props.tab = 'people';
	flushSync();
	arrivals.get('people')!();
	await settle();
}

it('goes once the entrance has finished', async () => {
	let finish!: () => void;
	moving = [animation(200, new Promise<void>((done) => (finish = done)))];
	await turn();
	expect(walls()).toEqual(['files', 'people']);

	finish();
	await settle();
	expect(walls()).toEqual(['people']);
});

it('goes when the entrance is cut short, and beside a spinner that never ends', async () => {
	moving = [
		animation(200, Promise.reject(new Error('canceled'))),
		animation(Infinity, new Promise(() => {}))
	];

	await turn();

	expect(walls()).toEqual(['people']);
});
