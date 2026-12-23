/* An artist pressed on a song: their name goes along, for the chip on the wall it opens. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { facetNameKnown, facetValueLabel } from '$lib/components/shell/facet-labels';
import SongArtists from './SongArtists.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('is known by name on the wall of their music, and only the one pressed', () => {
	const artists = [
		{ id: 'cover-a1', name: 'Bryn Calloway' },
		{ id: 'cover-a2', name: 'Esme Wrenfield' }
	];
	drawn = mount(SongArtists, { target: document.body, props: { artists } }) as Record<
		string,
		unknown
	>;
	flushSync();
	const link = document.querySelector<HTMLAnchorElement>('a[href="/songs?artists=cover-a1"]')!;
	link.addEventListener('click', (event) => event.preventDefault());
	expect(facetNameKnown('artists', 'cover-a1')).toBe(false);

	link.click();

	expect(facetValueLabel('artists', 'cover-a1')).toBe('Bryn Calloway');
	expect(facetNameKnown('artists', 'cover-a2')).toBe(false);
});
