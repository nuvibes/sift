/* The board on a phone: a tile that only says a sentence is a line, and the period's line a short tile. */
import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import type { InsightsBlock, InsightsPage } from '$lib/components/insights/period';
import Board from './Board.svelte';
import { fewRows, onlySays, skeletonOf, tilesOf } from './tiles';

const plain = (text: string) => ({
	text,
	kind: null,
	id: null,
	href: null,
	gone: false,
	rest: [],
	lead: ''
});

const block = (id: string, over: Partial<InsightsBlock> = {}): InsightsBlock => ({
	id,
	title: id,
	floor_reached: true,
	statements: [],
	figures: [],
	chart: null,
	calendar: null,
	lists: [],
	notes: [],
	voices: [],
	...over
});

const ANSWER: InsightsPage = {
	period: 'day',
	from: '2026-10-05',
	to: '2026-10-05',
	today_is_live: false,
	first_sentences: [],
	blocks: [
		block('overview', {
			voices: [
				{ kind: 'headline', headline: [plain('A slow day')], context: [plain('One visit.')] }
			]
		}),
		block('most_viewed')
	]
};

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function draw(tiles = tilesOf(ANSWER)): void {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Board, { target: host, props: { tiles, statsAt: (id: string) => `/s#${id}` } });
	flushSync();
}

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
	host?.remove();
});

const tile = (slot: string) => host.querySelector(`[data-slot="${slot}"]`) as HTMLElement;

describe('the board on a phone', () => {
	it('says a tile with nothing in it in one line, still a way to its table', () => {
		phoneWidth.yes = true;
		draw();
		const people = tile('people');
		expect(people.classList.contains('quiet')).toBe(true);
		expect(people.querySelector('.recap-card')).toBeNull();
		expect(words(people.querySelector('.says'))).toContain(
			"The files you viewed don't have any People."
		);
		expect(people.querySelector('a.open')?.getAttribute('href')).toBe('/s#most_viewed-person');
	});

	it("draws the period's own line as a short tile", () => {
		phoneWidth.yes = true;
		draw();
		expect(tile('headline').dataset.shape).toBe('2x1');
		expect(tile('headline').querySelector('.recap-card')?.getAttribute('data-shape')).toBe('2x1');
	});

	it('draws a list of one or two as a short tile', () => {
		const card = tilesOf(ANSWER)[0].card!;
		const row = { cover: null } as (typeof card.rows)[number];
		expect(fewRows(card), 'no rows at all').toBe(false);
		expect(fewRows({ ...card, rows: [row, row] })).toBe(true);
		expect(fewRows({ ...card, rows: [row, row, row] })).toBe(false);
		expect(fewRows({ ...card, rows: [row], cover: '/api/assets/a1/cover' })).toBe(false);

		phoneWidth.yes = true;
		const named = {
			...row,
			piece: plain('Ava Example'),
			value: 3,
			unit: 'count',
			said: '3'
		} as const;
		const people = { ...card, headline: [], context: [], rows: [named] } as typeof card;
		const square = { shape: '2x2', family: 'people', block: 'b', title: 'People' } as const;
		draw([
			{ ...square, slot: 'people', card: people },
			{ ...square, slot: 'photo_sets', card: { ...people, rows: [named, named, named] } }
		]);
		expect(tile('people').dataset.shape).toBe('2x1');
		expect(tile('photo_sets').dataset.shape).toBe('2x2');
	});

	it('draws every tile a card, at its own shape, on a wide window', () => {
		draw();
		expect(host.querySelector('.quiet.tile')).toBeNull();
		expect(tile('headline').dataset.shape).toBe('2x2');
		expect(tile('people').querySelector('.recap-card')).not.toBeNull();
	});

	it('leaves the tiles still on their way as they stand', () => {
		phoneWidth.yes = true;
		draw(skeletonOf('day'));
		expect(host.querySelector('.tile.quiet')).toBeNull();
	});
});

it('calls a card with a headline, or nothing at all, no sentence alone', () => {
	const cards = new Map(tilesOf(ANSWER).map((one) => [one.slot, one.card!]));
	expect(onlySays(cards.get('people')!)).toBe(true);
	expect(onlySays(cards.get('headline')!)).toBe(false);
	expect(onlySays({ ...cards.get('people')!, statement: [] })).toBe(false);
	expect(onlySays({ ...cards.get('people')!, hidden: true })).toBe(false);
});
