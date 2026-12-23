/* What Sift is waiting on right now, and the figures as text for a bug report. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { ServerHealth } from '$lib/shell/health';

const mocks = vi.hoisted(() => ({ copyText: vi.fn() }));
vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copyText }));

import KeepingUp from './KeepingUp.svelte';
import { COPY } from './Performance.search';

function health(over: Partial<ServerHealth> = {}): ServerHealth {
	return {
		confinement: null,
		loop: { worstLagSeconds: 0.02, heldCount: 0 },
		threads: { worstWaitSeconds: 0.5, fullCount: 1, waitingSeconds: 0 },
		database: {
			worstWaitSeconds: 1.25,
			fullCount: 3,
			waitingSeconds: 0,
			readers: 4,
			pointReadsInline: true,
			pointReadMicroseconds: 20,
			sweeping: null
		},
		queue: { worstSeconds: 0, latestSeconds: 0, overCount: 0 },
		work: [{ stage: 'thumbnails', runs: 1200, totalMs: 3400, worstMs: 90 }],
		widest: [{ read: 'select id from asset', widestRows: 900, runs: 12, totalRows: 4500 }],
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

async function draw(of: ServerHealth): Promise<void> {
	drawn = mount(KeepingUp, { target: host, props: { health: of, selfTest: null } });
	await settle();
}

const verdict = () => host.querySelector('[data-testid="keeping-up-verdict"]')?.textContent?.trim();
const copy = () =>
	host.querySelector<HTMLButtonElement>(`button[aria-label="${COPY.report.copyLabel}"]`);
/** The glyph on the button: a tick only once the figures are on the clipboard. */
const glyph = () => copy()?.querySelector('[aria-hidden="true"]')?.outerHTML;

it('names the longest of several things waiting right now, over anything in the past', async () => {
	const base = health();
	await draw({
		...base,
		threads: { worstWaitSeconds: 9, fullCount: 5, waitingSeconds: 0.4 },
		database: { ...base.database!, waitingSeconds: 2.3 },
		queue: { worstSeconds: 0, latestSeconds: 1.1, overCount: 0 }
	});
	expect(verdict()).toBe(COPY.keepingUp.now.database('2.3 seconds'));
	expect(host.textContent).toContain(COPY.keepingUp.busyHelp);
});

it('copies every figure as a table, and shows a tick only for a moment', async () => {
	vi.useFakeTimers();
	mocks.copyText.mockResolvedValue(true);
	await draw(health());
	const offered = glyph();
	expect(offered).toBeTruthy();

	copy()?.click();
	await settle();

	expect(mocks.copyText).toHaveBeenCalledExactlyOnceWith(
		[
			'What\tLongest\tTimes\tRight now',
			'Sift itself\tunder a tenth of a second\t0\t',
			'Video and file work\t0.5 seconds\t1\tunder a tenth of a second',
			'Screens reading the database\t1.3 seconds\t3\tunder a tenth of a second',
			'Work waiting for Sift\tunder a tenth of a second\t0\tunder a tenth of a second',
			'',
			'Work\tTimes\tTotal\tSlowest',
			'thumbnails\t1200\t3400\t90',
			'',
			'Read\tMost rows in one read\tTimes\tTotal',
			'select id from asset\t900\t12\t4500'
		].join('\n')
	);
	expect(glyph()).not.toBe(offered);

	vi.advanceTimersByTime(2000);
	flushSync();
	expect(glyph()).toBe(offered);
});

it('shows no tick when the clipboard refuses', async () => {
	mocks.copyText.mockResolvedValue(false);
	await draw(health());
	const offered = glyph();

	copy()?.click();
	await settle();

	expect(mocks.copyText).toHaveBeenCalledOnce();
	expect(offered).toBeTruthy();
	expect(glyph()).toBe(offered);
});
