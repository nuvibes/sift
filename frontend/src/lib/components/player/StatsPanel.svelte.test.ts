import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import StatsPanel from './StatsPanel.svelte';

const COPIED = vi.fn(async (_text: string) => true);
vi.mock('$lib/shell/clipboard', () => ({ copyText: (text: string) => COPIED(text) }));

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

beforeEach(() => {
	COPIED.mockClear();
	COPIED.mockResolvedValue(true);
	host = document.createElement('div');
	document.body.appendChild(host);
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
});

function drawIt() {
	instance = mount(StatsPanel, {
		target: host,
		props: {
			file: {
				width: 1600,
				height: 900,
				container: 'jpg',
				size_bytes: 204800,
				vcodec: null,
				acodec: null,
				fps: null,
				bit_depth: 8
			},
			position: 0,
			duration: 0,
			still: true,
			kind: 'Photo',
			source: 'Everything',
			state: 'Showing'
		}
	});
	flushSync();
}

function copy(): void {
	const control = host.ownerDocument.querySelector('.stats button');
	if (!(control instanceof HTMLElement)) throw new Error('there is no Copy control on the panel');
	control.click();
	flushSync();
}

describe('copying the readings', () => {
	it('hands over every line the panel is drawing, in the order it draws them', async () => {
		drawIt();

		copy();
		await Promise.resolve();

		expect(COPIED).toHaveBeenCalledTimes(1);
		const text = COPIED.mock.calls[0][0];
		expect(text.split('\n')).toEqual([
			'Aspect ratio: 16:9',
			'Bit depth: 8-bit',
			'Container: jpg',
			'Dimensions: 1600 x 900',
			'Kind: Photo',
			'Size on disk: 205 kB',
			'Source: Everything',
			'State: Showing'
		]);
	});

	it('says so on the control once it has landed, and then goes back to its name', async () => {
		vi.useFakeTimers();
		drawIt();
		const mark = () => host.ownerDocument.querySelector('.stats button')?.textContent ?? '';
		const resting = mark();

		copy();
		await Promise.resolve();
		flushSync();
		expect(mark(), 'the control said nothing about the press').not.toBe(resting);

		await vi.advanceTimersByTimeAsync(2000);
		flushSync();
		expect(mark(), 'and it stayed said').toBe(resting);
		vi.useRealTimers();
	});
});

describe('where the Copy control sits', () => {
	it('is under the readings, not above them', () => {
		drawIt();

		const panel = host.ownerDocument.querySelector('.stats');
		const readings = panel?.querySelector('.foot')?.previousElementSibling;
		const control = panel?.querySelector('.foot button');

		expect(control).not.toBeNull();
		expect(readings).not.toBeNull();
		expect(readings?.querySelector('button')).toBeNull();
	});

	it('starts its line rather than ending it', () => {
		drawIt();

		expect(host.ownerDocument.querySelector('.stats .foot')).not.toBeNull();
		const here = dirname(fileURLToPath(import.meta.url));
		const source = readFileSync(join(here, 'StatsPanel.svelte'), 'utf8').replace(/\t/g, '');
		expect(source).toContain('.foot {\ndisplay: flex;\njustify-content: flex-start;\n}');
	});
});

describe('a panel on a picture smaller than it', () => {
	const here = dirname(fileURLToPath(import.meta.url));
	const source = readFileSync(join(here, 'StatsPanel.svelte'), 'utf8');

	it('is never wider or taller than the picture less its inset', () => {
		expect(source).toMatch(
			/^\s*max-inline-size: min\(280px, calc\(100% - 2 \* var\(--space-3\)\)\);$/m
		);
		expect(source).toMatch(/^\s*max-block-size: calc\(100% - 2 \* var\(--space-3\)\);$/m);
		expect(source).toMatch(/^\s*grid-template-rows: minmax\(0, 1fr\) auto;$/m);
	});

	it('scrolls its readings rather than clipping them, and keeps the control outside the scroll', () => {
		drawIt();

		const panel = host.ownerDocument.querySelector('.stats');
		const region = panel?.querySelector('.scroll-root');
		expect(region, 'the readings are not in a scrolling region').not.toBeNull();
		expect(region?.querySelector('dl, [role="list"], div')).not.toBeNull();
		expect(region?.contains(panel?.querySelector('.foot') ?? null)).toBe(false);
	});
});
