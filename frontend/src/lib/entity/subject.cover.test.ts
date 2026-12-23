// SPDX-License-Identifier: AGPL-3.0-or-later
/* One reading about a subject, kept on screen while it is read again. */
import { flushSync, mount, unmount, type Component } from 'svelte';
import { afterEach, expect, it } from 'vitest';
import { reactiveProps } from '$lib/design/testing.svelte';
import { readingAbout } from './subject.svelte';

let shown: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (shown) void unmount(shown);
	shown = null;
});

/** A reading on screen, with each ask left for the test to answer. */
function reading() {
	const props = reactiveProps({ id: 'wren' });
	const asks: { id: string; answer: (n: number) => void; fail: () => void }[] = [];
	let read: { readonly value: number } = { value: -1 };
	const screen = () => {
		read = readingAbout(
			() => props.id,
			(id) => new Promise<number>((answer, fail) => asks.push({ id, answer, fail })),
			0
		);
	};
	shown = mount(screen as unknown as Component, { target: document.body });
	flushSync();
	return { props, asks, value: () => read.value };
}

const settled = () => new Promise<void>((done) => queueMicrotask(() => queueMicrotask(done)));

it('starts at nothing and shows the answer about the subject on screen', async () => {
	const { asks, value } = reading();
	expect(asks.map((one) => one.id)).toEqual(['wren']);
	expect(value()).toBe(0);
	asks[0].answer(12);
	await settled();
	expect(value()).toBe(12);
});

it('drops the last number for a new subject, and an answer that comes late for the old one', async () => {
	const { props, asks, value } = reading();
	asks[0].answer(12);
	await settled();
	props.id = 'heron';
	flushSync();
	expect(value()).toBe(0);
	props.id = 'robin';
	flushSync();
	asks[2].answer(3);
	asks[1].answer(40);
	await settled();
	expect(value()).toBe(3);
});

it('stays at nothing when the answer never comes', async () => {
	const { asks, value } = reading();
	asks[0].fail();
	await settled();
	expect(value()).toBe(0);
});
