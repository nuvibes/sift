/** Who a pane draws a setting for, read from panes written for the purpose. See
 * `scripts/check_settings_search_fits_the_viewer.js`. */

import { expect, it } from 'vitest';

import {
	drawnFor,
	everythingDrawnBy,
	panesOf
} from '../../../scripts/lib/settings-search-viewer.js';

const load = () => ({ COPY: { paths: 'File locations' } });

/** Who `File locations` is drawn for: 'admin', 'everybody', or null where it is not drawn. */
function who(markup: string, files: Record<string, string> = {}, script = ''): string | null {
	const head = [
		'<script lang="ts">',
		"\timport { COPY } from './Made.search';",
		"\timport Inner from './Inner.svelte';",
		`\t${script}`,
		'</script>',
		''
	].join('\n');
	const read = (file: string) => (file === 'Pane.svelte' ? head + markup : files[file]);
	const found = drawnFor(
		{ name: 'File locations', key: 'privacy.locations' },
		everythingDrawnBy('Pane.svelte', read, load)
	);
	return found && (found.admin ? 'admin' : 'everybody');
}

const ROW = '<SettingGroup heading={COPY.paths} />';

it.each([
	['no condition', ROW, 'everybody'],
	['an admin condition', `{#if session.isAdmin}${ROW}{/if}`, 'admin'],
	['an admin and something else', `{#if session.isAdmin && ready}${ROW}{/if}`, 'admin'],
	['an admin or something else', `{#if session.isAdmin || ready}${ROW}{/if}`, 'everybody'],
	['another condition', `{#if ready}${ROW}{/if}`, 'everybody'],
	['the other side of a guest', `{#if !session.isAdmin}x{:else if ready}${ROW}{/if}`, 'admin'],
	[
		'the other side of a guest or something else',
		`{#if !session.isAdmin || ready}x{:else}${ROW}{/if}`,
		'admin'
	],
	['the other side of an admin', `{#if session.isAdmin}x{:else}${ROW}{/if}`, 'everybody'],
	['both sides', `{#if session.isAdmin}${ROW}{:else}${ROW}{/if}`, 'everybody'],
	['nowhere', '<SettingGroup heading="Another" />', null]
])('reads a heading under %s', (_, markup, expected) => {
	expect(who(markup)).toBe(expected);
});

it('reads a condition through a constant of the script', () => {
	const markup = `{#if mine}${ROW}{/if}`;
	expect(who(markup, {}, 'const mine = $derived(session.isAdmin);')).toBe('admin');
	expect(who(markup, {}, 'const mine = $derived(ready);')).toBe('everybody');
});

it('follows a component, so its rows are drawn for whoever reaches it', () => {
	const files = { 'Inner.svelte': '<SettingGroup heading="File locations" />' };
	expect(who('{#if session.isAdmin}<Inner />{/if}', files)).toBe('admin');
	expect(who('{#if session.isAdmin}<Inner />{/if}<Inner />', files)).toBe('everybody');
});

it('reads a snippet where it is rendered', () => {
	const snippet = `{#snippet paths()}${ROW}{/snippet}`;
	expect(who(`${snippet}{#if session.isAdmin}{@render paths()}{/if}`)).toBe('admin');
	expect(who(`${snippet}{@render paths()}`)).toBe('everybody');
});

it('finds a row by its key where its name is not drawn', () => {
	expect(who('{#if session.isAdmin}<div id="privacy.locations"></div>{/if}')).toBe('admin');
	expect(who('<div id="privacy.locations"></div>')).toBe('everybody');
});

it('reads which component each section is', () => {
	const source =
		"{#if showing === 'privacy'}\n<!-- <Other /> -->\n<Privacy />\n{:else if showing === 'get-to-know'}\n<GetToKnow />\n{/if}";
	expect([...panesOf(source)]).toEqual([
		['privacy', 'Privacy.svelte'],
		['get-to-know', 'GetToKnow.svelte']
	]);
});
