/* One card of a recap: its sentence drawn from the server's pieces, and the locked tile.
 *
 * The rule held here is the vault's: a card the server marks `hidden` is a locked tile and draws
 * NOTHING it was handed, not its words, not its picture, even if words came with it. The server
 * sends such a card empty; this is the second lock on the same door, and the one a mutation that
 * "draws the card plainly while locked" has to get past.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import type { RecapCard as Card } from '$lib/library/recaps.svelte';

import RecapCard, { savable } from './RecapCard.svelte';
import source from './RecapCard.svelte?raw';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function clear(): void {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
}

afterEach(clear);

function piece(text: string, over: Partial<Card['statement'][number]> = {}) {
	return { text, kind: null, id: null, href: null, gone: false, rest: [], lead: '', ...over };
}

function card(over: Partial<Card> = {}): Card {
	return {
		id: 'top_person',
		kind: 'top_person',
		headline: [],
		context: [],
		accent_hue: null,
		wall: null,
		statement: [
			piece('Your most-viewed person in September was '),
			piece('Elina Sorrel', { kind: 'person', id: 'p1', href: '/people/p1' }),
			piece(': 6 hours.')
		],
		figure: {
			label: 'Viewed',
			value: 21_600_000,
			unit: 'ms',
			hidden_part: 0,
			caption: [],
			defines: [],
			said: '',
			hidden_said: '',
			trend: []
		},
		cover: '/api/people/p1/cover',
		chart: null,
		rows: [],
		calendar: null,
		figures: [],
		hidden_things: [],
		hidden: false,
		...over
	};
}

function draw(one: Card, size?: 'micro' | 'story' | 'hero'): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(RecapCard, { target: host, props: { card: one, size, foot: 'September 2026' } });
	return host;
}

describe('a card', () => {
	it('says its sentence from the pieces, with the person as a way to them', () => {
		const drawn = draw(card());
		expect(drawn.textContent).toContain(
			'Your most-viewed person in September was Elina Sorrel: 6 hours.'
		);
		expect(drawn.querySelector('a[href="/people/p1"]')?.textContent).toBe('Elina Sorrel');
		expect(drawn.querySelector('img')?.getAttribute('src')).toBe('/api/people/p1/cover');
	});

	it('wears the hidden mark while the vault is open and it names something hidden', () => {
		expect(draw(card({ hidden_things: ['p1'] })).textContent).toContain(
			'This card names something you hid'
		);
	});

	it('wears no mark when nothing it names is hidden', () => {
		expect(draw(card()).textContent).not.toContain('This card names something you hid');
	});
});

describe('a locked tile', () => {
	it('draws the mark and none of the words, the picture or the link it was handed', () => {
		const drawn = draw(card({ hidden: true }));
		expect(drawn.querySelector('[role="img"]')?.getAttribute('aria-label')).toBe('Hidden');
		expect(drawn.textContent).not.toContain('Elina Sorrel');
		expect(drawn.textContent).not.toContain('most-viewed');
		expect(drawn.querySelector('img')).toBeNull();
		expect(drawn.querySelector('a')).toBeNull();
	});
});

describe('a story card', () => {
	/* Stood up 9:16 at the story's width, whatever the screen: on a phone it is the phone's width. */
	it('is stood up as a story, and a card with the hours draws them as a skyline', () => {
		const bars = Array.from({ length: 24 }, (_one, at) => ({
			label: String(at).padStart(2, '0'),
			said: '',
			parts: [{ kind: 'all', value: at === 19 ? 4 : 1, said: '' }],
			...(at === 0 ? { said: 'one tick' } : {})
		}));
		const drawn = draw(card({ cover: null, chart: { bars } as unknown as Card['chart'] }));
		expect(drawn.querySelector('.card.pictured .skyline')).not.toBeNull();
		expect(drawn.querySelector('.recap-card.story')).not.toBeNull();
		// The tallest hour is lit and named over it, by the time it began.
		expect(drawn.querySelectorAll('.skyline .tower')).toHaveLength(24);
		expect(drawn.querySelector('.column.peak .tower')).not.toBeNull();
		expect(drawn.querySelector('.skyline .named')?.textContent).toMatch(/^7:00/);
		// The bars read their hours in the words the server sent for them, along the arrows.
		const plot = drawn.querySelector('.skyline .plot') as HTMLElement;
		plot.focus();
		flushSync();
		expect(plot.getAttribute('aria-label')).toMatch(/: 12:00 .*, one tick$/);
		plot.dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));
		flushSync();
		expect(plot.getAttribute('aria-label')).toMatch(/: 11:00 /);
		expect(drawn.querySelector('.foot')?.textContent).toBe('September 2026 Sift');
	});

	/* The holder decides the width and the ratio the height, so every card of a deck is one size
	   whatever it says; a width of its own content's would make a short card a small one. */
	it("takes its holder's whole width at 9:16, never a width its words decide", () => {
		expect(source).toMatch(/\.story \{[^}]*inline-size: 100%;[^}]*aspect-ratio: 9 \/ 16;/);
		expect(source).toMatch(/\.story \{[^}]*container-type: inline-size;/);
	});

	it('may be saved as a picture, but never as a locked tile or naming something hidden', () => {
		expect(savable(card())).toBe(true);
		expect(savable(card({ hidden: true }))).toBe(false);
		expect(savable(card({ hidden_things: ['p1'] }))).toBe(false);
	});

	it("draws a cover through the picture that falls back to the thing's letter", () => {
		/* A tag with no picture answers its cover address 404; every caller of that address draws a
		   letter rather than the browser's broken-picture mark. */
		const drawn = draw(card());
		expect(drawn.querySelector('.is-face .avatar.face')).not.toBeNull();
		expect(drawn.querySelector('.monogram')?.textContent?.trim()).toBe('E');
	});

	it('leaves a card with a cover beside its words', () => {
		const drawn = draw(card());
		expect(drawn.querySelector('.card.pictured')).not.toBeNull();
		expect(drawn.querySelector('.skyline')).toBeNull();
	});

	/* A Site's picture is its mark, square and drawn to its own edges: cut to a portrait's 3:4 it
	   loses its top and foot. It is drawn whole on its own ground, as the Sites wall draws it. */
	it("draws a Site's mark whole, a song's art square, a person's face round, a file filling", () => {
		const site = draw(card({ kind: 'top_site', cover: '/api/sites/s1/cover' }));
		expect(site.querySelector('.is-mark .avatar.mark')).not.toBeNull();
		clear();
		const again = draw(
			card({
				kind: 'rediscovered',
				statement: [piece('You came back to '), piece('Quillhouse', { kind: 'site', id: 's1' })],
				cover: '/api/sites/s1/cover'
			})
		);
		expect(again.querySelector('.is-mark .avatar.mark')).not.toBeNull();
		clear();
		const song = draw(card({ kind: 'top_song', cover: '/api/songs/s1/cover' }));
		expect(song.querySelector('.is-art .avatar.face')).not.toBeNull();
		expect(song.querySelector('.avatar.mark')).toBeNull();
		clear();
		const person = draw(card());
		expect(person.querySelector('.is-face')).not.toBeNull();
		expect(person.querySelector('.avatar.mark')).toBeNull();
		clear();
		const file = draw(card({ kind: 'top_file', cover: '/api/assets/f1/thumb' }));
		expect(file.querySelector('.is-picture .avatar.portrait')).not.toBeNull();
	});

	it('sets a long sentence a step smaller, and a short one at its own size', () => {
		const long = 'You viewed the most on Saturdays: 7 hours. Your most-viewed hour began at 10 PM.';
		expect(
			draw(card({ statement: [piece(long), piece(' Two hours.')] })).querySelector('.said.long')
		).not.toBeNull();
		clear();
		expect(draw(card()).querySelector('.said.long')).toBeNull();
	});
});

