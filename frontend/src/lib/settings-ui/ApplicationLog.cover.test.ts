/* The Logs tab in the desktop app: filtering both logs, copying what is shown, and what is said
 * when part of a log was left out or could not be read. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { pressWithMouse } from '../../test-setup';
import ApplicationLog from './ApplicationLog.svelte';
import { COPY } from './Logs.search';

type LogPage = components['schemas']['LogPage'];

const mocks = vi.hoisted(() => ({ get: vi.fn(), shellLog: vi.fn(), copyText: vi.fn() }));

vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
vi.mock('$lib/bridge', async (original) => {
	const real = await original<typeof import('$lib/bridge')>();
	return {
		...real,
		bridge: {
			...real.bridge,
			canReadShellLog: () => true,
			canSaveLogArchive: () => true,
			shellLog: mocks.shellLog
		}
	};
});
vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copyText }));

/** One record as a log file holds it, `second` seconds into the same minute. */
const raw = (event: string, level: string, second: number, more: Record<string, string> = {}) => {
	const timestamp = new Date(Date.UTC(2026, 9, 3, 6, 0, second)).toISOString();
	return JSON.stringify({ event, level, timestamp, ...more });
};
const line = (text: string) => {
	const { event, level, timestamp } = JSON.parse(text);
	return { raw: text, event, level, at: timestamp };
};

const SCAN = raw('scan.done', 'error', 1);
const DRAG = raw('drag.started', 'info', 2, { file: 'harbor.mp4' });
const UPDATE = raw('update.failed', 'error', 3);

function library(lines: string[], over: Partial<LogPage> = {}): LogPage {
	return {
		lines: lines.map(line),
		path: 'C:\\Sift\\sift.log',
		size_bytes: 2048,
		present: true,
		searched_bytes: 0,
		whole: true,
		...over
	};
}
const app = (lines: string[]) => ({
	lines,
	path: 'C:\\Sift\\shell.log',
	size: 100,
	present: true
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(ApplicationLog, { target: host });
	await settle();
}

const events = () =>
	[...host.querySelectorAll('.line .what')].map((one) => one.textContent?.trim());

async function press(words: string) {
	const button = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes(words)
	);
	if (!button) throw new Error(`no button ${words}`);
	button.click();
	await settle();
}

async function show(level: string) {
	pressWithMouse(host.querySelector('.ui-select'));
	await settle();
	pressWithMouse(
		[...document.querySelectorAll('.ui-select-item')].find((one) =>
			one.textContent?.includes(level)
		)
	);
	await settle();
}

