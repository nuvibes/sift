// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const PAGES = ['people', 'tags', 'sites', 'collections', 'photo-sets', 'songs'] as const;

function read(path: string): string {
	return readFileSync(path, 'utf8');
}

function page(route: string): string {
	return read(`src/routes/${route}/[id]/+page.svelte`);
}

function svelteFiles(folder: string): string[] {
	return readdirSync(folder, { recursive: true, withFileTypes: true })
		.filter((one) => one.isFile() && one.name.endsWith('.svelte'))
		.map((one) => join(one.parentPath, one.name));
}

describe('the band above an entity page heading row', () => {
	it.each(PAGES)('draws the History tab of %s in the shape every other tab has', (route) => {
		const text = page(route);
		expect(text).not.toMatch(/tools=\{tabStrip\}/);
		expect(text).toMatch(/<EntityHistory\s[^>]*\{identity\}\s[^>]*tabs=\{tabStrip\}/);
	});

	it('draws the History tab once, the band and then the strip as the heading row', () => {
		expect(read('src/lib/components/entity/EntityHistory.svelte')).toMatch(
			/<PageAbove>\{@render identity\(\)\}<\/PageAbove>[^<]*\s*<PageHeader[^>]*beside=\{tabs\}/
		);
	});

	it('is written once: no other file draws its own band box or gap', () => {
		const offenders = [...svelteFiles('src/lib'), ...svelteFiles('src/routes')].filter(
			(path) =>
				!path.endsWith('PageAbove.svelte') &&
				!path.includes(`${join('routes', 'design')}`) &&
				/class="above"|\.above\s*\{/.test(read(path))
		);
		expect(offenders).toEqual([]);
	});

	it('puts the one token under it, and the token is defined', () => {
		expect(read('src/lib/components/shell/PageAbove.svelte')).toMatch(
			/margin-block-end:\s*var\(--above-gap\)/
		);
		expect(read('src/app.css')).toMatch(/--above-gap:\s*var\(--space-4\)/);
	});

	it("keeps a Collection's drop edge out of the layout", () => {
		const style = page('collections').split('<style>')[1] ?? '';
		const drop = (style.match(/\.drop\s*\{[^}]*\}/)?.[0] ?? '').replace(/\/\*[\s\S]*?\*\//g, '');
		expect(drop).not.toMatch(/\bborder\s*:/);
		expect(drop).toMatch(/position: relative/);
		const edge = style.match(/\.drop\.dropping::after\s*\{[^}]*\}/)?.[0] ?? '';
		for (const said of [
			'position: absolute',
			'inset: 0',
			'z-index: var(--z-',
			'pointer-events: none'
		])
			expect(edge).toContain(said);
	});
});
