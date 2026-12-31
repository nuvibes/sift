// SPDX-License-Identifier: AGPL-3.0-or-later
/* The pile's two states and their pages, and what is said when an answer is refused. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Snippet } from 'svelte';

const mocks = vi.hoisted(() => ({
	at: { url: new URL('http://sift.example.com/organize/tagger') } as { url: URL },
	waiting: vi.fn(),
	apply: vi.fn(),
	refuse: vi.fn()
}));
vi.mock('$app/state', async () => {
	const { SvelteURL } = await import('svelte/reactivity');
	mocks.at.url = new SvelteURL('http://sift.example.com/organize/tagger');
	return { page: mocks.at, navigating: { to: null } };
});
vi.mock('$lib/entity/tagger.svelte', async (real) => ({
	...(await real<typeof import('$lib/entity/tagger.svelte')>()),
	waiting: mocks.waiting,
	apply: mocks.apply,
	refuse: mocks.refuse
}));

import { ApiError } from '$lib/api/client';
import { Panel } from '$lib/components/common';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { words } from '$lib/design/testing.svelte';
import { PAGE, type Match, type MatchState } from '$lib/entity/tagger.svelte';
import { noServerAt } from '../../../test-setup';
import TaggerPanel from './TaggerPanel.svelte';

/* What fields are called, and the account's settings, are other files' business. */
noServerAt('/api/records/fields', '/api/settings');

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];
let pager: PagerProps | null = null;
let tools: Snippet | null = null;

function match(id: string): Match {
	return {
		asset_id: id,
		box_id: 'box-1',
		box_name: 'StashDB',
		remote_id: `r-${id}`,
		grade: 'certain',
		state: 'waiting',
		found_at: 1,
		decided_at: null,
		art: null,
		record: {
			source_id: 'box-1',
			source_name: 'StashDB',
			remote_id: `r-${id}`,
			subject: 'asset',
			name: `Clip ${id}`,
			disambiguation: null,
			image_url: null,
			file_count: 1,
			fields: {},
			confidence: 1
		} as Match['record'],
		changes: [
			{ key: 'title', outcome: 'write', mine: null, theirs: 'A Clip', needs: [], stands: true }
		],
		creates: []
	};
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function draw(): Promise<void> {
	drawn.push(
		mount(TaggerPanel, {
			target: host,
			props: {
				onpaging: (next: PagerProps | null) => (pager = next),
				ontools: (next: Snippet | null) => (tools = next)
			}
		}) as Record<string, unknown>
	);
	flushSync();
	await settle();
}

async function show(state: MatchState): Promise<void> {
	mocks.at.url.search = state === 'answered' ? '?show=answered' : '';
	flushSync();
	await settle();
}

function button(startsWith: string): HTMLButtonElement {
	const found = [...host.querySelectorAll('button')].find((one) =>
		words(one).startsWith(startsWith)
	);
	if (!found) throw new Error(`no button opening ${startsWith}`);
	return found;
}

const asks = () =>
	mocks.waiting.mock.calls.map(([query, state]) => [state, (query as { offset?: number }).offset]);

beforeEach(() => {
	mocks.at.url.search = '';
	mocks.waiting.mockResolvedValue({ matches: [match('a')], total: 1, offset: 0, answered: 0 });
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	for (const one of drawn) await unmount(one, { outro: false });
	drawn = [];
	document.body.innerHTML = '';
	for (const mock of [mocks.waiting, mocks.apply, mocks.refuse]) mock.mockReset();
	vi.restoreAllMocks();
});

describe('the two states of the pile', () => {
	it('are links on the tab line, the one on screen standing out', async () => {
		await draw();
		const line = document.body.appendChild(document.createElement('div'));
		drawn.push(
			mount(Panel, { target: line, props: { children: tools! } }) as Record<string, unknown>
		);
		flushSync();
		const chips = () => [...line.querySelectorAll<HTMLAnchorElement>('a')];
		expect(chips().map((one) => [words(one), one.getAttribute('href')])).toEqual([
			['Waiting', '/organize/tagger'],
			['Answered', '/organize/tagger?show=answered']
		]);
		const [waiting, answered] = chips().map((one) => one.closest('.chip')!.className);
		expect(waiting).not.toBe(answered);
		await show('answered');
		expect(chips().map((one) => one.closest('.chip')!.className)).toEqual([answered, waiting]);
	});

	it('are read apart, the answered one with nothing left to press', async () => {
		await draw();
		expect(button('Apply to 1 file')).toBeDefined();
		await show('answered');
		expect(mocks.waiting.mock.calls.map(([, state]) => state)).toEqual(['waiting', 'answered']);
		expect(host.querySelector('.settle')).toBeNull();
		expect(pager?.noun).toBe('answered matches');
	});

	it('each start at their first page, read once', async () => {
		mocks.waiting.mockImplementation(async (query: { offset?: number }) => ({
			matches: Array.from({ length: PAGE }, (_, at) => match(`${query.offset ?? 0}-${at}`)),
			total: PAGE * 3,
			offset: query.offset ?? 0,
			answered: 0
		}));
		await draw();
		pager!.onnext();
		flushSync();
		await settle();
		expect(pager?.offset).toBe(PAGE);
		await show('answered');
		expect(asks()).toEqual([
			['waiting', 0],
			['waiting', PAGE],
			['answered', 0]
		]);
		expect(pager?.offset).toBe(0);
	});
});

for (const [press, call] of [
	['Apply to 1 file', mocks.apply],
	['Discard', mocks.refuse]
] as const) {
	describe(`a refused ${press}`, () => {
		it("is said in the server's words, the row kept and the press offered again", async () => {
			call.mockRejectedValue(new ApiError(409, 'refused', 'Another job is saving these files.'));
			await draw();
			button(press).click();
			await settle();
			expect(call).toHaveBeenCalledTimes(1);
			expect(words(host)).toContain('Another job is saving these files.');
			expect(host.querySelectorAll('.rows > *')).toHaveLength(1);
			expect(mocks.waiting).toHaveBeenCalledTimes(1);
			expect(button(press).disabled).toBe(false);
		});

		it('is said in plain words where the server gave none, until the next press works', async () => {
			call.mockRejectedValueOnce(new Error('down')).mockResolvedValue({});
			await draw();
			button(press).click();
			await settle();
			expect(words(host)).toContain("Sift couldn't save the match. Try again.");
			button(press).click();
			await settle();
			expect(words(host)).not.toContain("The match couldn't be saved");
			expect(mocks.waiting).toHaveBeenCalledTimes(2);
		});
	});
}
