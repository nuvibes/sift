/* A match already answered, a value that is a record of its own, and the file opened in place. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import type { Match } from '$lib/entity/tagger.svelte';
import MatchRow from './MatchRow.svelte';

const mocks = vi.hoisted(() => ({ open: vi.fn() }));

vi.mock('$lib/entity/records.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/records.svelte')>()),
	fields: { one: () => null }
}));
vi.mock('$lib/player/asset-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/asset-view')>()),
	openAssetInstead: mocks.open
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

function draw(over: object = {}, settled = false) {
	const match = {
		asset_id: 'a1',
		box_id: 'b1',
		box_name: 'the box',
		grade: 'certain',
		state: 'waiting',
		art: null,
		record: { name: 'reed at dusk' },
		changes: [
			{ key: 'studio', outcome: 'write', mine: null, theirs: { id: 's1', name: 'marram' } }
		],
		creates: [],
		...over
	} as unknown as Match;
	drawn = mount(MatchRow, {
		target: document.body,
		props: { match, taken: false, ontoggle: () => {}, settled }
	}) as Record<string, unknown>;
	flushSync();
}

it('says a value that is a record by its name', () => {
	draw();

	expect(words(document.querySelector('dd')!)).toBe('marram');
});

it.each([
	['refused', 'Discarded'],
	['applied', 'Confirmed']
])('wears its answer in place of the tick once %s', (state, word) => {
	draw({ state }, true);

	expect(words(document.querySelector('.row')!)).toContain(word);
	expect(document.querySelector('[aria-pressed]')).toBeNull();
	expect(document.querySelector('.row')!.classList.contains('left')).toBe(false);
});

it('opens the file in place from its picture and from its name', () => {
	draw();
	const links = [...document.querySelectorAll<HTMLAnchorElement>('a[href="/asset/a1"]')];
	expect(links).toHaveLength(2);

	for (const link of links) {
		link.addEventListener('click', (event) => event.preventDefault());
		link.click();
	}

	expect(mocks.open.mock.calls.map(([, id]) => id)).toEqual(['a1', 'a1']);
});
