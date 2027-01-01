import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { beforeEach, describe, expect, it } from 'vitest';

import CARRIED from '$lib/theme/carried-faces.json';
import {
	BASES,
	BODY_FACES,
	DEFAULT_CHOICE,
	DISPLAY_FACES,
	MIRROR_KEY,
	read
} from '$lib/theme/theme.svelte';

const BOOT = resolve(
	dirname(fileURLToPath(import.meta.url)),
	'..',
	'..',
	'..',
	'static',
	'theme-boot.js'
);
const SRC = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const styles = readFileSync(resolve(SRC, 'app.css'), 'utf8');
const pageHtml = readFileSync(resolve(SRC, 'app.html'), 'utf8');

const canvasOf = (base: string) =>
	new RegExp(`^\\[data-base='${base}'\\] \\{[^}]*?--p-bg: ([^;]+);`, 'm').exec(styles)?.[1];

const source = () => readFileSync(BOOT, 'utf8');

const boot = () => new Function(source())();

const stamped = () => ({
	faceDisplay: document.documentElement.getAttribute('data-face-display'),
	faceBody: document.documentElement.getAttribute('data-face-body')
});

beforeEach(() => {
	localStorage.clear();
	for (const part of ['base', 'accent', 'face-display', 'face-body']) {
		document.documentElement.removeAttribute(`data-${part}`);
	}
});

describe('the table written into the boot script', () => {
	it('is the one the store reads, not a copy of it', () => {
		const block = /\/\/ BEGIN carried faces[^\n]*\n([\s\S]*?)\/\/ END carried faces/.exec(source());
		expect(block, 'no carried faces block in static/theme-boot.js').not.toBeNull();
		const written = new Function(`${block![1]}; return carried;`)();
		expect(written, 'run `npm run fonts` to write the table again').toEqual({
			display: CARRIED.display,
			body: CARRIED.body
		});
	});

	it('names only faces the menus offer', () => {
		for (const face of Object.values(CARRIED.display)) expect(DISPLAY_FACES).toContain(face);
		for (const face of Object.values(CARRIED.body)) expect(BODY_FACES).toContain(face);
	});
});

describe('the first frame', () => {
	it.each([
		[{ faceDisplay: 'grotesk', faceBody: 'grotesk' }, 'space-grotesk', 'inter'],
		[{ faceDisplay: 'geist', faceBody: 'archivo' }, 'geist-mono', 'instrument-sans'],
		[{ face: 'manrope' }, 'manrope', 'public-sans'],
		[{ faceDisplay: 'space-grotesk', faceBody: 'dm-sans' }, 'space-grotesk', 'dm-sans']
	])('paints %j as the faces it meant', (stored, display, body) => {
		localStorage.setItem(MIRROR_KEY, JSON.stringify(stored));

		boot();

		expect(stamped()).toEqual({ faceDisplay: display, faceBody: body });
		expect({ faceDisplay: read().faceDisplay, faceBody: read().faceBody }).toEqual(stamped());
	});
});

describe("the browser's own bar", () => {
	const bar = () => document.querySelector('meta[name="theme-color"]')?.getAttribute('content');

	beforeEach(() => {
		document.head.innerHTML = '<meta name="theme-color" content="unset" />';
	});

	it('starts in the default canvas colour, in the page itself', () => {
		const written = /<meta name="theme-color" content="([^"]+)"/.exec(pageHtml)?.[1];

		expect(written).toBeTruthy();
		expect(written).toBe(canvasOf(DEFAULT_CHOICE.base));
	});

	it('stands above the script that moves it', () => {
		expect(pageHtml.indexOf('name="theme-color"')).toBeLessThan(
			pageHtml.indexOf('src="/theme-boot.js"')
		);
	});

	it.each([...BASES])('takes the canvas of %s before the first paint', (base) => {
		localStorage.setItem(MIRROR_KEY, JSON.stringify({ base }));

		boot();

		expect(canvasOf(base)).toBeTruthy();
		expect(bar(), 'run `npm run fonts` to write the table again').toBe(canvasOf(base));
	});

	it('is left alone by a base no stylesheet names', () => {
		localStorage.setItem(MIRROR_KEY, JSON.stringify({ base: 'constructor' }));

		boot();

		expect(bar()).toBe('unset');
	});
});
