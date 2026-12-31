/* The Duplicates tab's dials, its filter moving under it, the group an address points at, and what
 * it says of a comparison that did not finish. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { taskList } from '$lib/jobs/tasks.svelte';
import { answered } from '$lib/organize/organize.svelte';
import { pressWithMouse } from '../../../test-setup';
import DuplicatesPanel from './DuplicatesPanel.svelte';

const mocks = vi.hoisted(() => ({
	at: { url: new URL('http://sift.test/organize/duplicates') },
	get: vi.fn(),
	put: vi.fn(),
	post: vi.fn()
}));

vi.mock('$app/state', () => ({
	page: {
		params: {},
		state: {},
		get url() {
			return mocks.at.url;
		}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, put: mocks.put, post: mocks.post }
}));

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const file = (id: string) => ({
	id,
	original_filename: `${id}.mp4`,
	media_type: 'video',
	size_bytes: 1000,
	concealed: false,
	where: null
});

const group = (first: string) => ({
	method: 'phash',
	files: [file(first), file(`${first}-copy`)],
	keeper: first,
	too_big: false,
	distance: 2
});

interface Asked {
	query: { offset?: string; needs_you: string };
}

/** Every read of the groups, by where it started and whether it was narrowed. */
let reads: { offset: number; needsYou: string }[] = [];
let total: number;
let pager: PagerProps | null = null;
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.at = reactiveProps({ url: new URL('http://sift.test/organize/duplicates') });
	reads = [];
	total = 2;
	mocks.get.mockImplementation(async (path: string, options: Asked) => {
		if (path === '/dedup/groups') {
			const from = Number(options.query.offset ?? 0);
			reads.push({ offset: from, needsYou: options.query.needs_you });
			return {
				groups: Array.from({ length: Math.min(24, total - from) }, (_, at) =>
					group(`g${from + at}`)
				),
				total,
				offset: from,
				needs_you: 1,
				matching: total,
				pending_total: total,
				level: 'medium',
				rule: 'larger',
				max_duration_gap_ms: 5000,
				max_duration_gap_limit: 3600,
				rules: [
					{ key: 'larger', label: 'Larger file' },
					{ key: 'newer', label: 'Newer file' }
				],
				levels: [
					{ key: 'medium', label: 'Medium' },
					{ key: 'loose', label: 'Loose' }
				]
			};
		}
		if (path.startsWith('/dedup/carry')) return { groups: 0, files: 0 };
		return { items: [], total: 0 };
	});
	vi.spyOn(taskList, 'ensure').mockResolvedValue(undefined);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (drawn) void unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 14; turn += 1) {
		await tick();
		flushSync();
	}
}

async function draw() {
	drawn = mount(DuplicatesPanel, {
		target: host,
		props: { onpaging: (next: PagerProps | null) => (pager = next) }
	}) as Record<string, unknown>;
	await settle();
}

const shapes = () => host.querySelectorAll('.groups > li').length;
const alerts = () => [...host.querySelectorAll('[role="alert"]')].map(words);

async function pick(dial: string, choice: string) {
	pressWithMouse(host.querySelector(`[aria-label="${dial}"]`));
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="option"]')).not.toBeNull();
	});
	const row = [...document.querySelectorAll('[role="option"]')].find(
		(one) => words(one) === choice
	);
	expect(row, `no choice is called ${choice}`).toBeTruthy();
	pressWithMouse(row);
	await settle();
}

const saved = () => mocks.put.mock.calls;

describe('a dial moved', () => {
	it.each([
		['Which copy to keep', 'Newer file', { 'dedup.keep': 'newer' }],
		['How similar duplicates must be', 'Loose', { 'dedup.level': 'loose' }]
	])('%s is saved, and the groups are read from the start', async (dial, choice, values) => {
		total = 60;
		const told = vi.spyOn(answered, 'changed');
		await draw();
		pager?.onnext();
		await settle();
		expect(reads.at(-1)?.offset).toBe(24);

		await pick(dial, choice);

		expect(saved()).toEqual([['/settings', { body: { values } }]]);
		await vi.waitFor(() => expect(reads.at(-1)?.offset).toBe(0));
		expect(told).toHaveBeenCalled();
	});

	it('takes the largest difference in length in seconds', async () => {
		await draw();
		const box = host.querySelector<HTMLInputElement>(
			'[aria-label="Largest difference in length"]'
		)!;
		expect(box.value).toBe('5');

		box.focus();
		box.value = '12';
		box.dispatchEvent(new InputEvent('input', { bubbles: true }));
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await settle();

		expect(saved()).toEqual([
			['/settings', { body: { values: { 'dedup.max_duration_gap_seconds': 12 } } }]
		]);
	});

	it("says the server's words when it is refused, until a later one is taken", async () => {
		mocks.put.mockRejectedValueOnce(new ApiError(422, 'Refused', 'That choice is not included.'));
		await draw();

		await pick('Which copy to keep', 'Newer file');
		expect(alerts()).toEqual(['That choice is not included.']);
		expect(shapes()).toBe(2);

		await pick('How similar duplicates must be', 'Loose');
		await vi.waitFor(() => {
			flushSync();
			expect(alerts()).toEqual([]);
		});
	});
});

describe('the filter moving in the address', () => {
	it('reads the narrowed groups from the start, once, from a later page', async () => {
		total = 60;
		await draw();
		pager?.onnext();
		await settle();
		reads = [];

		mocks.at.url = new URL('http://sift.test/organize/duplicates?show=needs-you');
		await settle();

		expect(reads).toEqual([{ offset: 0, needsYou: 'true' }]);
		expect(host.textContent).toContain('Show all groups');
	});

	it('reads the narrowed groups in place on the first page', async () => {
		await draw();
		reads = [];

		mocks.at.url = new URL('http://sift.test/organize/duplicates?show=needs-you');
		await settle();

		expect(reads).toEqual([{ offset: 0, needsYou: 'true' }]);
	});
});

it('brings the group the address points at into view, and only once', async () => {
	const seen: string[] = [];
	Object.defineProperty(Element.prototype, 'scrollIntoView', {
		configurable: true,
		value(this: Element) {
			seen.push(this.id);
		}
	});
	await draw();
	const id = host.querySelectorAll('.groups > li')[1].id;

	mocks.at.url = new URL(`http://sift.test/organize/duplicates#${id}`);
	await settle();
	expect(seen).toEqual([id]);
	mocks.at.url = new URL(`http://sift.test/organize/duplicates?from=x#${id}`);
	await settle();
	expect(seen).toEqual([id]);
	Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

it.each([
	['failed', 'The last check for duplicates failed 5 minutes ago.'],
	['canceled', 'The last check for duplicates was canceled 5 minutes ago.']
])('says the last comparison %s, never that the files were compared', async (outcome, said) => {
	const last = { ended_at: Math.floor(Date.now() / 1000) - 300, outcome, said: null };
	vi.spyOn(taskList, 'row').mockReturnValue({ id: 'duplicates', last } as unknown as ReturnType<
		typeof taskList.row
	>);

	await draw();

	expect(words(host.querySelector('.standing'))).toContain(said);
	expect(host.textContent).not.toContain('Last checked for duplicates');
});
