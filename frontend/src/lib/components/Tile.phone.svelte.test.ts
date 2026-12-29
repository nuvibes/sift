/*
 * A tile on a phone is its picture: no corner marks, no heart and no score. What a mark said is in
 * the viewer. What is not a mark of status stays: a clip's length, where it was left, the tick of
 * a pick, and the one mark that says why a tile has no picture to open.
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import {
	ALWAYS,
	HIDDEN_MARK,
	O_COUNT_MARK,
	ON_HOVER,
	PINNED_MARK,
	SHARING_MARK,
	tileMarks,
	VIEWS_MARK
} from '$lib/grid/tile-marks.svelte';
import Tile from './Tile.svelte';
import tileSource from './Tile.svelte?raw';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const TOP = [PINNED_MARK, VIEWS_MARK, O_COUNT_MARK, SHARING_MARK, HIDDEN_MARK];

/* Every mark a tile can draw, on one file. */
const MARKED = {
	id: 'asset-1',
	media_type: 'video',
	duration_ms: 95_000,
	resume_ms: 30_000,
	pinned: true,
	views: 12,
	o_count: 3,
	hidden: true,
	hidden_here: true,
	shared: true
};

const controls = createRawSnippet<[string]>((id) => ({
	render: () => `<span class="planted">${id()}</span>`
}));

type TileProps = Parameters<typeof Tile>[1];

function render(props: Partial<TileProps> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(Tile, {
		target: host,
		props: {
			item: MARKED,
			width: 200,
			height: 200,
			thumbSrc: '/thumb',
			pinnable: true,
			controls,
			...props
		} as TileProps
	}) as Record<string, unknown>;
	flushSync();
}

beforeEach(() => {
	// The loudest answer: a mark drawn always is still not drawn on a phone.
	tileMarks.follow(Object.fromEntries(TOP.map((key) => [key, ALWAYS])));
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
	phoneWidth.yes = false;
	tileMarks.follow(Object.fromEntries(TOP.map((key) => [key, ON_HOVER])));
});

describe('a tile in a wide window', () => {
	it('draws its marks and its controls', () => {
		render();

		expect(host.querySelectorAll('.marks .mark')).toHaveLength(5);
		expect(host.querySelector('.marks .pinned')).not.toBeNull();
		expect(host.querySelectorAll('.marks .seen')).toHaveLength(2);
		expect(host.querySelector('.marks .vaulted')).not.toBeNull();
		expect(host.querySelector('.marks button[aria-label$="Open sharing"]')).not.toBeNull();
		expect(host.querySelector('.controls .planted')).not.toBeNull();
	});
});

describe('a tile on a phone', () => {
	it('draws no mark in its corner and no controls, whatever the account asked for', () => {
		phoneWidth.yes = true;
		render();

		expect(host.querySelector('.marks')).toBeNull();
		expect(host.querySelector('.mark')).toBeNull();
		expect(host.querySelector('.controls')).toBeNull();
		expect(host.querySelector('.planted')).toBeNull();
		// Nothing left in the frame to press but the picture.
		expect(host.querySelectorAll('button')).toHaveLength(1);
	});

	it('keeps the length of a clip and where it was left', () => {
		phoneWidth.yes = true;
		render();

		expect(host.querySelector('.duration')?.textContent?.trim()).toBe('1:35');
		expect(host.querySelector('.progress')).not.toBeNull();
	});

	it('keeps the tick of a pick', () => {
		phoneWidth.yes = true;
		render({ picked: true });

		expect(host.querySelector('.selected-check')).not.toBeNull();
		expect(host.querySelector('.ring')).not.toBeNull();
	});

	it('keeps the mark of a file Sift cannot reach, which says why the tile is empty', () => {
		phoneWidth.yes = true;
		render({ item: { ...MARKED, unreachable: true }, thumbSrc: undefined });

		expect(host.querySelector('.centre-mark .gone')).not.toBeNull();
		expect(host.querySelector('.marks')).toBeNull();
	});

	it('follows the window: the marks come back when it is wide again', () => {
		phoneWidth.yes = true;
		render();
		expect(host.querySelector('.marks')).toBeNull();

		phoneWidth.yes = false;
		flushSync();
		expect(host.querySelectorAll('.marks .mark')).toHaveLength(5);
		expect(host.querySelector('.controls .planted')).not.toBeNull();
	});

	it("has no rule left for a mark at a phone's width", () => {
		expect(tileSource).not.toContain('button.mark');
	});
});
