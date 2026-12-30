/* The line over a wall while files are imported: how many, a turning arc, and the time on a hover. */
import type { TaskRecord } from '$lib/jobs/standing';
import { noEnd, passOf, range, record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { api } from '$lib/api/client';
import { CALCULATING_FIRST_FILES } from '$lib/jobs/calculating';
import { imports } from '$lib/library/imports.svelte';
import ImportingLine from './ImportingLine.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn(), pushState: vi.fn(), replaceState: vi.fn() }));

let drawn: Record<string, unknown>;

/** The queue's page, with the Generate pass carrying this time. */
function reading(ends: TaskRecord['ends']) {
	imports.page = {
		jobs: [],
		housekeeping: [],
		families: {
			generate: passOf('Generate', record({ state: 'working', running: 1, ends }))
		}
	} as unknown as typeof imports.page;
}

const line = () => document.querySelector<HTMLElement>('.working')!;
const tip = () =>
	document.querySelector('[role="tooltip"]')?.textContent?.replace(/\s+/g, ' ').trim();

/** Point at one part of the line, and wait out the tooltip's delay. */
function pointAt(part: string) {
	line()
		.querySelector(part)!
		.dispatchEvent(new MouseEvent('pointermove', { bubbles: true }));
	vi.advanceTimersByTime(400);
	flushSync();
}

beforeEach(() => {
	vi.useFakeTimers();
	vi.spyOn(api, 'get');
	imports.arriving = 12;
	drawn = mount(ImportingLine, { target: document.body });
	flushSync();
});

afterEach(() => {
	void unmount(drawn);
	imports.arriving = 0;
	imports.arrivingWhole = true;
	imports.page = null;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.restoreAllMocks();
});

describe('the importing line', () => {
	it('draws the arc and the import icon, and its count opens the tasks it counts', () => {
		expect(line().querySelector('.turning .spinner.size-10')).not.toBeNull();
		expect(line().querySelector('.icon')).not.toBeNull();
		expect(line().querySelector('.pip')).toBeNull();
		const count = line().querySelector('a')!;
		expect(count.textContent?.trim()).toBe('12 files');
		expect(count.getAttribute('href')).toBe('/settings/tasks?show=now');
	});

	it.each(['.spinner', '.what'])('says how many and how long at %s, and reads nothing', (part) => {
		reading(range(900, 2100));
		pointAt(part);
		expect(tip()).toBe('Importing 12 files. About 15 to 35 minutes left.');
		expect(api.get).not.toHaveBeenCalled();
	});

	it('says why there is no time, and the count alone before the tasks are read', () => {
		pointAt('.what');
		expect(tip()).toBe('Importing 12 files');
		reading(noEnd('first_files'));
		flushSync();
		expect(tip()).toBe(`Importing 12 files. ${CALCULATING_FIRST_FILES}.`);
	});

	it('never gives a part of the count as the whole', () => {
		imports.arrivingWhole = false;
		flushSync();
		pointAt('.what');
		expect(line().querySelector('a')!.textContent?.trim()).toBe('files');
		expect(tip()).toBe('Importing at least 12 files');
	});

	it('opens for the keyboard, on the link', () => {
		const link = line().querySelector('a')!;
		vi.spyOn(link, 'matches').mockReturnValue(true);
		link.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
		vi.advanceTimersByTime(10);
		flushSync();
		expect(tip()).toBe('Importing 12 files');
	});
});
