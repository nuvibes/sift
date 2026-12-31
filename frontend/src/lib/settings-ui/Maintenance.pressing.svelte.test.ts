// SPDX-License-Identifier: AGPL-3.0-or-later
/* Maintenance through its real store: what each press asks for, what is asked first, and what the
 * row says afterwards. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: vi.fn(async () => [])
}));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import Maintenance from './Maintenance.svelte';
import { COPY } from './Maintenance.search';
import { formatBytes } from './maintenance-state.svelte';

const row = (over: object = {}) => ({
	name: 'orphans',
	title: 'Orphaned thumbnails',
	detail: 'Left behind.',
	lost: 'Nothing you can see.',
	noun: 'thumbnail',
	nouns: 'thumbnails',
	count: 4,
	frees_bytes: 2_000_000,
	places: [{ name: 'Pictures', count: 4 }],
	job: null,
	running: false,
	stale: false,
	surveyed_at: null,
	...over
});

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
let tidy: { leftovers: object[]; surveying: boolean };
let counts: { thumbnails: number | null; previews: number | null };
let answers: Record<string, object>;

beforeEach(() => {
	tidy = { leftovers: [row()], surveying: false };
	counts = { thumbnails: 1200, previews: 3 };
	answers = {};
	vi.spyOn(api, 'get').mockImplementation((async (path: string) => {
		if (path === '/tidy') return tidy;
		const total = path === '/jobs/rebuild-thumbnails' ? counts.thumbnails : counts.previews;
		if (path.startsWith('/jobs/rebuild-')) {
			if (total === null) throw new Error('no');
			return { total };
		}
		return { jobs: [], total: 0 };
	}) as never);
	vi.spyOn(api, 'post').mockImplementation((async (path: string) => answers[path] ?? {}) as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 14; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(Maintenance, { target: host });
	await settle();
}

const buttons = (label: string, within: ParentNode = host) =>
	[...within.querySelectorAll<HTMLButtonElement>('button')].filter(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);
async function press(label: string, at = 0): Promise<void> {
	buttons(label)[at].click();
	await settle();
}
const dialog = () => document.querySelector('[role="alertdialog"], [role="dialog"]')!;
async function agree(label: string): Promise<void> {
	buttons(label, dialog())[0].click();
	await settle();
}
const posted = () => vi.mocked(api.post).mock.calls.map(([path]) => path);

describe('deleting what was left behind', () => {
	it('names the count, what it frees and what is lost before it deletes, then says how many went', async () => {
		answers['/tidy/orphans'] = {
			leftovers: [row({ count: 0, frees_bytes: 0 })],
			surveying: false,
			removed: 4,
			queued: false
		};
		await draw();
		await press(COPY.deleteWhat('Orphaned thumbnails'));
		expect(words(dialog())).toContain(
			COPY.tidy.consequence(4, 'thumbnail', 'thumbnails', formatBytes(2_000_000))
		);
		expect(words(dialog())).toContain('Nothing you can see.');
		expect(posted()).toEqual([]);
		await agree(COPY.tidy.confirm);
		expect(posted()).toEqual(['/tidy/orphans']);
		expect(words(host)).toContain(COPY.deleted(4, 'thumbnail', 'thumbnails'));
	});

	it('says when the files it would delete could not be listed, and still offers to delete', async () => {
		tidy.leftovers = [row({ listed: true })];
		const answer = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation((async (path: string) => {
			if (path === '/tidy/orphans/files') throw new Error('no');
			return answer(path as never);
		}) as never);
		await draw();
		await press(COPY.deleteWhat('Orphaned thumbnails'));
		expect(words(dialog().querySelector('[role="alert"]'))).toContain(COPY.tidy.cannotList);
		expect(buttons(COPY.tidy.confirm, dialog())[0].disabled).toBe(false);
	});

	it('says why it was refused', async () => {
		vi.mocked(api.post).mockRejectedValue(new ApiError(409, 'no', 'A scan is running'));
		await draw();
		await press(COPY.deleteWhat('Orphaned thumbnails'));
		await agree(COPY.tidy.confirm);
		expect(words(host)).toContain('A scan is running');
	});
});

describe('the counts that read the disk', () => {
	it('are taken on request, and say they are being taken', async () => {
		await draw();
		expect(words(host)).toContain(COPY.survey.never);
		await press(COPY.survey.action);
		expect(posted()).toEqual(['/tidy/survey']);
		expect(words(host)).toContain(COPY.survey.counting);
		expect(buttons(COPY.survey.action)[0].disabled).toBe(true);
	});
});

describe('generating again', () => {
	it('is asked first with how many files it is about, for the thumbnails and the previews', async () => {
		answers['/jobs/rebuild-thumbnails'] = { queued: 1200, total: 1200 };
		await draw();
		await press(COPY.rebuild.action, 0);
		expect(words(dialog())).toContain(COPY.rebuild.consequence(1200));
		await agree(COPY.rebuild.action);
		expect(words(host)).toContain(COPY.rebuild.queued(1200));

		await press(COPY.restyle.action, 1);
		expect(words(dialog())).toContain(COPY.restyle.consequence(3));
		await agree(COPY.restyle.action);
		expect(posted()).toEqual(['/jobs/rebuild-thumbnails', '/jobs/rebuild-previews']);
		expect(words(host)).toContain(COPY.restyle.generating);
	});

	it('says it is counting until each count is answered, not that it could not count', async () => {
		let answerOne: (count: { total: number }) => void = () => {};
		const answer = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation(((path: string) =>
			path === '/jobs/rebuild-thumbnails'
				? new Promise((done) => (answerOne = done))
				: answer(path as never)) as never);
		await draw();
		expect(words(host)).toContain(COPY.survey.counting);
		expect(words(host)).not.toContain(COPY.cannotCount);
		expect(buttons(COPY.rebuild.action)[0].disabled).toBe(true);

		answerOne({ total: 1200 });
		await settle();
		expect(words(host)).not.toContain(COPY.survey.counting);
		expect(buttons(COPY.rebuild.action)[0].disabled).toBe(false);
	});

	it('keeps how many rows its list had, and stands that many while it is read again', async () => {
		localStorage.clear();
		tidy.leftovers = [row(), row({ name: 'other' }), row({ name: 'third' })];
		await draw();
		const kept = Number(localStorage.getItem('sift.rows.maintenance.cleanup'));
		expect(kept).toBeGreaterThan(0);
		void unmount(drawn!);
		drawn = undefined;

		let read: () => void = () => {};
		const answer = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation((async (path: string) => {
			if (path === '/tidy') await new Promise<void>((done) => (read = done));
			return answer(path as never);
		}) as never);
		await draw();
		expect(host.querySelectorAll('.list .setting')).toHaveLength(kept);
		read();
		await settle();
	});

	it('cannot be pressed for a count that could not be read, or for none', async () => {
		counts = { thumbnails: null, previews: 0 };
		await draw();
		expect(buttons(COPY.rebuild.action).map((one) => one.disabled)).toEqual([true, true]);
		expect(words(host)).toContain(COPY.cannotCount);
		expect(words(host)).toContain(COPY.restyle.upToDate);
	});
});

describe('optimizing the database', () => {
	it('says what it freed, or why it could not', async () => {
		answers['/tidy/database/optimize'] = { freed_bytes: 5_000_000, now_bytes: 9_000_000 };
		await draw();
		await press(COPY.optimize.action);
		expect(words(host)).toContain(
			COPY.optimize.freed(formatBytes(5_000_000), formatBytes(9_000_000))
		);
		vi.mocked(api.post).mockRejectedValue(new ApiError(409, 'no', 'The disk is full'));
		await press(COPY.optimize.action);
		expect(words(host)).toContain('The disk is full');
	});
});

it('says it could not look, never that there is nothing to delete', async () => {
	vi.mocked(api.get).mockRejectedValue(new Error('no'));
	await draw();
	expect(words(host)).toContain(COPY.cannotCheck);
	expect(words(host)).not.toContain(COPY.nothing);
});