function type(words: string) {
	const box = host.querySelector<HTMLInputElement>(`[aria-label="${COPY.narrow}"]`)!;
	box.value = words;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

beforeEach(() => {
	vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
	mocks.get.mockResolvedValue(library([SCAN]));
	mocks.shellLog.mockResolvedValue(app([DRAG, UPDATE]));
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('filtering', () => {
	it('by level asks the library for it and leaves out quieter lines of the app', async () => {
		await draw();
		expect(events()).toEqual(['update.failed', 'drag.started', 'scan.done']);

		await show(COPY.levels.error);

		expect(mocks.get).toHaveBeenLastCalledWith('/logs', {
			query: { lines: '200', level: 'error', search: undefined }
		});
		expect(events()).toEqual(['update.failed', 'scan.done']);
		expect(host.textContent).toContain(COPY.appNarrowed(COPY.app));
	});

	it('by level leaves out a line of the app that carries no level', async () => {
		mocks.shellLog.mockResolvedValue(app(['a line that is no record', UPDATE]));
		await draw();
		expect(events()).toContain('a line that is no record');

		await show(COPY.levels.info);

		expect(events()).toEqual(['update.failed', 'scan.done']);
	});

	it('by words waits for the typing to pause, then reads what each line carries', async () => {
		mocks.shellLog.mockResolvedValue(app([DRAG, UPDATE, 'HARBOR without a record']));
		await draw();
		mocks.get.mockClear();
		mocks.get.mockResolvedValue(library([]));

		type('har');
		vi.advanceTimersByTime(299);
		type(' Harbor ');
		vi.advanceTimersByTime(299);
		expect(mocks.get).not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		await settle();

		expect(mocks.get).toHaveBeenCalledExactlyOnceWith('/logs', {
			query: { lines: '200', level: undefined, search: 'Harbor' }
		});
		expect(events().sort()).toEqual(['HARBOR without a record', 'drag.started']);
	});

	it('says when nothing matches, rather than that the log is empty', async () => {
		await draw();
		mocks.get.mockResolvedValue(library([]));

		type('lighthouse');
		vi.advanceTimersByTime(300);
		await settle();

		expect(host.textContent).toContain(COPY.noMatch);
		expect(host.textContent).not.toContain(COPY.empty);
	});

	it('says how much of the library log was searched where the search stopped early', async () => {
		await draw();
		expect(host.textContent).not.toContain('was searched');
		mocks.get.mockResolvedValue(library([SCAN], { whole: false, searched_bytes: 5_000_000 }));

		await show(COPY.levels.error);

		expect(host.textContent).toContain(COPY.partly('5.0 MB'));
	});
});

it('says the log is empty where neither log has a line', async () => {
	mocks.get.mockResolvedValue(library([]));
	mocks.shellLog.mockResolvedValue(app([]));

	await draw();

	expect(host.textContent).toContain(COPY.empty);
});

it('says how large each log is and where, in the unit that fits', async () => {
	mocks.get.mockResolvedValue(library([SCAN], { size_bytes: 3 * 1024 * 1024 }));

	await draw();

	const where = [...host.querySelectorAll('.where span')].map((one) => one.textContent);
	expect(where).toEqual([
		COPY.where(COPY.library, '3.1 MB', 'C:\\Sift\\sift.log'),
		COPY.where(COPY.app, '100 B', 'C:\\Sift\\shell.log')
	]);
});

it('says which log is cut short so both cover the same period', async () => {
	const many = Array.from({ length: 200 }, (_, at) => raw(`scan.${at}`, 'info', 10 + at));
	mocks.get.mockResolvedValue(library(many));
	mocks.shellLog.mockResolvedValue(app([DRAG, raw('drag.done', 'info', 100)]));

	await draw();

	expect(events()).toContain('drag.done');
	expect(events()).not.toContain('drag.started');
	expect(host.textContent).toContain(COPY.olderLeftOut(COPY.app));
});

it('says the library log is the one cut short where the app log is the longer', async () => {
	const many = Array.from({ length: 200 }, (_, at) => raw(`drag.${at}`, 'info', 10 + at));
	mocks.shellLog.mockResolvedValue(app(many));

	await draw();

	expect(events()).not.toContain('scan.done');
	expect(host.textContent).toContain(COPY.olderLeftOut(COPY.library));
});

describe('reading', () => {
	it('happens again on Refresh, and draws the lines written since', async () => {
		await draw();
		mocks.get.mockResolvedValue(library([SCAN, raw('scan.started', 'info', 9)]));

		await press(COPY.refresh);

		expect(events()).toEqual(['scan.started', 'update.failed', 'drag.started', 'scan.done']);
	});

	it('has its days in order, the newest day at the top', async () => {
		const on = (day: number, event: string) =>
			JSON.stringify({
				event,
				level: 'info',
				timestamp: new Date(Date.UTC(2025, 2, day, 12)).toISOString()
			});
		mocks.get.mockResolvedValue(library([on(3, 'a'), on(4, 'b'), on(5, 'c')]));
		mocks.shellLog.mockResolvedValue(app([on(4, 'd')]));

		await draw();

		const days = [...host.querySelectorAll('.day')].map((one) => one.textContent?.trim());
		expect(days).toEqual(['Mar 5, 2025', 'Mar 4, 2025', 'Mar 3, 2025']);
		expect(events()).toEqual(['c', 'd', 'b', 'a']);
	});

	it.each([
		['the reason the server gave', new ApiError(500, 'Error', 'The log file is locked.')],
		['a sentence of its own where the server gave none', new Error('down')]
	])('says %s when it fails', async (_what, error) => {
		mocks.get.mockRejectedValue(error);

		await draw();

		expect(host.textContent).toContain(
			error instanceof ApiError ? 'The log file is locked.' : COPY.cannotLoad
		);
		expect(host.querySelector('.line')).toBeNull();
	});
});

/* jsdom lays nothing out, so every line is given a height here and stands where the scroll puts it. */
describe('where the list stands', () => {
	const TALL = 20;
	const box = () => host.querySelector<HTMLElement>('.lines [data-scroll-area-viewport]')!;
	const numbered = (from: number, to: number) =>
		Array.from({ length: to - from }, (_, at) => raw(`line.${from + at}`, 'info', from + at));
	const topOf = (event: string) => events().indexOf(event) * TALL - box().scrollTop;

	beforeEach(async () => {
		vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
			this: Element
		) {
			const at = [...host.querySelectorAll('.line')].indexOf(this);
			return new DOMRect(0, at < 0 ? 0 : at * TALL - box().scrollTop, 100, TALL);
		});
		mocks.shellLog.mockResolvedValue(app([]));
		mocks.get.mockResolvedValue(library(numbered(0, 40)));
		await draw();
	});

	afterEach(() => vi.restoreAllMocks());

	it('stays on the lines being read when Refresh brings newer ones', async () => {
		box().scrollTop = 200;
		const before = topOf('line.29');
		mocks.get.mockResolvedValue(library(numbered(0, 45)));

		await press(COPY.refresh);

		expect(events()[0]).toBe('line.44');
		expect(topOf('line.29')).toBe(before);
	});

	it('shows the new lines on Refresh from the newest end', async () => {
		mocks.get.mockResolvedValue(library(numbered(0, 45)));

		await press(COPY.refresh);

		expect(box().scrollTop).toBe(0);
		expect(events()[0]).toBe('line.44');
	});

	it('goes to the oldest line kept where the ones being read are no longer in the list', async () => {
		Object.defineProperty(box(), 'scrollHeight', { value: 800 });
		box().scrollTop = 700;
		mocks.get.mockResolvedValue(library(numbered(30, 70)));

		await press(COPY.refresh);

		expect(box().scrollTop).toBe(800);
	});

	it('goes to the newest match when the level changes', async () => {
		box().scrollTop = 200;

		await show(COPY.levels.info);

		expect(box().scrollTop).toBe(0);
	});
});

describe('copying for a bug report', () => {
	it('hands over the lines as the files hold them, and says so for a moment', async () => {
		mocks.copyText.mockResolvedValue(true);
		await draw();

		await press(COPY.copy);

		expect(mocks.copyText).toHaveBeenCalledExactlyOnceWith([SCAN, DRAG, UPDATE].join('\n'));
		expect(host.querySelector('.doing')?.textContent).toContain(COPY.copied);
		vi.advanceTimersByTime(2000);
		flushSync();
		expect(host.querySelector('.doing')?.textContent).toContain(COPY.copy);
		expect(host.textContent).not.toContain(COPY.blocked);
	});

	it('says to copy by hand where the browser blocks it', async () => {
		mocks.copyText.mockResolvedValue(false);
		await draw();

		await press(COPY.copy);

		expect(host.textContent).toContain(COPY.blocked);
		expect(host.querySelector('.doing')?.textContent).not.toContain(COPY.copied);
	});
});
