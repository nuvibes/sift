/* Who a song credits, as somebody reads and presses it: each artist a link to the Music wall
 * filtered on them, and for an admin a right-click that renames the artist on every song. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const put = vi.hoisted(() => vi.fn(async () => ({})));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(async () => ({})), post: vi.fn(async () => ({})), put }
}));

import SongArtists from './SongArtists.svelte';
import ArtistRenameDialog from './ArtistRenameDialog.svelte';
import { session } from '$lib/shell/session.svelte';
import { artistRename } from '$lib/entity/artists.svelte';

const CREDITS = [
	{ id: 'a1', name: 'Jane Doe' },
	{ id: 'a2', name: 'Odo Venn' }
];

let host: HTMLElement | undefined;
const drawn: Record<string, unknown>[] = [];

afterEach(() => {
	for (const one of drawn.splice(0)) unmount(one);
	host?.remove();
	document.body.innerHTML = '';
	session.viewer = undefined;
	artistRename.open = false;
	artistRename.artist = null;
	put.mockClear();
});

function draw(props: Record<string, unknown>): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	drawn.push(mount(SongArtists, { target: host, props: props as never }));
	flushSync();
	return host;
}

describe('the credits', () => {
	it('names each artist in order, each a link to their music', () => {
		const where = draw({ artists: CREDITS });
		expect(where.textContent?.replace(/\s+/g, ' ').trim()).toBe('Jane Doe, Odo Venn');
		const links = [...where.querySelectorAll('a')];
		expect(links.map((one) => one.getAttribute('aria-label'))).toEqual([
			'Music by Jane Doe',
			'Music by Odo Venn'
		]);
		expect(links[1].getAttribute('href')).toBe('/songs?artists=a2');
	});

	it('keeps the empty line under a card that credits nobody, and draws nothing on a page', () => {
		expect(draw({ artists: [] }).querySelector('.artists.card')).not.toBeNull();
		expect(draw({ artists: [], size: 'page' }).querySelector('.artists')).toBeNull();
	});

	it('gives an admin a menu on each artist; a guest gets the links alone', () => {
		expect(draw({ artists: CREDITS }).querySelector('.door')).toBeNull();
		session.viewer = { role: 'admin' } as typeof session.viewer;
		expect(draw({ artists: CREDITS }).querySelectorAll('.door')).toHaveLength(2);
	});
});

describe('renaming an artist', () => {
	it("is offered on an artist's right-click, on that artist", async () => {
		session.viewer = { role: 'admin' } as typeof session.viewer;
		const where = draw({ artists: CREDITS });
		where
			.querySelectorAll('[data-context-menu-trigger]')[1]
			?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: 10, clientY: 10 }));
		let rename: HTMLElement | undefined;
		await vi.waitFor(() => {
			rename = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
				one.textContent?.trim().endsWith('Rename')
			);
			expect(rename).toBeTruthy();
		});
		rename?.click();
		expect(artistRename.open).toBe(true);
		expect(artistRename.artist).toEqual(CREDITS[1]);
	});

	it('opens on their name and saves the typed one on every song', async () => {
		host = document.createElement('div');
		document.body.append(host);
		drawn.push(mount(ArtistRenameDialog, { target: host }));
		artistRename.ask(CREDITS[0]);
		flushSync();
		await tick();
		expect(document.body.textContent).toContain('Rename "Jane Doe"?');

		artistRename.typed = 'Jane Doe Two';
		const save = [...document.body.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === 'Save'
		);
		save?.click();
		await vi.waitFor(() =>
			expect(put).toHaveBeenCalledWith('/artists/a1', { body: { name: 'Jane Doe Two' } })
		);
	});
});
