import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

/*
 * The three marks on a file's action row (heart, stars, O counter) are one row, and the heart and
 * the counter are pressed alike: both wear the one press in `app.css` (`mark-press`), and
 * neither declares its own. Read off the stylesheets, because jsdom computes no cascade.
 */

function source(path: string): string {
	return readFileSync(resolve(path), 'utf8');
}

/** The declarations of the first rule whose selector is exactly `selector`, as a name -> value map. */
function rule(css: string, selector: string): Record<string, string> {
	const at = css.indexOf(`${selector} {`);
	expect(at, `no rule for ${selector}`).toBeGreaterThanOrEqual(0);
	const body = css.slice(css.indexOf('{', at) + 1, css.indexOf('}', at));
	const out: Record<string, string> = {};
	for (const [, name, value] of body
		.replace(/\/\*[\s\S]*?\*\//g, '')
		.matchAll(/([a-z-]+)\s*:\s*([^;]+);/g)) {
		out[name] = value.replace(/\s+/g, ' ').trim();
	}
	return out;
}

const heart = source('src/lib/components/common/Heart.svelte');
const row = source('src/lib/components/AssetDetailControls.svelte');
const appCss = source('src/app.css');
const PRESS = 'button:is(.btn, .heart).mark-press';

describe('the O counter on the action row', () => {
	it('is pressed as the heart is: both wear the one shared press', () => {
		const markup = (file: string) => file.slice(0, file.indexOf('<style>'));
		expect(markup(heart)).toMatch(/class="heart mark-press"/);
		expect(markup(row).match(/<Button[^>]*class="mark-press"/g)).toHaveLength(2);
	});

	it('grows under the pointer and takes the ink back up, never underlined', () => {
		const resting = rule(appCss, PRESS);
		expect(resting.padding).toBe('var(--space-1) var(--space-2)');
		expect(resting.color).toBe('var(--sift-ink-2)');
		const hover = rule(appCss, `${PRESS}:hover:not(:disabled)`);
		expect(hover.transform).toBe('scale(1.18)');
		expect(hover['text-decoration']).toBe('none');
		expect(rule(heart, '.heart')['--mark-press-hover']).toBe('var(--sift-heart)');
	});

	it('keeps no copy of the press in either wearer', () => {
		const style = (file: string) => file.slice(file.indexOf('<style>'));
		for (const file of [heart, row]) {
			expect(style(file)).not.toMatch(/scale\(1\.18\)/);
			expect(style(file)).not.toMatch(/padding: var\(--space-1\) var\(--space-2\)/);
		}
	});

	it('opens One fewer and Start again as a sheet on a phone, where there is no right button', () => {
		// The rows are declared once and rendered in both shapes; on a phone the press is the door
		// (a MenuButton with the same Button as its trigger), on a desktop the press is one more.
		expect(row).toMatch(/\{#snippet oCounterRows\(\)\}/);
		expect(row.match(/\{@render oCounterRows\(\)\}/g)).toHaveLength(2);
		const phone = row.slice(row.indexOf('{#if phoneWidth.yes}'), row.indexOf('{:else}'));
		expect(phone).toMatch(/<MenuButton label="O counter">/);
		expect(phone).not.toMatch(/onclick=\{counted\.more\}/);
		const desk = row.slice(row.indexOf('{:else}'), row.indexOf('{/if}', row.indexOf('{:else}')));
		expect(desk).toMatch(/onclick=\{counted\.more\}/);
	});
});
