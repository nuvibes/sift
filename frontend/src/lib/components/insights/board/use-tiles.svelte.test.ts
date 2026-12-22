/* The four tiles about using Sift: where they stand on the board, what each card carries from its
 * block, how each draws (headline, heavy number, context, the fact sentence under them, then its
 * days, its shares or its rows), the quiet tile below the floor, and that each follows the period. */
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import type { components } from '$lib/api/schema';
import RecapCard from '$lib/components/insights/RecapCard.svelte';
import { tilesOf, type Tile } from '$lib/components/insights/board/tiles';
import type { InsightsBlock, InsightsPage } from '$lib/components/insights/period';
import { motion } from '$lib/shell/motion.svelte';

type Figure = components['schemas']['Figure'];

function plain(text: string, href: string | null = null) {
	return { text, kind: null, id: null, href, gone: false, rest: [], lead: '' };
}

function figure(label: string, value: number, said: string, unit: Figure['unit'] = 'ms'): Figure {
	return {
		label,
		value,
		unit,
		said,
		hidden_said: '',
		hidden_part: 0,
		caption: [],
		defines: [],
		trend: []
	};
}

function voiced(
	id: string,
	title: string,
	headline: string,
	context: string,
	statement: string,
	over: Partial<InsightsBlock>
): InsightsBlock {
	return {
		id,
		title,
		floor_reached: true,
		statements: [[plain(statement)]],
		voices: [{ kind: 'headline', headline: [plain(headline)], context: [plain(context)] }],
		figures: [],
		chart: null,
		calendar: null,
		lists: [],
		notes: [],
		...over
	};
}

function quiet(id: string, title: string): InsightsBlock {
	return {
		id,
		title,
		floor_reached: false,
		statements: [[plain("There's too little in this period to show figures yet.")]],
		voices: [],
		figures: [],
		chart: null,
		calendar: null,
		lists: [],
		notes: []
	};
}

const MIN = 60_000;

/* What the server answers for the ninety days of `test_use_figures`, word for word. */
function season(scale = 1): InsightsBlock[] {
	return [
		voiced(
			'use_visits',
			'Time in Sift',
			'You keep coming back',
			`${132 * scale} sessions over 70 days, about 12 minutes each.`,
			`${132 * scale} sessions in Sift, 33 hours in all.`,
			{
				figures: [
					figure('Usual session', 12 * MIN, '12 min'),
					figure('Longest session', 70 * MIN, '1 h 10 min')
				],
				calendar: {
					unit: 'count',
					days: [1, 0, 2, 3, 1, 2, 0].map((value, at) => ({
						day: `2026-01-0${at + 1}`,
						value: value * scale,
						said: String(value * scale)
					}))
				}
			}
		),
		voiced(
			'opened_from',
			'Where you open files',
			'Mostly from Browse',
			'62 of your 132 views began there.',
			'132 views began on a screen of Sift.',
			{
				figures: [figure('Opened from Browse', 62, '62 views', 'views')],
				lists: [
					{
						title: 'Where you open files',
						rows: [
							['Browse', 62, '/browse'],
							['People', 30, '/people'],
							['Favorites', 21, '/favorites'],
							['Search', 10, '/browse'],
							['Tags', 9, '/tags'],
							['Loops', 1, '/loops']
						].map(([name, value, href]) => ({
							piece: plain(String(name), String(href)),
							value: Number(value),
							unit: 'views' as const,
							said: `${value} views`,
							cover: null
						}))
					}
				]
			}
		),
		voiced(
			'devices',
			'Your devices',
			'Split between devices',
			'28 hours on your phone, 11 hours on the Sift app.',
			'45 hours in Sift, by the kind of device.',
			{
				figures: [figure('Phone', 101 * 60 * MIN, '1 d 4 h')],
				chart: {
					kind: 'share',
					unit: 'ms',
					today: null,
					caption: [],
					bars: [
						{
							label: '',
							said: '',
							parts: [
								{ kind: 'phone', value: 28, said: '28 h' },
								{ kind: 'app', value: 11, said: '11 h' },
								{ kind: 'computer', value: 6, said: '6 h' }
							]
						}
					]
				}
			}
		),
		voiced(
			'screens',
			'Your screens',
			'Settings and Organize, neck and neck',
			'About 5 hours on each.',
			'20 hours with a screen of Sift in front.',
			{
				figures: [figure('Settings', 297 * MIN, '4 h 57 min')],
				lists: [
					{
						title: 'Time on each screen',
						rows: ['Settings', 'Organize', 'Browse'].map((name, at) => ({
							piece: plain(name, '/settings'),
							value: (5 - at) * 60 * MIN,
							unit: 'ms' as const,
							said: `${5 - at} h`,
							cover: null
						}))
					}
				]
			}
		)
	];
}

