/* A wall brought up to date by work that finishes, and a placeholder that goes once its file can
 * be drawn. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type Component } from 'svelte';
import { capture } from '$lib/capture/capture.svelte';
import { imports } from '$lib/library/imports.svelte';
import { WallCatchUp } from './wall-catch-up.svelte';

let drawn: Record<string, unknown> | null = null;
let land: () => void = () => {};
const loadAt = vi.fn();

beforeEach(() => {
	loadAt.mockImplementation(() => new Promise<void>((done) => (land = done)));
	const parts = {
		grid: {
			reading: false,
			loading: false,
			fromStart: false,
			joins: false,
			items: [{ id: 'a1' }],
			rows: [],
			offset: 40,
			loadAt
		},
		order: { byMeaning: false, fullQuery: { q: 'reed' } },
		source: () => ({ anchored: true }),
		media: () => ({ onScreen: new Set(), rearm: vi.fn() }),
		reader: { row: () => 0, still: true, waiting: false, tooMany: false, picking: () => false },
		shown: { view: { top: 0 }, height: 900 },
		remember: vi.fn()
	};
	// A wall makes one as it is set up, so its effects have an owner here too.
	const Wall = (() => {
		new WallCatchUp(parts as unknown as ConstructorParameters<typeof WallCatchUp>[0]);
		return {};
	}) as unknown as Component;
	drawn = mount(Wall, { target: document.body }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	capture.imports = [];
	vi.restoreAllMocks();
	loadAt.mockReset();
});

it('reads the page again, where it is, when work finishes, and not on arrival', () => {
	expect(loadAt).not.toHaveBeenCalled();

	imports.settled += 1;
	flushSync();

	expect(loadAt.mock.calls).toEqual([
		[{ q: 'reed' }, { from: 'a1', near: 40 }, { quiet: true, fetches: false, taken: false }]
	]);
});

it('keeps a placeholder until the page with its file has been read, and the others after it', async () => {
	vi.spyOn(imports, 'landed').mockImplementation((id) => id === 'j1');
	capture.imports = [
		{ id: 'j1', name: 'reed.mp4' },
		{ id: 'j2', name: 'dune.mp4' }
	];

	imports.pulse += 1;
	flushSync();
	expect(loadAt).toHaveBeenCalledTimes(1);
	expect(capture.imports.map((one) => one.id)).toEqual(['j1', 'j2']);

	land();
	for (let turn = 0; turn < 4; turn += 1) await tick();

	expect(capture.imports.map((one) => one.id)).toEqual(['j2']);
});