describe('the three sizes', () => {
	it('draws a micro card as its figure and sentence, without the picture, list or ring', () => {
		const drawn = draw(card(), 'micro');
		expect(drawn.querySelector('.recap-card.micro')).not.toBeNull();
		expect(drawn.querySelector('.figure-card.small')).not.toBeNull();
		expect(drawn.textContent).toContain('Elina Sorrel');
		expect(drawn.querySelector('.avatar')).toBeNull();
		expect(drawn.querySelector('.head, .foot')).toBeNull();
	});

	it("draws a hero card as the story card, up to the saved picture's width", () => {
		const drawn = draw(card(), 'hero');
		expect(drawn.querySelector('.recap-card.hero .figure-card.hero')).not.toBeNull();
		expect(source).toMatch(
			/\.hero \{[^}]*inline-size: min\(100%, calc\(var\(--story-width\) \* 3\)\);/
		);
	});

	/* Inside the card the page's sizes are restated in the card's own width, so a card 1080 wide
	   is the card 360 wide three times over; each must equal the page's own at 360, or the deck's
	   card and the page beside it are set in two scales. */
	it("restates each page size it reads in the card's width, equal to the page's at 360", () => {
		const css = readFileSync(resolve('src/app.css'), 'utf8');
		const token = (name: string) => new RegExp(`\\n\\s*--${name}: ([^;]+);`).exec(css)?.[1] ?? '';
		const px = (value: string) =>
			value.endsWith('rem') ? Number.parseFloat(value) * 16 : Number.parseFloat(value);
		const restated = [...source.matchAll(/--([a-z0-9-]+): var\(--story-\1\);/g)].map((m) => m[1]);
		expect(restated.length).toBeGreaterThanOrEqual(20);
		for (const name of restated) {
			const page = token(name);
			const story = token(`story-${name}`);
			const at360 = /calc\(([\d.]+) \* var\(--story-px\)\)/.exec(story)?.[1];
			expect(at360, name).toBeDefined();
			if (name.startsWith('text-')) {
				const [, weight, size, rest] = /^(\d+) ([\d.]+rem)\/(.+)$/.exec(page) ?? [];
				expect(story, name).toBe(`${weight} calc(${px(size)} * var(--story-px)) / ${rest}`);
			} else {
				expect(Number(at360), name).toBe(px(page));
			}
		}
		expect(token('story-px')).toBe('calc(100cqi / 360)');
		expect(token('story-width')).toBe('360px');
	});
});