function answer(period: InsightsPage['period'], blocks: InsightsBlock[]): InsightsPage {
	return {
		period,
		from: '2026-01-01',
		to: '2026-03-31',
		today_is_live: false,
		first_sentences: [],
		blocks
	};
}

const USE = ['use_visits', 'opened_from', 'devices', 'screens'];
const useTiles = (tiles: Tile[]) => tiles.filter((one) => USE.includes(one.slot));

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

/* The number drawn as it settles, not counted up from nothing. */
const was = motion.preference;
beforeEach(() => {
	motion.preference = 'reduce';
});

afterEach(() => {
	motion.preference = was;
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
});

function draw(tile: Tile): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(RecapCard, {
		target: host,
		props: { card: tile.card!, size: 'tile', shape: tile.shape, build: false }
	});
	flushSync();
	return host;
}

const text = (node: Element | null) => node?.textContent?.replace(/\s+/g, ' ').trim() ?? '';

/* The card's words in the order they stand: headline, number, its label, context, fact. */
function words(root: HTMLElement): string[] {
	return [...root.querySelectorAll('.headline, .number, .context, .said')].map(text);
}

describe('the tiles about using Sift', () => {
	it('stand in order, after the library, each with its title and its shape', () => {
		const tiles = useTiles(tilesOf(answer('all', season())));
		expect(tiles.map((one) => [one.slot, one.title, one.shape])).toEqual([
			['use_visits', 'Time in Sift', '4x2'],
			['opened_from', 'Where you open files', '4x2'],
			['devices', 'Your devices', '4x2'],
			['screens', 'Your screens', '4x2']
		]);
	});

	it('draws the visits with their headline, usual length, context, fact and days', () => {
		const [visits] = useTiles(tilesOf(answer('all', season())));
		const root = draw(visits);
		expect(words(root)).toEqual([
			'You keep coming back',
			expect.stringContaining('12 min'),
			'132 sessions over 70 days, about 12 minutes each.',
			'132 sessions in Sift, 33 hours in all.'
		]);
		expect(text(root.querySelector('.number'))).toContain('Usual session');
		expect(root.querySelectorAll('.days .square').length).toBe(7);
	});

	it('draws where files were opened from as its first five rows, never the sixth', () => {
		const [, opened] = useTiles(tilesOf(answer('all', season())));
		expect(opened.card?.rows).toHaveLength(5);
		const root = draw(opened);
		expect(words(root).slice(0, 3)).toEqual([
			'Mostly from Browse',
			expect.stringContaining('62'),
			'62 of your 132 views began there.'
		]);
		const listed = text(root);
		for (const name of ['Browse', 'People', 'Favorites', 'Search', 'Tags']) {
			expect(listed).toContain(name);
		}
		expect(listed).not.toContain('Loops');
	});

	it("draws the devices as shares named in Profile's words, the largest first", () => {
		const [, , devices] = useTiles(tilesOf(answer('all', season())));
		const root = draw(devices);
		expect(words(root)[0]).toBe('Split between devices');
		expect([...root.querySelectorAll('.shares .name')].map(text)).toEqual([
			'Phone',
			'Sift app',
			'Computer'
		]);
	});

	it('draws the screens with their rows', () => {
		const [, , , screens] = useTiles(tilesOf(answer('all', season())));
		const root = draw(screens);
		expect(words(root).slice(0, 3)).toEqual([
			'Settings and Organize, neck and neck',
			expect.stringContaining('4 h 57 min'),
			'About 5 hours on each.'
		]);
		expect(text(root)).toContain('Organize');
	});

	it('says the one line below the floor on one quiet tile, and draws no other', () => {
		const tiles = useTiles(
			tilesOf(
				answer('week', [
					quiet('use_visits', 'Time in Sift'),
					quiet('opened_from', 'Where you open files'),
					quiet('devices', 'Your devices'),
					quiet('screens', 'Your screens')
				])
			)
		);
		expect(tiles.map((one) => [one.slot, one.shape])).toEqual([['use_visits', '2x1']]);
		const root = draw(tiles[0]);
		expect(text(root)).toContain("There's too little in this period to show figures yet.");
		expect(root.querySelector('.number')).toBeNull();
	});

	it('follows the period: each answer draws its own figures', () => {
		const week = useTiles(tilesOf(answer('week', season(1))));
		const month = useTiles(tilesOf(answer('month', season(2))));
		const context = (tiles: Tile[]) => text(draw(tiles[0]).querySelector('.context'));
		expect(context(week)).toBe('132 sessions over 70 days, about 12 minutes each.');
		if (mounted) void unmount(mounted);
		host.remove();
		expect(context(month)).toBe('264 sessions over 70 days, about 12 minutes each.');
	});
});
