/* The sharing marks' legend on Appearance: what each mark means is folded, who sees them is not. */
import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import SharingLegend, { TILE_SIZE_NOTE } from './SharingLegend.svelte';
import appearance from './Appearance.svelte?raw';

let host: HTMLDivElement;
let shown: Record<string, unknown> | null = null;

afterEach(() => {
	if (shown) unmount(shown);
	shown = null;
	host.remove();
});

it('folds the explanation of every mark and keeps who sees them in view', () => {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(SharingLegend, { target: host });
	flushSync();

	const legend = host.querySelector('ul.legend');
	const fold = legend?.closest('details');
	expect(fold, 'the marks are folded').toBeTruthy();
	expect(fold?.hasAttribute('open')).toBe(false);
	expect(legend?.querySelectorAll('li').length).toBeGreaterThan(1);
	const foot = host.querySelector('.foot');
	expect(foot?.closest('details')).toBeNull();
	expect(foot?.textContent?.trim()).toBe(
		'Only you see these marks. A guest never sees who anything is shared with.'
	);
});

it('says the tile-size note once, inside the fold with the legend', () => {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(SharingLegend, { target: host });
	flushSync();

	const said = host.textContent ?? '';
	expect(said.split('smallest tile size').length - 1).toBe(1);
	const note = [...host.querySelectorAll('p')].find((one) =>
		one.textContent?.includes(TILE_SIZE_NOTE)
	);
	expect(note?.closest('details')).not.toBeNull();
	/* Appearance says it on its own only where there is no legend. */
	expect(appearance).not.toContain('smallest tile size');
	expect(appearance).toMatch(/<SharingLegend \/>\s*\{:else\}\s*<p class="note">\{TILE_SIZE_NOTE\}/);
});
