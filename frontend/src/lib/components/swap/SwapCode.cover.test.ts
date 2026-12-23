/* The code to compare, who is at the other end, and the two answers to it. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import SwapCode from './SwapCode.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

function draw(props: object) {
	const onanswer = vi.fn();
	drawn = mount(SwapCode, {
		target: document.body,
		props: { code: 'K7M2QX', onanswer, ...props }
	}) as Record<string, unknown>;
	flushSync();
	return onanswer;
}
const lines = () => [...document.querySelectorAll('.device')].map(words);

it('says what is known of the other device, under its name', () => {
	draw({ device: 'ABCD-EFGH', name: 'harbor', known: 'You have swapped with it before.' });

	expect(lines()).toHaveLength(2);
	expect(lines()[0]).toContain('harbor');
	expect(lines()[1]).toBe('You have swapped with it before.');
});

it('says nothing of a device it knows nothing of', () => {
	draw({});

	expect(lines()).toEqual([]);
});

it('gives each answer as it is pressed', () => {
	const onanswer = draw({});
	const press = (label: string) =>
		[...document.querySelectorAll<HTMLButtonElement>('button')]
			.find((one) => words(one) === label)!
			.click();

	press("They don't match");
	press('They match');

	expect(onanswer.mock.calls).toEqual([[false], [true]]);
});
