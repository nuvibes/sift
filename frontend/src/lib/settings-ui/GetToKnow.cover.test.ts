import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { goto } from '$app/navigation';
import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { session } from '$lib/shell/session.svelte';
import { guide } from '$lib/tips/guide.svelte';
import { TOURS } from '$lib/tips/tours';
import GetToKnow from './GetToKnow.svelte';
import { COPY } from './GetToKnow.search';

let drawn: Record<string, unknown> | undefined;
let admin: boolean;

beforeEach(() => {
	vi.spyOn(api, 'get').mockRejectedValue(new Error('no answer'));
	vi.spyOn(session, 'isAdmin', 'get').mockImplementation(() => admin);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.mocked(goto).mockReset();
});

function draw(): void {
	drawn = mount(GetToKnow, { target: document.body }) as Record<string, unknown>;
	flushSync();
}

const presses = () =>
	[...document.querySelectorAll('button')].filter((one) => words(one) === COPY.startAgain);

it("lists the tours of whoever is signed in, and none of the other's", () => {
	admin = false;
	draw();

	const theirs = TOURS.filter((one) => one.on && one.who === 'guest');
	expect(presses()).toHaveLength(theirs.length);
	for (const tour of TOURS.filter((one) => one.on)) {
		expect(document.body.textContent?.includes(tour.name)).toBe(tour.who === 'guest');
	}
});

it('starts a tour again on its own page, offered once that page is there', async () => {
	admin = true;
	const again = vi.spyOn(guide, 'again').mockImplementation(() => {});
	const offer = vi.spyOn(guide, 'offer').mockResolvedValue();
	let arrive = () => {};
	vi.mocked(goto).mockReturnValue(new Promise<void>((done) => (arrive = done)));
	draw();
	const tours = TOURS.filter((one) => one.on && one.who === 'admin');
	const theater = tours.findIndex((one) => one.id === 'tour.theater');

	presses()[theater].click();

	expect(again).toHaveBeenCalledExactlyOnceWith('tour.theater');
	expect(goto).toHaveBeenCalledExactlyOnceWith('/theater');
	expect(offer).not.toHaveBeenCalled();

	arrive();
	await vi.waitFor(() => expect(offer).toHaveBeenCalledExactlyOnceWith('tour.theater'));
});
