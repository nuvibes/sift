/* A detail page on its way draws the shape of what its address asks for. */

import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const at = vi.hoisted(() => ({ url: new URL('http://localhost/people/1') }));

vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		get url() {
			return at.url;
		}
	}
}));

import DetailLoading from './DetailLoading.svelte';

let host: HTMLDivElement;
let drawn: Record<string, unknown> | null = null;

function draw(address: string): HTMLDivElement {
	at.url = new URL(address);
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(DetailLoading, { target: host, props: { kind: 'person', icon: 'person' } });
	flushSync();
	return host;
}

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host.remove();
});

it('draws a wall of tiles for the files, with the pager a wall stands on', () => {
	const shown = draw('http://localhost/people/1');
	expect(shown.querySelector('.tiles')).not.toBeNull();
	expect(shown.querySelector('.bone.mark')).toBeNull();
});

it('draws a list for History opened by its address, since no wall comes', () => {
	const shown = draw('http://localhost/people/1?show=history');
	expect(shown.querySelector('.tiles')).toBeNull();
	expect(shown.querySelectorAll('.bone.mark').length).toBeGreaterThan(0);
	expect(shown.querySelectorAll('[aria-busy="true"]')).toHaveLength(1);
});
