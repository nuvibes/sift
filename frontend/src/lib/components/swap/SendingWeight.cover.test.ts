/* What the picks of a swap add up to: weighed once they settle, listed by group, and silent where
 * the weigh was refused. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { LEARNS_SENTENCE } from './manifest';
import SendingWeight from './SendingWeight.svelte';
import type { Chosen } from './swap';
import type { Weight } from './wire';

const mocks = vi.hoisted(() => ({ post: vi.fn(), manifest: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post: mocks.post }
}));
/* The Manifest has tests of its own; which groups it is handed is this screen's. */
vi.mock('./SwapManifest.svelte', () => ({
	default: (_at: unknown, props: { groups: { name: string }[]; label: string }) => {
		mocks.manifest(
			props.label,
			props.groups.map((one) => one.name)
		);
		return {};
	}
}));

const pick = (id: string) => ({ kind: 'person', id, name: id }) as Chosen;
const weight = (over: object = {}) =>
	({
		files: 3,
		bytes: 30_000_000,
		left_out: [],
		left_out_other: 0,
		left_out_file: null,
		groups: null,
		learns: null,
		...over
	}) as unknown as Weight;

let drawn: Record<string, unknown> | null = null;

beforeEach(() => void vi.useFakeTimers());

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.resetAllMocks();
});

async function weighed() {
	flushSync();
	await vi.advanceTimersByTimeAsync(300);
	flushSync();
}

async function draw(chosen: Chosen[]) {
	const props = reactiveProps<{
		chosen: Chosen[];
		weight: Weight | null;
		tunnel: { name: string; rate_bps: number };
	}>({ chosen, weight: null, tunnel: { name: 'the tunnel', rate_bps: 8_000_000 } });
	drawn = mount(SendingWeight, { target: document.body, props }) as Record<string, unknown>;
	await weighed();
	return props;
}

const lines = () => [...document.querySelectorAll('p')].map(words);

it('is weighed once for picks made in one go', async () => {
	mocks.post.mockResolvedValue(weight());
	const props = await draw([pick('p1')]);
	mocks.post.mockClear();

	props.chosen = [pick('p1'), pick('p2')];
	flushSync();
	await vi.advanceTimersByTimeAsync(200);
	props.chosen = [pick('p1'), pick('p2'), pick('p3')];
	await weighed();

	expect(mocks.post).toHaveBeenCalledTimes(1);
	expect(JSON.stringify(mocks.post.mock.calls[0])).toContain('p3');
});

it('says nothing where the weigh was refused, in place of what it said before', async () => {
	mocks.post.mockResolvedValue(weight());
	const props = await draw([pick('p1')]);
	expect(lines()[0]).toMatch(/^You would send 3 files/);

	mocks.post.mockRejectedValue(new Error('no'));
	props.chosen = [pick('p1'), pick('p2')];
	await weighed();

	expect(lines()).toEqual([]);
	expect(props.weight).toBeNull();
});

describe('picks weighed by group', () => {
	const groups = [
		{ kind: 'person', name: 'quillmoss', left_out: null },
		{ kind: 'site', name: 'Quillhouse', left_out: null }
	];

	it('are the Manifest, with their kinds, how long they take and what the other side learns', async () => {
		const learns = { people: 1, aliases: 2, sites: 1, usernames: 0, faces: 0 };
		mocks.post.mockResolvedValue(weight({ groups, learns }));

		await draw([pick('p1')]);

		expect(mocks.manifest.mock.calls).toEqual([
			['What you are offering', ['quillmoss', 'Quillhouse']]
		]);
		const [sending, kinds, sentence, counts, ...more] = lines();
		expect(sending).toMatch(/^You would send 3 files/);
		expect(kinds).toMatch(/^1 person, 1 Site .* through the tunnel$/);
		expect(sentence).toBe(LEARNS_SENTENCE);
		expect(counts).toMatch(/^1 name .*2 aliases .*1 Site$/);
		expect(more).toEqual([]);
	});

	it('say no counts where the weigh gives none, and leave a kept-out row to the Manifest', async () => {
		const kept = { kind: 'tag', id: 't1', name: 'beach', mark: 'local', files: 4 };
		mocks.post.mockResolvedValue(weight({ groups, left_out: [kept] }));

		await draw([pick('p1')]);

		expect(lines().at(-1)).toBe(LEARNS_SENTENCE);
		expect(lines().join()).not.toContain('beach');
	});
});

it.each([
	[
		'filters',
		32,
		'more than 32 filters, the most a search can hold. Remove some filters from the saved filter to send the files.'
	],
	[
		'value',
		200,
		'a value longer than 200 characters, the most a search can hold. Shorten the value in the saved filter to send the files.'
	]
])('names a saved filter past the most %s a search can hold', async (past, most, why) => {
	mocks.post.mockResolvedValue(
		weight({ files: 0, bytes: 0, too_long: [{ id: 'f', name: 'everywhere', past, most }] })
	);
	await draw([{ kind: 'filter', id: 'f' } as Chosen]);
	expect(lines()).toContain(`The saved filter "everywhere" has ${why}`);
});
