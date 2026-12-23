/* A picture that cannot be drawn: a glyph in its place, never an empty square. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';
import Thumb from './Thumb.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

function draw(props: Partial<ComponentProps<typeof Thumb>> = {}) {
	drawn = mount(Thumb, {
		target: document.body,
		props: { kind: 'asset', id: 'a1', ...props }
	}) as Record<string, unknown>;
	flushSync();
}

const picture = () => document.querySelector('img');
const glyph = () => document.querySelector('.stand-in');

function lose() {
	picture()!.dispatchEvent(new Event('error'));
	flushSync();
}

it('is the glyph it was given, and no picture is asked for', () => {
	draw({ standIn: 'article' });

	expect(glyph()).not.toBeNull();
	expect(picture()).toBeNull();
});

it('gives a small picture that failed a glyph, still inside its link where it has one', () => {
	draw();
	expect(glyph()).toBeNull();
	lose();
	expect(glyph()).not.toBeNull();
	expect(picture()).toBeNull();

	void unmount(drawn!);
	draw({ href: '/asset/a1' });
	lose();
	expect(document.querySelector('a[href="/asset/a1"] .stand-in')).not.toBeNull();
	expect(picture()).toBeNull();
});

it('leaves a failed picture to the caller who asked to be told', () => {
	const onmissing = vi.fn();
	draw({ onmissing });

	lose();

	expect(onmissing).toHaveBeenCalledTimes(1);
	expect(glyph()).toBeNull();
});
