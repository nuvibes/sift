/* A shape chosen for a crop, and the four turns asked for. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import type { Facing } from '$lib/edit/geometry';
import PicturePanel from './PicturePanel.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

function draw() {
	const props = reactiveProps({
		src: '/reed.jpg',
		frame: { width: 1000, height: 500 },
		facing: { quarters: 0, mirrored: false } as Facing,
		box: { left: 0, top: 0, width: 400, height: 100 },
		onturn: vi.fn()
	});
	drawn = mount(PicturePanel, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	return props;
}

function shape(label: string) {
	const button = [
		...document.querySelectorAll<HTMLButtonElement>('[aria-label="Crop shape"] button')
	].find((one) => words(one) === label)!;
	button.click();
	flushSync();
	return button.getAttribute('aria-pressed');
}

it('draws the largest rectangle of the shape chosen, in the middle of the picture', () => {
	const props = draw();

	expect(shape('Square')).toBe('true');
	expect(props.box).toEqual({ left: 250, top: 0, width: 500, height: 500 });
	shape('16:9');
	expect(props.box).toMatchObject({ width: 889, height: 500 });
});

it('keeps the rectangle as it is when it is let go of its shape', () => {
	const props = draw();
	shape('Square');

	expect(shape('Free')).toBe('true');

	expect(props.box).toEqual({ left: 250, top: 0, width: 500, height: 500 });
});

it('asks for each turn by its own press', () => {
	const props = draw();

	for (const label of ['Turn left', 'Turn right', 'Mirror across', 'Mirror down']) {
		document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!.click();
	}

	expect(props.onturn.mock.calls).toEqual([['left'], ['right'], ['across'], ['down']]);
});
