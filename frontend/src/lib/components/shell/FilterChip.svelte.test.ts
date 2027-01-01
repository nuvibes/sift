import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import FilterChip from './FilterChip.svelte';
import { rememberFacetNames } from './facet-labels';

let host: HTMLDivElement;
let mounted: Record<string, unknown> | null = null;

function draw(props: Record<string, unknown>) {
	mounted = mount(FilterChip, {
		target: host,
		props: { field: 'tags', values: ['runway'], ...props }
	}) as Record<string, unknown>;
	flushSync();
}

function words(): string {
	return host.querySelector('.value')?.textContent?.trim() ?? '';
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host.remove();
});

it('draws ONE chip for a filter, whatever it holds', () => {
	draw({ values: ['runway', 'Edited'] });

	expect(host.querySelectorAll('.chip')).toHaveLength(1);
	expect(words()).toBe('runway or Edited');
});

it('says how the values combine in words, not only in a mark', () => {
	draw({ values: ['runway', 'Edited'], all: true });

	expect(words()).toBe('runway and Edited');
});

it('leads with the dimension the query language names it by', () => {
	draw({});

	expect(host.querySelector('.field')?.textContent).toBe('tags:');
});

function joiner(): Element | null {
	return host.querySelector('.pressable .icon');
}

it('marks all-of with an ampersand, because the icon set has no glyph for it', () => {
	draw({ values: ['a', 'b'], all: true, onswitch: () => {} });

	expect(host.querySelector('.amp')?.textContent).toBe('&');
	expect(joiner()).toBeNull();
});

it('marks any-of with the splitting arrow', () => {
	draw({ values: ['a', 'b'], onswitch: () => {} });

	expect(host.querySelector('.amp')).toBeNull();
	expect(joiner()).not.toBeNull();
});

it('wears no glyph for its dimension: the token on it IS the dimension', () => {
	draw({});

	expect(host.querySelector('.glyph')).toBeNull();
	expect(host.querySelector('.box .mark'), 'the chip lost its state mark').not.toBeNull();
});

it('offers no way to change the joiner on a single value', () => {
	draw({ values: ['runway'], onswitch: () => {} });

	expect(host.querySelector('.aside')).toBeNull();
});

it('offers no way to change the joiner on a REFUSED filter', () => {
	draw({ values: ['a', 'b'], excluded: true, onswitch: () => {} });

	expect(host.querySelector('.aside')).toBeNull();
});

it('says a refusal three ways, one of which is not a colour', () => {
	draw({ excluded: true });

	expect(host.querySelector('.chip')?.className).toContain('refused');
	expect(host.querySelector('.value')?.className).toContain('struck');
	expect(host.querySelector('.unseen')?.textContent).toBe('not');
});

it('refuses without striking, when the words are the refusal', () => {
	draw({ values: ['none'], excluded: true, struck: false });

	expect(host.querySelector('.chip')?.className).toContain('refused');
	expect(host.querySelector('.value')?.className).not.toContain('struck');
	expect(host.querySelector('.unseen')).toBeNull();
});

it('draws how the values combine as a mark nobody can press, where it only describes', () => {
	draw({ values: ['a'], of: 2, all: true, matchShown: true });

	const mark = host.querySelector('.aside .match');
	expect(mark?.getAttribute('role')).toBe('img');
	expect(mark?.getAttribute('aria-label')).toBe('All of these');
	expect(mark?.querySelector('.amp')?.textContent).toBe('&');
	expect(host.querySelector('button')).toBeNull();
});

it('draws the splitting arrow in that mark for any of them', () => {
	draw({ values: ['a'], of: 2, matchShown: true });

	const mark = host.querySelector('.aside .match');
	expect(mark?.getAttribute('aria-label')).toBe('Any of these');
	expect(mark?.querySelector('.icon')).not.toBeNull();
	expect(mark?.querySelector('.amp')).toBeNull();
});

it('draws no such mark on one value, on a refusal, or unasked', () => {
	draw({ values: ['a'], of: 1, matchShown: true });
	expect(host.querySelector('.aside')).toBeNull();
	unmount(mounted!);

	draw({ values: ['a'], of: 2, excluded: true, matchShown: true });
	expect(host.querySelector('.aside')).toBeNull();
	unmount(mounted!);

	draw({ values: ['a'], of: 2 });
	expect(host.querySelector('.aside')).toBeNull();
});

it('keeps the press, never the mark, where the joiner can be changed', () => {
	draw({ values: ['a'], of: 2, matchShown: true, onswitch: () => {} });

	expect(host.querySelector('.match')).toBeNull();
	expect(host.querySelector('.aside .pressable')).not.toBeNull();
});

it('is inert when it is handed nothing to do', () => {
	draw({ values: ['a', 'b'] });

	expect(host.querySelector('button')).toBeNull();
});

it('presses, removes and switches through the handlers it was given', () => {
	const chosen = vi.fn();
	const removed = vi.fn();
	const switched = vi.fn();
	draw({ values: ['a', 'b'], onselect: chosen, onremove: removed, onswitch: switched });

	host.querySelector<HTMLElement>('.chip .body')?.click();
	host.querySelector<HTMLElement>('.chip .remove')?.click();
	host.querySelector<HTMLElement>('.aside button')?.click();

	expect(chosen).toHaveBeenCalledOnce();
	expect(removed).toHaveBeenCalledOnce();
	expect(switched).toHaveBeenCalledOnce();
});

it('reads a value the way the panel reads it, not the way the address spells it', () => {
	draw({ field: 'viewed', values: ['none'] });

	expect(words()).toBe('Not viewed');
});

it("reads a same-music filter as the file's name once the strip has said it", () => {
	draw({ field: 'same_music', values: ['01HX0000000000000000000002'] });
	expect(words()).toBe('01HX0000000000000000000002');
	if (mounted) unmount(mounted);
	mounted = null;

	rememberFacetNames('same_music', [
		{ value: '01HX0000000000000000000002', label: 'Golden hour', count: 3 }
	]);
	draw({ field: 'same_music', values: ['01HX0000000000000000000002'] });
	expect(words()).toBe('Golden hour');
	expect(host.textContent).toContain('same_music:');
});

it("reads a kept filter's own words for a value the address cannot name", async () => {
	const { savedSearches } = await import('$lib/search/saved-searches.svelte');
	const { api } = await import('$lib/api/client');
	const gone = '01J5T6R7S8XYZ3ABCDEFGH4JK5';
	const get = vi.spyOn(api, 'get').mockResolvedValue({
		items: [
			{
				id: 's',
				name: 'P',
				query: `tags=${gone}`,
				named: [{ field: 'tags', value: gone, name: null }]
			}
		]
	});
	await savedSearches.reload();
	draw({ values: [gone] });

	expect(words()).toBe('a Tag that no longer exists');
	get.mockRestore();
});
