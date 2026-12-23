import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import {
	ALWAYS,
	DURATION_MARK,
	FAVORITE_MARK,
	GIF_MARK,
	ON_HOVER,
	RATING_MARK,
	tileMarks
} from '$lib/grid/tile-marks.svelte';
import type { SettingsPanel } from './panel.svelte';
import TileMarksPicture from './TileMarksPicture.svelte';

const declarations = {
	entry: (key: string) => ({ key, label: `mark ${key}`, help: `what ${key} shows` })
} as unknown as SettingsPanel;

let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	vi.spyOn(tileMarks, 'answer').mockReturnValue(ALWAYS);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

function draw(): void {
	drawn = mount(TileMarksPicture, { target: document.body, props: { declarations } }) as Record<
		string,
		unknown
	>;
	flushSync();
}

const mark = (key: string) => document.getElementById(key)!;

describe('the marks off the top row', () => {
	it.each([FAVORITE_MARK, RATING_MARK, GIF_MARK, DURATION_MARK])(
		'%s changes its own answer on a press',
		(key) => {
			const set = vi.spyOn(tileMarks, 'set').mockResolvedValue();
			draw();

			mark(key).click();

			expect(set).toHaveBeenCalledExactlyOnceWith(key, ON_HOVER);
		}
	);

	it("explains a mark in its setting's own words when pointed at", async () => {
		draw();

		mark(RATING_MARK).dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));

		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe(
				`mark ${RATING_MARK}: what ${RATING_MARK} shows`
			);
		});
	});
});