describe("a tile's room", () => {
	/* The rules a tile sheds by are a tile's alone: a story or a hero card never meets one. */
	it('asks only the tile its size, and says every rule of a size query under .tile', () => {
		const sources = [
			source,
			readFileSync(resolve('src/lib/components/insights/cards/Podium.svelte'), 'utf8'),
			readFileSync(resolve('src/lib/components/insights/cards/year/Heatmap.svelte'), 'utf8')
		];
		for (const one of sources) {
			const queries = [...one.matchAll(/@container\s+([\w-]+)?\s*\(/g)].map((m) => m[1]);
			expect(queries.length).toBeGreaterThan(0);
			expect(queries.every((name) => name === 'tile')).toBe(true);
		}
		const blocks = [...source.matchAll(/@container tile [^{]*\{([\s\S]*?)\n\t\}\n/g)];
		expect(blocks.length).toBeGreaterThan(5);
		for (const [, block] of blocks)
			for (const [, selectors] of block.matchAll(/\n\t\t([^{}\n][^{}]*)\{/g))
				for (const selector of selectors.split(/,(?![^(]*\))/))
					expect(selector.trim()).toMatch(/^\.tile[ :[]/);
	});
});

it('sets a figure whose lines have no room by the smallest size', () => {
	expect(source).toMatch(
		/\.tile \.words:global\(\[data-tight\]\) \.number\.number \{[^}]*--text-figure: var\(--tile-text-hero-far\);/
	);
});

it('gives the one sentence of the smallest square its room, and smaller words where it is least', () => {
	expect(source).toMatch(
		/height < 120px\) \{\s*\.tile\[data-shape='1x1'\] > \.inside:has\(\.words\.quiet\) \{\s*padding: var\(--space-2\);/
	);
	expect(source).toMatch(
		/height < 200px\) \{\s*\.tile \.words\.quiet \.said \{\s*font: var\(--tile-text-quiet\);/
	);
	expect(readFileSync(resolve('src/app.css'), 'utf8')).toMatch(
		/--tile-text-quiet: 500 clamp\([\d.]+rem, [\d.]+cqi, [\d.]+rem\)/
	);
});

it('gives the label of the smallest square two lines', () => {
	expect(source).toMatch(
		/\.tile\[data-shape='1x1'\] \.number :global\(\.label\) \{[^}]*white-space: normal;[^}]*-webkit-line-clamp: 2;/
	);
});
