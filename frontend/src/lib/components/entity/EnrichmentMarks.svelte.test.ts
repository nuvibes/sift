import { afterEach, beforeEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import EnrichmentMarks from './EnrichmentMarks.svelte';
import marksSource from './EnrichmentMarks.svelte?raw';
import headerSource from './EntityAbout.svelte?raw';
import { readFileSync } from 'node:fs';
import ratingSource from '$lib/components/common/RatingChip.svelte?raw';
import generated from '$lib/generated/icon-codepoints.json';

const codepoints = generated as Record<string, string>;

const appCss = readFileSync('src/app.css', 'utf8');

function declared(source: string, selector: string, property: string): string | null {
	const style = source.includes('<style>') ? source.slice(source.indexOf('<style>')) : source;
	const at = style.indexOf(`${selector} {`);
	if (at === -1) return null;
	const body = style.slice(at, style.indexOf('}', at));
	return body.match(new RegExp(`\\n\\s*${property}:\\s*([^;]+);`))?.[1] ?? null;
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
});

it("gives a padded mark the heart's box and the star's box, to the token", () => {
	const heart = declared(appCss, 'button:is(.btn, .heart).mark-press', 'padding');
	expect(heart).toBe('var(--space-1) var(--space-2)');
	expect(declared(marksSource, '.padded .mark', 'padding')).toBe(heart);
	expect(ratingSource).toContain(`padding: ${heart};`);
});

it("spaces the header's row by the marks' own step, so every glyph is one distance apart", () => {
	const step = declared(marksSource, '.marks', 'gap');
	expect(step).toBe('var(--space-1)');
	expect(declared(headerSource, '.opinions', 'gap')).toBe(step);
	expect(headerSource).toMatch(/<EnrichmentMarks\s+padded\s/);
});

it('draws the padded marks at the glyph size of the controls beside them', () => {
	drawn = mount(EnrichmentMarks, {
		target: host,
		props: { sources: [{ via: 'stash', name: 'Example box', box: null }], padded: true }
	}) as Record<string, unknown>;
	flushSync();
	expect(host.querySelector('.marks')?.classList.contains('padded')).toBe(true);
	expect(host.querySelector('.mark .icon')?.classList.contains('size-20')).toBe(true);
});

it('draws the Created by mark in the glyph and words of the act that made the row', () => {
	for (const [act, glyph, said] of [
		['compress', 'compress', 'Created by Sift, while compressing files'],
		['edit', 'design_services', 'Created by Sift, while editing files'],
		[null, 'auto_fix_high', 'Created by Sift, while creating a copy']
	] as const) {
		drawn = mount(EnrichmentMarks, {
			target: host,
			props: { said: 'created', sources: [{ via: 'produced', act, name: null, box: null }] }
		}) as Record<string, unknown>;
		flushSync();
		const mark = host.querySelector('.mark');
		expect(mark?.querySelector('.icon')?.textContent).toBe(
			String.fromCodePoint(parseInt(codepoints[glyph], 16))
		);
		expect(mark?.getAttribute('aria-label')).toBe(said);
		unmount(drawn);
		drawn = null;
	}
});

it("draws each stash-box's own glyph, all in the one paint the marks share", () => {
	drawn = mount(EnrichmentMarks, {
		target: host,
		props: {
			sources: [
				{ via: 'stash', name: 'StashDB', box: 'stashdb' },
				{ via: 'stash', name: 'PMVStash', box: 'pmvstash' },
				{ via: 'stash', name: 'FansDB', box: 'fansdb' },
				{ via: 'stash', name: 'Example box', box: 'example' }
			]
		}
	}) as Record<string, unknown>;
	flushSync();
	const marks = [...host.querySelectorAll('.mark')];
	expect(marks.map((one) => one.querySelector('.icon')?.textContent)).toEqual(
		['inventory_2', 'movie', 'person_celebrate', 'inventory_2'].map((glyph) =>
			String.fromCodePoint(parseInt(codepoints[glyph], 16))
		)
	);
	for (const one of marks) expect(one.getAttribute('style')).toBeNull();
	expect(declared(marksSource, '.mark', 'color')).toBe('var(--sift-accent-text)');
});

it("paints the marks on an entity's page in the accent's fill, as every icon on that ground", () => {
	drawn = mount(EnrichmentMarks, {
		target: host,
		props: { sources: [{ via: 'stash', name: 'Example box', box: null }], onPage: true }
	}) as Record<string, unknown>;
	flushSync();
	expect(host.querySelector('.marks')?.classList.contains('page')).toBe(true);
	expect(declared(marksSource, '.page .mark', 'color')).toBe('var(--sift-accent)');
	expect(headerSource.match(/<EnrichmentMarks\s[^>]*?\bonPage\s/g)).toHaveLength(3);
});
