import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import PresetPill from './PresetPill.svelte';
import type { Preset } from '$lib/theater/presets.svelte';

const KEPT: Preset = {
	id: 'w1',
	name: 'Runway wall',
	layout: 'side_by_side',
	shape: null,
	cells: [
		{
			source: 'people:jane',
			media_kind: 'video_gif',
			ordering: 'shuffle',
			end_behaviour: 'loop_all',
			timer_seconds: null,
			volume: 100,
			sort: null,
			aspect: 'dynamic'
		},
		{
			source: '   ',
			media_kind: 'video_gif',
			ordering: 'shuffle',
			end_behaviour: 'loop_all',
			timer_seconds: null,
			volume: 100,
			sort: null,
			aspect: 'dynamic'
		}
	]
} as unknown as Preset;

let host: HTMLDivElement;
let mounted: Record<string, unknown> | null = null;

function draw(props: Record<string, unknown>) {
	mounted = mount(PresetPill, {
		target: host,
		props: { kept: KEPT, onopen: () => {}, ...props }
	}) as Record<string, unknown>;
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

it('draws the name it was kept under', () => {
	draw({});

	expect(host.textContent).toContain('Runway wall');
});

it('offers only the verbs its caller can honour', () => {
	draw({ onupdate: undefined, onrename: undefined, onremove: undefined });

	expect(host.textContent).not.toContain('Update from the wall on screen');
});

it('opens the wall when the pill itself is pressed', () => {
	const opened = vi.fn();
	draw({ onopen: opened });

	host.querySelector('button')?.click();
	flushSync();

	expect(opened).toHaveBeenCalledWith(KEPT);
});
