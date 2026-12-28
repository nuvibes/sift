// SPDX-License-Identifier: AGPL-3.0-or-later
/* Record something slow: starting and stopping, what the verdict says, the longest requests and
 * statements a few at a time, saving it as a file, and the earlier recordings. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';

const downloaded = vi.hoisted(() => [] as string[]);
const said = vi.hoisted(() => [] as unknown[][]);

vi.mock('$lib/capture/copy-out', () => ({
	triggerDownload: (_src: string, name: string) => downloaded.push(name)
}));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: (...args: unknown[]) => said.push(args) }
}));

import { api } from '$lib/api/client';
import { FIRST_FEW } from '$lib/components/common/first-few';
import { recorder, type RecorderState, type Recording } from '$lib/diagnosis/recording.svelte';
import { session } from '$lib/shell/session.svelte';
import Recorder from './Recorder.svelte';
import { COPY } from './Recorder.search';

const request = (n: number) => ({
	route: `/assets/${n}`,
	total_ms: 2500 - n,
	network_ms: 100,
	server_ms: 900,
	database_ms: 300,
	database_wait_ms: 200
});

const statement = (n: number) => ({
	statement: `read ${n}`,
	runs: n === 0 ? 1 : 1200,
	over_budget: n === 0 ? 0 : 3,
	worst_ms: 40
});

const sample = (at: number, sift: number | null) => ({
	at_ms: at * 1000,
	processor_sift: sift,
	processor_others: 10
});

const recording = (over: object = {}): Recording =>
	({
		id: 'rec1',
		waited_ms: 5000,
		explained_share: 0.82,
		not_explained: null,
		settle: null,
		notes: [],
		findings: [
			{
				name: 'database',
				headline: 'The database held it up',
				figure: '4.1 seconds',
				share: 0.8,
				context: 'Most of the wait was one read',
				at_the_same_time: true,
				link: null
			}
		],
		requests: [],
		statements: [],
		samples: [],
		...over
	}) as unknown as Recording;

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function open(state: Partial<RecorderState> = {}, shown: Recording | null = null) {
	recorder.state = { running: null, kept: [], ...state } as RecorderState;
	recorder.shown = shown;
	mounted = mount(Recorder, { target: host });
	flushSync();
}

const button = (name: string) =>
	[...host.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === name
	);
const rows = (label: string) => [...host.querySelectorAll(`ul[aria-label="${label}"] > li`)];

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
	session.viewer = { role: 'admin' } as never;
	recorder.mine = null;
	recorder.failed = false;
	recorder.unread = false;
	vi.spyOn(recorder, 'load').mockResolvedValue(undefined);
	vi.spyOn(recorder, 'start').mockResolvedValue(undefined);
	vi.spyOn(recorder, 'stop').mockResolvedValue(undefined);
	vi.spyOn(recorder, 'open').mockResolvedValue(undefined);
	downloaded.length = 0;
	said.length = 0;
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host.remove();
	recorder.state = null;
	recorder.shown = null;
	session.viewer = undefined;
	vi.restoreAllMocks();
});

describe('starting and stopping', () => {
	it('reads where the recorder stands, and starts on the press', () => {
		open();
		expect(recorder.load).toHaveBeenCalledTimes(1);
		expect(button(COPY.stop)).toBeUndefined();
		button(COPY.start)!.click();
		expect(recorder.start).toHaveBeenCalledTimes(1);
	});

	it('stops the one that is running, and says when another browser started it', () => {
		open({ running: { id: 'rec1' } as never });
		expect(words(host)).toContain(COPY.elsewhere);
		button(COPY.stop)!.click();
		expect(recorder.stop).toHaveBeenCalledTimes(1);

		recorder.mine = 'rec1';
		flushSync();
		expect(words(host)).not.toContain(COPY.elsewhere);
	});

	it('says when a press did not work', () => {
		recorder.failed = true;
		open();
		expect(words(host)).toContain(COPY.cannotStart);
		expect(words(host)).not.toContain(COPY.cannotLoad);
	});

	it('says when the recorder could not be read, in its own words', () => {
		recorder.unread = true;
		open();
		expect(words(host)).toContain(COPY.cannotLoad);
		expect(words(host)).not.toContain(COPY.cannotStart);
	});

	it('is not drawn for anybody but an admin', () => {
		session.viewer = { role: 'guest' } as never;
		open();
		expect(words(host)).toBe('');
		expect(recorder.load).not.toHaveBeenCalled();
	});
});

describe('the verdict', () => {
	it('says what held it up, by how much, and how much is explained', () => {
		open({}, recording({ notes: ['The recording was cut short'] }));
		const text = words(host);
		expect(text).toContain('The database held it up');
		expect(text).toContain(COPY.share(80));
		expect(text).toContain(COPY.sameTime);
		expect(text).toContain(COPY.explained(82));
		expect(text).toContain('The recording was cut short');
	});

	it('says what it cannot explain, with what would settle it', () => {
		open(
			{},
			recording({
				findings: [],
				waited_ms: 0,
				not_explained: 'Nothing recorded was slow.',
				settle: 'Record it again.'
			})
		);
		expect(words(host)).toContain('Nothing recorded was slow. Record it again.');
		expect(words(host)).not.toContain('of the wait');
	});

	it('leads to the setting that would help', () => {
		const link = { section: 'performance', setting: null };
		open({}, recording({ findings: [{ ...recording().findings[0], share: 0, link }] }));
		expect(words(host)).toContain(COPY.open.performance);
		expect(words(host)).not.toContain(COPY.share(0));
	});

	it('draws the longest requests and statements a first few at a time', () => {
		const many = Array.from({ length: FIRST_FEW + 2 }, (_, n) => n);
		open({}, recording({ requests: many.map(request), statements: many.map(statement) }));

		expect(rows(COPY.requests)).toHaveLength(FIRST_FEW);
		expect(words(rows(COPY.requests)[0])).toContain('/assets/0');
		expect(words(rows(COPY.requests)[0])).toContain('2.5 seconds');
		expect(words(rows(COPY.statements)[0])).toContain('1 run');
		expect(words(rows(COPY.statements)[1])).toContain('1,200 runs, 3 slower than Sift allows');
		expect(words(rows(COPY.statements)[1])).toContain('40 ms');

		const more = [...host.querySelectorAll('button')].filter((one) => words(one).includes('more'));
		expect(more).toHaveLength(2);
		more[0].click();
		flushSync();
		expect(rows(COPY.requests)).toHaveLength(FIRST_FEW + 2);
		expect(rows(COPY.statements)).toHaveLength(FIRST_FEW);
	});

	it('draws the processor only where it was sampled', () => {
		open({}, recording({ samples: [sample(0, null)] }));
		expect(words(host)).not.toContain(COPY.loadHelp);
		recorder.shown = recording({
			samples: Array.from({ length: 130 }, (_, at) => sample(at, 20))
		});
		flushSync();
		expect(words(host)).toContain(COPY.loadHelp);
	});

	it("draws the system's share beside Sift's and the other programs'", () => {
		const drawn = () =>
			new Set(
				[...host.querySelectorAll('[data-series]')].map((one) => one.getAttribute('data-series'))
			);
		open({}, recording({ samples: [{ ...sample(0, 20), processor_system: 30 }, sample(1, 20)] }));
		expect(drawn()).toEqual(new Set(['sift', 'system', 'others']));
		expect(words(host)).toContain(COPY.system);

		/* A recording made before Sift kept it. */
		recorder.shown = recording({ id: 'rec2', samples: [sample(0, 20)] });
		flushSync();
		expect(drawn()).toEqual(new Set(['sift', 'others']));
	});
});

