/*
 * The mark on a face Sift is asking about: one glyph, in the accent. A face with a name wears none,
 * whoever gave the name, so the question is the only mark there is.
 */
import { readFileSync } from 'node:fs';

import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import FaceMark from './FaceMark.svelte';
import codepoints from '$lib/generated/icon-codepoints.json';

const source = readFileSync('src/lib/components/common/FaceMark.svelte', 'utf8');

let drawn: Record<string, unknown> | null = null;
let host: HTMLElement | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

function draw(props: { decorative?: boolean } = {}): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FaceMark, { target: host, props }) as Record<string, unknown>;
	flushSync();
	return host;
}

it('says the question in the words every faces screen uses, or nothing where its card says it', () => {
	const icon = draw().querySelector('.icon');
	expect(icon?.getAttribute('aria-label')).toBe('Needs your input');
	expect(icon?.textContent).toBe(String.fromCodePoint(parseInt(codepoints.help, 16)));
	if (drawn) unmount(drawn);
	host?.remove();

	const quiet = draw({ decorative: true });
	expect(quiet.querySelector('.face-mark')?.getAttribute('aria-hidden')).toBe('true');
	expect(quiet.querySelector('.icon')?.getAttribute('aria-label')).toBeNull();
});

it('draws the glyph in the accent with nothing filled behind it', () => {
	const style = source.slice(source.indexOf('<style>'));
	expect(style).toContain('color: var(--sift-accent-text);');
	expect(style).not.toMatch(/background|border-radius/);
});
