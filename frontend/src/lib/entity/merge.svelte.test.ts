/* Merging: the count that comes first, and the write that cannot be taken back. */

import { beforeEach, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { place } from '$lib/components/common/toast-pieces';
import { mergeSeveral, problemFrom, weighSeveral, type Weighed } from '$lib/entity/merge.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {
		status: number;
		detail?: string;
		constructor(status: number, message: string, detail?: string) {
			super(message);
			this.status = status;
			this.detail = detail;
		}
	}
}));

const mocked = vi.mocked(api);

function weighed(over: Partial<Weighed> = {}): Weighed {
	return {
		from_name: 'Jane',
		into_name: 'Jane Doe',
		files: 12,
		usernames: 2,
		aliases: 1,
		links: 0,
		faces: 40,
		children: 0,
		facts: 0,
		usernames_named: [],
		aliases_named: [],
		links_named: [],
		faces_from: [],
		children_named: [],
		filled: [],
		job_id: null,
		hidden_by: null,
		name_held: false,
		...over
	};
}

beforeEach(() => {
	vi.resetAllMocks();
});

it('counts what would move at an address of its own, apart from the one that writes', async () => {
	// Two addresses, and that is the assertion. The numbers on the confirm screen are the whole
	// guard on an act with no undo, and a "count" that went to the writing route would be the act.
	mocked.post.mockResolvedValue(weighed());

	const answer = await weighSeveral('person', ['p-1'], 'p-2');

	expect(mocked.post).toHaveBeenCalledWith('/people/weigh-merge', {
		body: { people: ['p-1'], into: 'p-2' }
	});
	expect(answer.files).toBe(12);
});

it('names both in the answer, so the confirm can say who goes', async () => {
	mocked.post.mockResolvedValue(weighed({ from_name: 'Neve', into_name: 'Neve Arb' }));

	const answer = await weighSeveral('person', ['p-1'], 'p-2');

	expect([answer.from_name, answer.into_name]).toEqual(['Neve', 'Neve Arb']);
});

it('sends the survivor apart from the ones going, so the direction cannot be inferred', async () => {
	// The ids are not interchangeable and the direction is unrecoverable, so which is which is
	// worth an assertion rather than an eye.
	mocked.post.mockResolvedValue(weighed());

	await mergeSeveral('person', ['p-goes', 'p-also-goes'], 'p-stays');

	expect(mocked.post).toHaveBeenCalledWith('/people/merge', {
		body: { people: ['p-goes', 'p-also-goes'], into: 'p-stays' }
	});
});

it('sends sites to the sites route, under the word the server reads', async () => {
	// The one thing a shared pair of functions can get wrong.
	mocked.post.mockResolvedValue(weighed({ from_name: 'Goner', into_name: 'Keeper' }));

	await weighSeveral('site', ['s-1'], 's-2');
	await mergeSeveral('site', ['s-1'], 's-2');

	expect(mocked.post).toHaveBeenNthCalledWith(1, '/sites/weigh-merge', {
		body: { sites: ['s-1'], into: 's-2' }
	});
	expect(mocked.post).toHaveBeenNthCalledWith(2, '/sites/merge', {
		body: { sites: ['s-1'], into: 's-2' }
	});
});

it('shows what the server said when the server wrote a reason', async () => {
	const refused = new ApiError(
		409,
		'That request was not valid',
		'Somebody cannot merge into themselves.'
	);

	expect(problemFrom(refused)).toBe('Somebody cannot merge into themselves.');
});

it('carries the two-logins refusal through, because it is the one somebody can act on', async () => {
	// Every other refusal is "one of these is not something I can show you", which has no
	// instruction in it.
	const refused = new ApiError(
		409,
		'That request was not valid',
		'Both of these sites have cookies saved, and only one can be kept.'
	);

	expect(problemFrom(refused)).toContain('only one can be kept');
});

it('falls back to one flat sentence for anything else', async () => {
	// A refusal that explains itself is the exception.
	expect(problemFrom(new ApiError(404, 'not found'))).toBe("The merge didn't work. Try again.");
	expect(problemFrom(new Error('socket hang up'))).toBe("The merge didn't work. Try again.");
	expect(problemFrom('a string nobody threw on purpose')).toBe("The merge didn't work. Try again.");
});

it('says a merge handed to a task once, with where to follow it, and nothing of one already done', async () => {
	const { begunWords } = await import('$lib/entity/merge.svelte');

	expect(begunWords(weighed({ job_id: 'j-1' }))).toEqual([
		'Merging into Jane Doe. Open ',
		place('Activity', '/settings/tasks?show=now'),
		' to follow it.'
	]);
	expect(begunWords(weighed({ job_id: 'j-1' }), true)?.[0]).toBe(
		'Merging into Jane Doe starts once Sift has checked the database. Open '
	);
	expect(begunWords(weighed({ job_id: null }), true)).toBeNull();
	expect(begunWords(weighed())).toBeNull();
});

it('says on the page of the one kept that files still move to it, or what they wait for', async () => {
	const { stillMerging } = await import('$lib/entity/merge.svelte');

	expect(stillMerging('Jane Doe')).toBe('Sift is still merging files into Jane Doe');
	expect(stillMerging('Jane Doe', true)).toBe(
		'Merging into Jane Doe starts once Sift has checked the database'
	);
});
