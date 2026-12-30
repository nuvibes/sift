// SPDX-License-Identifier: AGPL-3.0-or-later
/* The one sentence that says whom a move shows files to. */
import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import SightNote from './SightNote.svelte';

const NOBODY = { yours: false, someones: false, guests: [] as string[] };
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

function said(who: Partial<typeof NOBODY>): string {
	const props = { answer: { ...NOBODY, ...who } };
	drawn = mount(SightNote, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	return words(document.querySelector('.note span:last-child'));
}

it('says nothing where nothing comes into sight', () => {
	expect(said({})).toBe('');
	expect(document.querySelector('.note')).toBeNull();
});

it.each([
	[
		{ yours: true, someones: true },
		"Files in Hidden will show on Browse after they move, because the new folder isn't in Hidden."
	],
	[
		{ someones: true },
		"Files in a User's Hidden will show for that User after they move, because the new folder isn't in that User's Hidden."
	],
	[
		{ guests: ['maya'] },
		"Files restricted from maya will show for maya after they move, because the new folder isn't restricted from maya."
	],
	[
		{ guests: ['maya', 'tom', 'ada'] },
		"Files restricted from 3 guests will show for those guests after they move, because the new folder isn't restricted from those guests."
	],
	[
		{ yours: true, guests: ['maya', 'tom'] },
		"Files in Hidden or restricted from maya and tom will show after they move, because the new folder isn't hidden or restricted."
	],
	[
		{ someones: true, guests: ['maya'] },
		"Files in a User's Hidden or restricted from maya will show after they move, because the new folder isn't hidden or restricted."
	]
])('says it of %o', (who, sentence) => {
	expect(said(who)).toBe(sentence);
});
