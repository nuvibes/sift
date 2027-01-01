import { afterEach, beforeEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import LayoutGlyph from './LayoutGlyph.svelte';
import { layout, template } from '$lib/theater/layouts';

let host: HTMLDivElement;
let mounted: Record<string, unknown> | null = null;

function draw(id: string) {
	mounted = mount(LayoutGlyph, { target: host, props: { shape: layout(id) } }) as Record<
		string,
		unknown
	>;
	flushSync();
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host.remove();
});

it('draws one block per place in the shape', () => {
	draw('grid');

	expect(host.querySelectorAll('.block')).toHaveLength(4);
});

it('is laid out by the same template the wall uses, not a second table of pictures', () => {
	draw('side_by_side_by_side');

	const glyph = host.querySelector('.glyph') as HTMLElement;
	expect(glyph.style.getPropertyValue('--shape')).toBe(
		template(layout('side_by_side_by_side').shape)
	);
});

it('sets the shape through the CSSOM rather than as a style attribute', () => {
	draw('grid');

	const glyph = host.querySelector('.glyph') as HTMLElement;
	expect(glyph.style.getPropertyValue('--shape')).not.toBe('');
});

it('is hidden from a screen reader, because it is a picture of what the words beside it say', () => {
	draw('grid');

	expect(host.firstElementChild?.getAttribute('aria-hidden')).toBe('true');
});
