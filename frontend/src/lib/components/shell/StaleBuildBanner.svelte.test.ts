import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';

import { build } from '$lib/shell/build.svelte';

import StaleBuildBanner from './StaleBuildBanner.svelte';

let host: HTMLElement;

beforeEach(() => {
	build.stale = false;
});

afterEach(() => {
	host?.remove();
	build.stale = false;
	vi.restoreAllMocks();
});

function draw(): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	mount(StaleBuildBanner, { target: host });
	flushSync();
	return host;
}

describe('a window running a version the server no longer serves', () => {
	it('says nothing at all while the window is current', () => {
		draw();

		expect(host.textContent?.trim(), 'a current window was told to reload').toBe('');
	});

	it('says what happened and offers the one thing left to do', () => {
		build.stale = true;
		draw();

		expect(host.textContent).toContain('Sift was updated');
		expect(host.querySelector('button')?.textContent?.trim()).toContain('Refresh');
	});

	it('reloads through the store rather than touching the window itself', () => {
		const reload = vi.spyOn(build, 'reload').mockImplementation(() => {});
		build.stale = true;
		draw();

		host.querySelector('button')?.click();

		expect(reload).toHaveBeenCalledTimes(1);
	});
});
