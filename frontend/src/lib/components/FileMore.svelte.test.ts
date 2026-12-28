/* The last press on a phone's bar under a file: More, or the one verb it would hold. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import type { Verb } from './common/verbs';
import FileMore from './FileMore.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

const verb = (id: string, more: Partial<Verb> = {}): Verb => ({
	id,
	label: id,
	icon: 'download',
	run: vi.fn(),
	...more
});

function press(verbs: Verb[]): HTMLButtonElement | null {
	drawn = mount(FileMore, { target: document.body, props: { verbs, id: 'a1' } });
	flushSync();
	return document.querySelector('button');
}

describe('FileMore', () => {
	it('is the verb itself where there is one', () => {
		const save = verb('Save');
		const found = press([save])!;
		expect(words(found)).toBe('Save');
		found.click();
		expect(save.run).toHaveBeenCalledExactlyOnceWith(['a1']);
	});

	it('is More for several, and for one that cannot act, whose row says why', () => {
		expect(press([verb('Save'), verb('Hide')])!.getAttribute('aria-label')).toBe(
			'More for this file'
		);
		void unmount(drawn!);
		document.body.innerHTML = '';
		const refused = press([verb('Save', { disabled: true, why: 'No file' })])!;
		expect(refused.getAttribute('aria-label')).toBe('More for this file');
	});

	it('is nothing where there is nothing more', () => {
		expect(press([])).toBeNull();
	});
});
