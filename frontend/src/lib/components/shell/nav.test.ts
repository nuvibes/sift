import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { DESK_WIDTH } from '$lib/components/common/phone-width.svelte';
import {
	DEFAULT_RAIL_ORDER,
	libraryRows,
	MOBILE_TABS,
	navItem,
	RAIL_DIVIDER,
	RAIL_NAV,
	remoteGoesTo,
	THEATER_DESK_HREF,
	THEATER_MIN_WIDTH,
	THEATER_ON_A_PHONE,
	theaterTabHref,
	thirdTab
} from './nav';

const ROUTES = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'routes');

function hasScreen(href: string): boolean {
	return existsSync(join(ROUTES, ...href.split('/').filter(Boolean), '+page.svelte'));
}

describe('the rail lists', () => {
	it('names the same destinations in both lists', () => {
		const declared = RAIL_NAV.map((item) => item.id).sort();
		const arranged = DEFAULT_RAIL_ORDER.filter((id) => id !== RAIL_DIVIDER).sort();
		expect(arranged).toEqual(declared);
	});

	it('places the rule exactly once', () => {
		expect(DEFAULT_RAIL_ORDER.filter((id) => id === RAIL_DIVIDER)).toHaveLength(1);
	});

	it('repeats no destination', () => {
		expect(new Set(DEFAULT_RAIL_ORDER).size).toBe(DEFAULT_RAIL_ORDER.length);
	});

	it('ships in the order a library is organised in', () => {
		expect(DEFAULT_RAIL_ORDER).toEqual([
			'browse',
			'people',
			'sites',
			'collections',
			'photo-sets',
			'tags',
			'songs',
			'loops',
			'favorites',
			'theater',
			RAIL_DIVIDER,
			'organize',
			'downloads',
			'swaps',
			'hidden',
			'insights',
			'settings',
			'recent'
		]);
	});

	it('declares the destinations in the order they ship in', () => {
		expect(RAIL_NAV.map((item) => item.id)).toEqual(
			DEFAULT_RAIL_ORDER.filter((id) => id !== RAIL_DIVIDER)
		);
	});
});

describe('Swaps', () => {
	it("is every signed-in person's, a guest's too, at the swap page's address", () => {
		expect(navItem('swaps')).toMatchObject({ href: '/swap', label: 'Swaps' });
		expect(navItem('swaps')?.admin).toBeUndefined();
	});

	it('stands between Downloads and Hidden on the rail', () => {
		const at = DEFAULT_RAIL_ORDER.indexOf('swaps');
		expect(DEFAULT_RAIL_ORDER.slice(at - 1, at + 2)).toEqual(['downloads', 'swaps', 'hidden']);
	});
});

describe('Organize', () => {
	it('is admin-only, like the download queue beside it', () => {
		expect(navItem('organize')?.admin).toBe(true);
	});

	it('is a page rather than a panel over whatever you were looking at', () => {
		expect(navItem('organize')?.panel).toBeUndefined();
	});
});

describe('the phone tab bar', () => {
	it('offers no destination for searching', () => {
		expect(MOBILE_TABS.map((tab) => tab.id)).not.toContain('search');
		expect(MOBILE_TABS.map((tab) => tab.href)).not.toContain('/search');
	});
});

describe('a way in on a phone', () => {
	it('is declared for every destination the rail has', () => {
		for (const item of RAIL_NAV) {
			expect(['tab', 'library', 'more', 'cut'], item.id).toContain(item.phone);
		}
	});

	it('is a tab for exactly the destinations that say so', () => {
		const tabs = MOBILE_TABS.map((tab) => tab.id);
		for (const item of RAIL_NAV) {
			expect(tabs.includes(item.id), item.id).toBe(item.phone === 'tab');
		}
	});

	it('is a row of Library for every destination that says so, and nothing else', () => {
		expect(['recent', ...libraryRows(DEFAULT_RAIL_ORDER).map((item) => item.id)].sort()).toEqual(
			RAIL_NAV.filter((item) => item.phone === 'library')
				.map((item) => item.id)
				.sort()
		);
	});

	it('cuts Theater alone, and puts the Remote in its place', () => {
		expect(THEATER_ON_A_PHONE).toBe(false);
		expect(RAIL_NAV.filter((item) => item.phone === 'cut').map((item) => item.id)).toEqual([
			'theater'
		]);
		expect(MOBILE_TABS.find((tab) => tab.id === 'remote')?.href).toBe('/remote');
	});
	it('needs every window but a phone for Theater, whichever way the phone is held', () => {
		expect(THEATER_MIN_WIDTH).toBe(DESK_WIDTH);
	});

	it("draws Library in the rail's order, less Recently viewed, which is a strip over it", () => {
		const moved = ['insights', ...DEFAULT_RAIL_ORDER.filter((id) => id !== 'insights')];
		expect(libraryRows(moved)[0].id).toBe('insights');
		expect(libraryRows(DEFAULT_RAIL_ORDER).map((item) => item.id)).toEqual([
			'people',
			'sites',
			'collections',
			'photo-sets',
			'tags',
			'songs',
			'loops',
			'favorites',
			'organize',
			'swaps',
			'hidden',
			'insights'
		]);
	});

	it('is five tabs at most, each a screen that exists', () => {
		expect(MOBILE_TABS.length).toBeLessThanOrEqual(5);
		for (const tab of MOBILE_TABS) expect(hasScreen(tab.href), tab.href).toBe(true);
	});

	it('leads every Library row to a screen that exists', () => {
		for (const item of libraryRows(DEFAULT_RAIL_ORDER))
			expect(hasScreen(item.href), item.href).toBe(true);
	});

	it('names Browse and Library as two different screens', () => {
		expect(MOBILE_TABS.map((tab) => tab.href).slice(0, 2)).toEqual(['/browse', '/library']);
	});

	it('is Browse, Library, Remote, Downloads, More, in that order', () => {
		expect(MOBILE_TABS.map((tab) => tab.id)).toEqual([
			'browse',
			'library',
			'remote',
			'downloads',
			'more'
		]);
		expect(MOBILE_TABS.some((tab) => tab.id === 'theater')).toBe(false);
	});
});

describe("the Remote's place", () => {
	it('opens the Remote from the Theater tab until Theater has a phone screen', () => {
		expect(theaterTabHref(false)).toBe('/remote');
		expect(remoteGoesTo(false)).toBeNull();
		expect(hasScreen('/remote')).toBe(true);
	});

	it("opens Theater once it has one, and sends the Remote's address to its second mode", () => {
		expect(theaterTabHref(true)).toBe('/theater');
		expect(remoteGoesTo(true)).toBe(THEATER_DESK_HREF);
		expect(new URL(THEATER_DESK_HREF, 'http://sift').pathname).toBe('/theater');
	});

	it('draws the third tab as the switch says', () => {
		expect(MOBILE_TABS[2]).toEqual(thirdTab(THEATER_ON_A_PHONE));
		expect(thirdTab(false)).toMatchObject({ id: 'remote', href: '/remote', label: 'Remote' });
		const theater = thirdTab(true);
		expect(theater).toMatchObject({ id: 'theater', href: theaterTabHref(true) });
		expect(theater.covers).toEqual(expect.arrayContaining(['/theater', '/remote']));
	});
});
