import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { api } from '$lib/api/client';
import { compile } from 'svelte/compiler';
import StashBoxes from './StashBoxes.svelte';
import source from './StashBoxes.svelte?raw';

const A_BOX = {
	id: 'b1',
	name: 'StashDB',
	endpoint: 'https://stashdb.org/graphql',
	enabled: true,
	has_key: true,
	key_ready: true,
	route: null,
	sites_are: 'site',
	requests_per_minute: 240
};

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function shown(boxes: unknown[] = [A_BOX]): Promise<HTMLElement> {
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path.startsWith('/tunnels')) return [] as never;
		if (path.startsWith('/download-routes'))
			return { default: 'direct', sites: {}, available: [] } as never;
		if (path.startsWith('/stash-boxes/look-up')) return { answers: [] } as never;
		return { boxes } as never;
	});
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(StashBoxes, { target: host }) as Record<string, unknown>;
	flushSync();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

beforeEach(() => {
	vi.restoreAllMocks();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	vi.restoreAllMocks();
});

it('offers the key as a password box, so it is never on screen as it is typed', async () => {
	const screen = await shown();

	const key = screen.querySelector('input[type="password"]');
	expect(key).not.toBeNull();
	expect((key as HTMLInputElement).value).toBe('');
});

it('says a box has a key rather than showing one', async () => {
	const screen = await shown();

	expect(screen.textContent).toContain('Key saved');
	expect(screen.textContent).not.toContain('api_key');
});

it('tells a key that cannot be opened from a box that has none', async () => {
	const screen = await shown([{ ...A_BOX, has_key: true, key_ready: false }]);

	expect(screen.textContent).toContain('Key locked');
	expect(screen.textContent).not.toContain('Key saved');
	expect(screen.textContent).not.toContain('No key');
});

it('says so plainly when a box has no key, because an unkeyed box is simply not asked', async () => {
	const screen = await shown([{ ...A_BOX, has_key: false }]);

	expect(screen.textContent).toContain('No key');
});

it('says a switched-off box by its switch, because off is a state and not a failure', async () => {
	const screen = await shown([{ ...A_BOX, enabled: false }]);

	const use = screen.querySelector('[role="switch"][aria-label="Use StashDB"]');
	expect(use?.getAttribute('aria-checked')).toBe('false');
	expect(screen.textContent).not.toContain('Turned off');
});

it('draws each record as a row of the pane, never a box of its own', () => {
	const css = compile(source, { filename: 'StashBoxes.svelte', css: 'external' }).css?.code ?? '';
	const record = [...css.matchAll(/([^{}]*)\{([^}]*)\}/g)]
		.filter((found) => /\.boxes\b[^,{]*> li\b/.test(found[1]) && !found[1].includes('+'))
		.map((found) => found[2])
		.join('');
	expect(record).toContain('padding-block');
	expect(record).not.toMatch(/border|radius/);
	expect(css).toMatch(/> li[^{]*\+ li[^{]*\{\s*border-block-start: 1px solid/);
});

it('offers the three boxes Sift has been checked against as a starting point', async () => {
	const screen = await shown([]);

	const names = [...screen.querySelectorAll('button')].map((one) => one.textContent?.trim());
	expect(names).toEqual(expect.arrayContaining(['StashDB', 'FansDB', 'PMVStash']));
});

it('says nothing is configured rather than drawing an empty list', async () => {
	const screen = await shown([]);

	expect(screen.textContent).toContain('No stash-boxes yet');
});

it('promises, in its own words, that nothing here is written to a stash-box', async () => {
	const screen = await shown();

	const said = (screen.textContent ?? '').replace(/\s+/g, ' ');
	expect(said).toContain('only reads from a stash-box');
	expect(said).toContain("It doesn't save anything to your library");
});

it('folds Add a stash-box once there is one, and draws it open while there is none', async () => {
	let screen = await shown();
	const fold = [...screen.querySelectorAll('details')].find(
		(one) => one.querySelector(':scope > summary')?.textContent?.trim() === 'Add a stash-box'
	);
	expect(fold, 'the form is folded under its name').toBeTruthy();
	expect(fold?.hasAttribute('open')).toBe(false);
	expect(fold?.textContent).toContain('Sift encrypts it.');

	screen.remove();
	screen = await shown([]);
	const summaries = [...screen.querySelectorAll('summary')].map((one) => one.textContent?.trim());
	expect(summaries).not.toContain('Add a stash-box');
	expect(screen.querySelector('input[type="password"]')).not.toBeNull();
});
