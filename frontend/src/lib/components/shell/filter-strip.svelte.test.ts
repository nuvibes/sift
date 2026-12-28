/* The row of chips on a phone on its side: drawn by the frame on view, at the top of what scrolls. */
import { afterEach, beforeEach, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import PageFrame from './PageFrame.svelte';
import { filterStrip } from './filter-strip.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';

const words = (html: string) => createRawSnippet(() => ({ render: () => html }));

let host: HTMLElement;
let frames: Record<string, unknown>[] = [];

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
	phoneWidth.yes = phoneWidth.sideways = true;
	filterStrip.row = words('<p class="chips">videos</p>');
});

afterEach(() => {
	for (const frame of frames) void unmount(frame);
	frames = [];
	host.remove();
	filterStrip.row = null;
	phoneWidth.yes = phoneWidth.sideways = false;
});

function frame(props: Record<string, unknown> = {}) {
	const drawn = mount(PageFrame, {
		target: host,
		props: { children: words('<p>a screen</p>'), header: words('<h1>Browse</h1>'), ...props }
	});
	frames.push(drawn);
	flushSync();
	return drawn;
}

it.each([false, true])('scrolls with the title, over a body that fills its box: %s', (fillBody) => {
	frame({ fillBody });

	const lead = host.querySelector('.frame-body .frame-lead');
	expect(lead?.querySelector('h1')).not.toBeNull();
	expect(lead?.querySelector('.chips')).not.toBeNull();
	expect(host.querySelectorAll('h1, .chips')).toHaveLength(2);
});

it('is drawn once while one screen replaces another, by the newer', () => {
	const older = frame();
	frame();
	expect(host.querySelectorAll('.chips')).toHaveLength(1);
	expect(host.querySelectorAll('.frame')[1].querySelector('.chips')).not.toBeNull();

	void unmount(older);
	frames.shift();
	flushSync();
	expect(host.querySelectorAll('.chips')).toHaveLength(1);
	expect(filterStrip.taken).toBe(true);
});

it("goes back to the bar's own place when the phone is turned upright", () => {
	frame();
	phoneWidth.sideways = false;
	flushSync();

	expect(filterStrip.taken).toBe(false);
	expect(host.querySelector('.chips')).toBeNull();
	expect(host.querySelector('.frame-body h1')).not.toBeNull();
});
