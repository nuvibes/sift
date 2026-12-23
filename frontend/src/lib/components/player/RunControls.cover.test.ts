/* What happens at the end of a file and the order of the run: pressed, or saying why not. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import RunControls from './RunControls.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const rest = (on: Element) =>
	on.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
const tip = () => words(document.querySelector('[role="tooltip"]'));

function draw(why?: string) {
	const repeat = { mode: 'loop_all' as const, onpress: vi.fn() };
	const shuffle = { on: true, onpress: vi.fn(), why };
	drawn = mount(RunControls, {
		target: document.body,
		props: { repeat, shuffle, keyboard: 'player' }
	}) as Record<string, unknown>;
	flushSync();
	const [, second] = document.querySelectorAll('button');
	return { shuffle, press: second };
}

it('turns shuffle over, and shows its key', async () => {
	const { shuffle, press } = draw();
	expect(press.getAttribute('aria-pressed')).toBe('true');

	press.click();
	expect(shuffle.onpress).toHaveBeenCalledOnce();

	rest(press);
	await vi.waitFor(() => {
		flushSync();
		expect(tip()).toBe('ShuffleS');
	});
});

it('says why shuffle cannot be pressed, with no key', async () => {
	const { press } = draw('Only one file');
	expect(press.disabled).toBe(true);

	rest(press);
	await vi.waitFor(() => {
		flushSync();
		expect(tip()).toBe('ShuffleOnly one file.');
	});
});
