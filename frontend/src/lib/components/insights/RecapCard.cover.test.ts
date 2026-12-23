/* The card of a year's recap drawing the picture its kind has of its own, with what it carries,
 * and a list of one led by its picture. */
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import type { RecapCard as Card } from '$lib/library/recaps.svelte';
import { motion } from '$lib/shell/motion.svelte';
import RecapCard from './RecapCard.svelte';

type Figure = NonNullable<Card['figure']>;

function piece(text: string, over: Partial<Card['statement'][number]> = {}) {
	return { text, kind: null, id: null, href: null, gone: false, rest: [], lead: '', ...over };
}

const figure = (label: string, value: number): Figure => ({
	label,
	value,
	unit: 'files',
	hidden_part: 0,
	caption: [],
	defines: [],
	said: `${value} files`,
	hidden_said: '',
	trend: []
});

const row = (id: string, kind: 'asset' | 'person' | 'tag' = 'asset'): Card['rows'][number] => ({
	piece: piece(`the ${id}`, { kind, id, href: `/${kind}/${id}` }),
	value: 3,
	unit: 'views',
	cover: `/cover/${id}`,
	said: '3 views'
});

const bar = (label: string, ...parts: [string, number][]) => ({
	label,
	said: '',
	parts: parts.map(([kind, value]) => ({ kind, value, said: '' }))
});

const chart = (...bars: ReturnType<typeof bar>[]): NonNullable<Card['chart']> => ({
	kind: 'bars' as NonNullable<Card['chart']>['kind'],
	unit: 'ms',
	today: null,
	caption: [],
	bars
});

/** Every day of the first months of a year, the last of them the busiest. */
function days(count: number): NonNullable<Card['calendar']> {
	return {
		unit: 'ms',
		days: Array.from({ length: count }, (_, at) => ({
			day: new Date(Date.UTC(2026, 0, 1 + at)).toISOString().slice(0, 10),
			value: (at + 1) * 60_000,
			said: ''
		}))
	};
}

let drawn: Record<string, unknown> | null = null;

const preference = motion.preference;

/* A figure counts up to its number otherwise. */
beforeEach(() => {
	motion.preference = 'reduce';
});

afterEach(() => {
	motion.preference = preference;
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

function draw(kind: Card['kind'], over: Partial<Card>, size: 'story' | 'micro' = 'story') {
	const card: Card = {
		id: kind,
		kind,
		headline: [],
		context: [],
		wall: null,
		accent_hue: null,
		statement: [piece('A sentence.')],
		figure: null,
		cover: null,
		chart: null,
		rows: [],
		calendar: null,
		figures: [],
		hidden_things: [],
		hidden: false,
		...over
	};
	const host = document.body.appendChild(document.createElement('div'));
	drawn = mount(RecapCard, { target: host, props: { card, size, build: false } }) as Record<
		string,
		unknown
	>;
	flushSync();
	return {
		design: host.querySelector('.recap-card')!.getAttribute('data-design'),
		art: host.querySelector<HTMLElement>('.art'),
		said: words(host.querySelector('.words'))
	};
}

const links = (art: HTMLElement | null) =>
	[...(art?.querySelectorAll('a') ?? [])].map((one) => one.getAttribute('href'));

describe('a card whose kind has a drawing of its own', () => {
	it('lays the files viewed most out large, each a way to it', () => {
		const { design, art } = draw('mosaic', { rows: [row('noon'), row('dusk')] });

		expect(design).toBe('own');
		expect(art?.querySelectorAll('.mosaic > li')).toHaveLength(2);
		expect(links(art)).toEqual(['/asset/noon', '/asset/dusk']);
	});

	it('stands the first file and the last at the ends, with the files between counted once', () => {
		const { art, said } = draw('first_last', {
			rows: [row('noon'), row('dusk')],
			figure: figure('Imported', 40)
		});

		expect(words(art)).toContain('First the noon 3 views');
		expect(words(art)).toContain('Last the dusk 3 views');
		expect(words(art?.querySelector('.seam'))).toContain('Imported');
		expect(words(art?.querySelector('.seam'))).toContain('40 files');
		expect(said).not.toContain('40 files');
	});

	it('stands the first month beside the last, each with its own files', () => {
		const { art } = draw('before_after', {
			rows: [row('noon'), row('dusk')],
			chart: chart(bar('January', ['video', 60_000]), bar('December', ['image', 120_000]))
		});

		const months = [...art!.querySelectorAll('.month')].map(words);
		expect(months).toHaveLength(2);
		expect(months[0]).not.toContain('the dusk');
		expect(months[0]).toMatch(/^January Videos .*the noon/);
		expect(months[1]).toMatch(/^December Pictures .*the dusk/);
	});

	it('stands the people on a podium a month', () => {
		const { art } = draw('race', {
			rows: [row('esme', 'person'), row('nadia', 'person')],
			chart: chart(
				bar('January', ['esme', 60_000], ['nadia', 120_000]),
				bar('February', ['esme', 180_000])
			)
		});

		const podiums = [...art!.querySelectorAll('.podium')].map((one) =>
			one.getAttribute('aria-label')
		);
		expect(podiums).toHaveLength(2);
		expect(podiums[0]).toMatch(/^January: the nadia, .*; the esme, /);
		expect(podiums[1]).toMatch(/^February: the esme, [^;]*$/);
	});

	it("draws a year's days with the busiest named, and a few weeks of them as squares", () => {
		const { design, art } = draw('heatmap', { calendar: days(63) });
		expect(design).toBe('own');
		expect(words(art?.querySelector('.best .day'))).toContain('Mar 4');
		void unmount(drawn!);
		drawn = null;
		document.body.innerHTML = '';

		const short = draw('heatmap', { calendar: days(62) });

		expect(short.design).toBe('days');
	});

	it('closes on its figures, said in the picture and not again under it', () => {
		const { art, said } = draw('closing', {
			figures: [figure('Viewed', 12), figure('Imported', 40)]
		});

		expect(words(art)).toContain('12 files');
		expect(words(art)).toContain('40 files');
		expect(said).toBe('A sentence.');
	});

	it('draws none of it at the smallest size', () => {
		const { design, art } = draw('mosaic', { rows: [row('noon'), row('dusk')] }, 'micro');

		expect(design).toBeNull();
		expect(art).toBeNull();
	});
});

it('leads a list of one with its picture, its name a way to it', () => {
	const { design, art } = draw('top_tag', { rows: [row('beach', 'tag')] });

	expect(design).toBe('list');
	expect(links(art)).toEqual(['/tag/beach']);
	expect(art?.querySelector('.lead-cover img')?.getAttribute('src')).toBe('/cover/beach');
	expect(words(art)).toContain('3 views');
});
