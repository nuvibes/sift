import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import WindowBar from './WindowBar.svelte';

let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	Reflect.deleteProperty(window, 'navigation');
	window.sift = { isDesktop: true, setTitleBar: async () => true };
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	delete window.sift;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

it('keeps Back and Forward pressable where the window cannot say how far its history goes', () => {
	const back = vi.spyOn(history, 'back').mockImplementation(() => {});
	const forward = vi.spyOn(history, 'forward').mockImplementation(() => {});
	drawn = mount(WindowBar, { target: document.body, props: { arrows: true } }) as Record<
		string,
		unknown
	>;
	flushSync();
	const arrow = (name: string) =>
		document.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!;
	expect(arrow('Back').disabled).toBe(false);
	expect(arrow('Forward').disabled).toBe(false);

	arrow('Back').click();
	expect(back).toHaveBeenCalledOnce();
	expect(forward).not.toHaveBeenCalled();
	arrow('Forward').click();
	expect(forward).toHaveBeenCalledOnce();
});