describe('keeping a recording', () => {
	it('saves it as a file, and says where it went', async () => {
		const got = vi.spyOn(api, 'get').mockResolvedValue(new Blob(['{}']) as never);
		Object.assign(URL, { createObjectURL: () => 'blob:it', revokeObjectURL: () => {} });
		open({}, recording());

		button(COPY.save)!.click();
		await vi.waitFor(() => expect(said).toHaveLength(1));

		expect(got).toHaveBeenCalledWith('/diagnosis/rec1/export', { asBlob: true });
		expect(downloaded).toEqual([COPY.fileName]);
		expect(said[0]).toEqual([COPY.saved, { tone: 'success' }]);
	});

	it('says so when it could not be saved', async () => {
		vi.spyOn(api, 'get').mockRejectedValue(new Error('no'));
		open({}, recording());
		button(COPY.save)!.click();
		await vi.waitFor(() =>
			expect(said).toEqual([[COPY.cannotSave, { tone: 'error', failure: expect.anything() }]])
		);
		expect(downloaded).toEqual([]);
	});

	it('lists the earlier ones, each opened by its own button', () => {
		open({
			kept: [
				{ id: 'old1', headline: 'The disk held it up', started_at: '2026-01-05T09:04:00Z' },
				{ id: 'old2', headline: 'Nothing was slow', started_at: '2026-01-04T09:04:00Z' }
			] as never
		});
		expect(rows(COPY.kept)).toHaveLength(2);
		expect(words(rows(COPY.kept)[1])).toContain('Nothing was slow');
		rows(COPY.kept)[1].querySelector('button')!.click();
		expect(recorder.open).toHaveBeenCalledWith('old2');
	});
});
