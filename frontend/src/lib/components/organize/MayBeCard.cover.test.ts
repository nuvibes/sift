/* A tick's whole line, read where the pointer rests on it. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import type { ToCheckItem } from '$lib/people/faces.svelte';
import MayBeCard from './MayBeCard.svelte';

const none = { folder_id: null, folder_name: null, in_folder: null, group_files: null };
const group = (pile_id: string, size: number, likeness: number | null, reason: object) => ({
	pile_id,
	size,
	likeness,
	ticked: true,
	faces: [],
	reasons: [{ ...none, box_names: [], ...reason }]
});
const CARD = {
	kind: 'may_be',
	id: 'p1',
	size: 60,
	person_name: 'Bryn Calloway',
	best: 0.58,
	faces: [],
	groups: [
		group('likeness', 47, 0.58, { kind: 'likeness' }),
		group('folder', 1, 0.2, {
			kind: 'folder',
			folder_name: 'beach',
			in_folder: 41,
			group_files: 1047
		})
	]
} as unknown as ToCheckItem;

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

it.each([
	['the faces and how alike they are', 0, '47 faces \u00b7 58%'],
	['the share of a folder that put the group here', 1, '1 face. 41 of its 1,047 files are in beach']
])('says %s', async (_what, at, line) => {
	drawn = mount(MayBeCard, {
		target: document.body,
		props: { card: CARD, busy: false, answering: false, onyes: () => {}, onno: () => {} }
	}) as Record<string, unknown>;
	flushSync();

	document
		.querySelectorAll('.tick')
		[at].dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));

	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe(line);
	});
});
