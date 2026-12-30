/* The line over a wall while files are imported: how many, a turning arc, and the time on a hover. */
import type { TaskRecord } from '$lib/jobs/standing';
import { glanceOf, noEnd, pageOf, passOf, range, record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { api } from '$lib/api/client';
import { CALCULATING_FIRST_FILES } from '$lib/jobs/calculating';
import { imports } from '$lib/library/imports.svelte';
import ImportingLine from './ImportingLine.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn(), pushState: vi.fn(), replaceState: vi.fn() }));

let drawn: Record<string, unknown>;

/** The page of tasks as the server answers it, with the Generate pass carrying this time. */
const answers = (ends: TaskRecord['ends']) =>
	vi.mocked(api.get).mockResolvedValue({
		...pageOf({
			generate: passOf('Generate', record({ state: 'working', running: 1, ends }))
		}),
		importing: { files: 12, asset_id: null, name: null }
	});
const settled = () => vi.advanceTimersByTimeAsync(1).then(() => flushSync());

const line = () => document.querySelector<HTMLElement>('.working')!;
const tip = () =>
	document.querySelector('[role="tooltip"]')?.textContent?.replace(/\s+/g, ' ').trim();

/** Point at one part of the line, and wait out the tooltip's delay. */
function pointAt(part: string) {
	line().dispatchEvent(new MouseEvent('pointerenter'));
	line()
		.querySelector(part)!
		.dispatchEvent(new MouseEvent('pointermove', { bubbles: true }));
	vi.advanceTimersByTime(400);
	flushSync();
}

beforeEach(() => {
	vi.useFakeTimers();
	vi.spyOn(api, 'get').mockReturnValue(new Promise(() => undefined));
	imports.arriving = 12;
	drawn = mount(ImportingLine, { target: document.body });
	flushSync();
});

afterEach(() => {
	void unmount(drawn);
	imports.arriving = 0;
	imports.stop();
	imports.tasks = null;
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

	it('asks nothing while it counts down, and leaves with the import', () => {
		const said = () => document.querySelector('.working a')?.textContent?.trim();
		const seen: unknown[] = [];
		for (const files of [60, 31, 1, 0]) {
			const one = files === 1 ? { asset_id: 'file-1', name: 'clip.mp4' } : {};
			imports.told(glanceOf({ importing: { files, asset_id: null, name: null, ...one } }));
			imports.heardJobs();
			flushSync();
			seen.push(said());
		}
		expect(seen).toEqual(['60 files', '31 files', 'clip.mp4', undefined]);
		vi.advanceTimersByTime(60_000);
		expect(api.get).not.toHaveBeenCalled();
	});

	it.each(['.spinner', '.what'])(
		'says how many and how long at %s, reading the tasks only while pointed at',
		async (part) => {
			answers(range(900, 2100));
			expect(api.get).not.toHaveBeenCalled();
			pointAt(part);
			await settled();
			expect(tip()).toBe('Importing 12 files. About 15 to 35 minutes left.');
			expect(vi.mocked(api.get).mock.calls).toEqual([['/jobs']]);

			line().dispatchEvent(new MouseEvent('pointerleave'));
			for (let second = 0; second < 30; second += 1) {
				imports.told(glanceOf({ importing: { files: 12, asset_id: null, name: null } }));
				imports.heardJobs();
				await vi.advanceTimersByTimeAsync(1000);
			}
			expect(api.get, 'the tasks were read with nobody pointing').toHaveBeenCalledTimes(1);
		}
	);

	it('says the count alone until the tasks are read, then why there is no time', async () => {
		let answer: (page: unknown) => void = () => undefined;
		vi.mocked(api.get).mockReturnValue(new Promise((resolve) => (answer = resolve)));
		pointAt('.what');
		expect(tip()).toBe('Importing 12 files');
		answer({
			...pageOf({
				generate: passOf(
					'Generate',
					record({ state: 'working', running: 1, ends: noEnd('first_files') })
				)
			}),
			importing: { files: 12, asset_id: null, name: null }
		});
		await settled();
		expect(tip()).toBe(`Importing 12 files. ${CALCULATING_FIRST_FILES}.`);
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
