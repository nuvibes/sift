/* Every page that reads something before it can draw stands placeholders where its content will be
 * (`Loading`), and a new route says here which file draws them, or why it needs none. */

import { readFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { withoutComments } from '../../../scripts/lib/tree.js';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const PIECES = /<(TileSkeleton|CardSkeleton|RowSkeleton|HeaderSkeleton)\b/;

const WALL = 'lib/components/AssetGrid.svelte';
const CARDS = 'lib/components/entity/EntityGrid.svelte';
const PANEL = 'lib/components/organize/PanelLoading.svelte';
const DETAIL = 'lib/components/entity/DetailLoading.svelte';

/** Which file draws each page's placeholders. */
const DRAWN_BY: Record<string, readonly string[]> = {
	browse: [WALL],
	favorites: [WALL],
	hidden: [WALL],
	loops: [WALL],
	recent: [WALL],
	collections: [CARDS],
	people: [CARDS],
	'photo-sets': [CARDS],
	sites: [CARDS],
	songs: [CARDS],
	tags: [CARDS],
	'collections/[id]': [WALL],
	'people/[id]': [DETAIL],
	'photo-sets/[id]': [DETAIL],
	'sites/[id]': [DETAIL],
	'songs/[id]': [DETAIL],
	'tags/[id]': [DETAIL],
	downloads: ['routes/downloads/+page.svelte'],
	swap: [
		'lib/components/swap/SwapRequests.svelte',
		'lib/components/swap/SwapsRunning.svelte',
		'lib/components/swap/PastSwaps.svelte'
	],
	organize: ['routes/organize/+page.svelte'],
	'organize/[queue]': [PANEL],
	'organize/[queue]/[id]': ['lib/components/faces/PileDetail.svelte'],
	'organize/may-be/[person]/[pile]': [PANEL],
	remote: ['lib/remote/RemoteScreen.svelte'],
	'settings/[[section]]': ['lib/library/LibraryScreen.svelte']
};

const FORM = 'a blank form';
const BEFORE = 'a question asked before the library is open';
const OWN = 'a board that draws its own filled blocks at their own sizes';
/** The pages that need none, and why. */
const NEEDS_NONE: Record<string, string> = {
	'asset/[id]': 'the file itself, which the player draws',
	theater: 'the player',
	popout: 'the player',
	insights: OWN,
	'insights/recaps': OWN,
	'insights/recaps/[id]': OWN,
	'insights/stats': OWN,
	library: 'a list of ways in, known before anything is read',
	more: 'a list of ways in, known before anything is read',
	'collections/new': FORM,
	'people/new': FORM,
	'photo-sets/new': FORM,
	'sites/new': FORM,
	'songs/new': FORM,
	'tags/new': FORM,
	connect: BEFORE,
	invite: BEFORE,
	'library-location': BEFORE,
	locked: BEFORE,
	login: BEFORE,
	setup: BEFORE,
	start: BEFORE
};

/** Drawn the older way so far; a file leaves this list with the change that gives it its own. */
const NOT_YET: readonly string[] = [
	WALL,
	CARDS,
	...DRAWN_BY.downloads,
	DETAIL,
	...DRAWN_BY.remote,
	...DRAWN_BY['settings/[[section]]'],
	...DRAWN_BY.swap,
	...DRAWN_BY['organize/[queue]/[id]'],
	...DRAWN_BY.organize,
	PANEL
];

const files = Object.keys(import.meta.glob('../../**/*.{svelte,ts}')).map((path) =>
	relative(SOURCE, resolve(SOURCE, 'lib', 'build', path)).replaceAll('\\', '/')
);
const known = new Set(files);
const read = (where: string) => withoutComments(readFileSync(join(SOURCE, where), 'utf8'));
const routes = files
	.filter((where) => /^routes\/.+\/\+page\.svelte$/.test(where))
	.map((where) => where.slice('routes/'.length, -'/+page.svelte'.length))
	.filter((route) => route !== 'design');

/** Drawn over whatever is on screen, by the shell and not by their route's own file. */
const BY_THE_SHELL: readonly string[] = ['settings/[[section]]'];

/** Every file a page can draw, through its imports. */
function reaches(from: string): Set<string> {
	const seen = new Set([from]);
	for (const where of seen) {
		for (const [, to] of read(where).matchAll(/(?:from|import)\s*\(?\s*'([^']+)'/g)) {
			const base = to.startsWith('$lib')
				? to.slice(1)
				: to.startsWith('.')
					? join(dirname(where), to)
					: '';
			const at = base.replaceAll('\\', '/');
			const found = [at, `${at}.ts`, `${at}/index.ts`].find((one) => known.has(one));
			if (found) seen.add(found);
		}
	}
	return seen;
}

/** What is wrong with a file that should stand placeholders in the busy region. */
function faultsIn(code: string): string[] {
	const out = [];
	if (!/<Loading\b/.test(code)) out.push('no Loading region');
	if (!PIECES.test(code)) out.push('none of the four pieces');
	return out;
}

describe('a page that is loading', () => {
	it('reads the routes', () => {
		expect(routes.length).toBeGreaterThan(40);
	});

	it.each(routes)('%s says who draws its placeholders, or why it needs none', (route) => {
		const said = [route in DRAWN_BY, route in NEEDS_NONE].filter(Boolean);
		expect(said, `${route}: name it in DRAWN_BY, or in NEEDS_NONE with a reason`).toHaveLength(1);
	});

	it('names no route that is gone', () => {
		const named = [...Object.keys(DRAWN_BY), ...Object.keys(NEEDS_NONE)];
		expect(named.filter((route) => !routes.includes(route))).toEqual([]);
	});

	it.each(Object.entries(DRAWN_BY))('%s stands them where its content will be', (route, drawn) => {
		const reached = reaches(
			BY_THE_SHELL.includes(route) ? 'routes/+layout.svelte' : `routes/${route}/+page.svelte`
		);
		for (const where of drawn) {
			if (NOT_YET.includes(where)) continue;
			expect(reached, `${route} never draws ${where}`).toContain(where);
			expect(faultsIn(read(where)), where).toEqual([]);
		}
	});

	it('takes a file off the older way once it has its own', () => {
		const done = NOT_YET.filter((where) => known.has(where) && faultsIn(read(where)).length === 0);
		expect(done, 'take these out of NOT_YET').toEqual([]);
	});

	it('refuses a page that draws a line and nothing else', () => {
		expect(faultsIn('<Skeleton lines={3} />')).toHaveLength(2);
		expect(faultsIn('<Loading><RowSkeleton /></Loading>')).toEqual([]);
	});
});
