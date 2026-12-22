// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each answer about faces sends, and what the screens get while recognition is off. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import {
	acceptFaces,
	confirmFace,
	confirmGroups,
	confirmLookAlikes,
	confirmMatches,
	faceGroup,
	faceSettings,
	forgetFaces,
	identifiedForPerson,
	identifiedPeople,
	ignoreGroup,
	knownPeople,
	moveFaces,
	nameFaces,
	pileTrackIds,
	recognitionOf,
	referenceStrengths,
	referenceVerdict,
	regroupFaces,
	rejectFace,
	rejectGroups,
	rejectLookAlikes,
	rejectMatches,
	removeFaces,
	restoreGroup,
	scanLibrary,
	setAsideFaces,
	startersOffer,
	toCheck,
	troubleThisRun,
	unreadThisRun,
	useStarters
} from './faces.svelte';

beforeEach(() => {
	vi.spyOn(api, 'get').mockResolvedValue({ track_ids: ['t1'] } as never);
	vi.spyOn(api, 'post').mockResolvedValue({ job_id: 'j1' } as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

const RUN = { scope: 'picked', track_ids: ['t1'] } as never;

/* The answer given, the address it goes to, and what it carries. */
const ANSWERS: [string, () => Promise<unknown>, string, unknown][] = [
	[
		'Yes to every look-alike',
		() => confirmLookAlikes('p/1'),
		'/faces/look-alikes/p%2F1/confirm',
		{ scope: 'all' }
	],
	['Yes to some', () => confirmLookAlikes('p1', RUN), '/faces/look-alikes/p1/confirm', RUN],
	[
		'No to every look-alike',
		() => rejectLookAlikes('p1'),
		'/faces/look-alikes/p1/reject',
		{ scope: 'all' }
	],
	[
		'Yes to groups',
		() => confirmGroups('p1', ['g1'], ['t1']),
		'/faces/may-be/p1/confirm',
		{ pile_ids: ['g1'], track_ids: ['t1'] }
	],
	[
		'No to groups',
		() => rejectGroups('p1', ['g1']),
		'/faces/may-be/p1/reject',
		{ pile_ids: ['g1'] }
	],
	[
		'Yes to matches',
		() => confirmMatches('p1'),
		'/faces/people/p1/confirm-matches',
		{ scope: 'all' }
	],
	['No to matches', () => rejectMatches('p1', RUN), '/faces/people/p1/reject-matches', RUN],
	[
		'a name for a group',
		() => nameFaces(['t1'], { name: 'Ada Byron' }, true),
		'/faces/name',
		{ track_ids: ['t1'], whole_group: true, name: 'Ada Byron' }
	],
	[
		'somebody known',
		() => nameFaces(['t1'], { personId: 'p1' }),
		'/faces/name',
		{ track_ids: ['t1'], whole_group: false, person_id: 'p1' }
	],
	['set aside', () => setAsideFaces(['t1']), '/faces/set-aside', { track_ids: ['t1'] }],
	[
		'a move into a group of their own',
		() => moveFaces(['t1'], null),
		'/faces/move',
		{ track_ids: ['t1'], pile_id: null }
	],
	['a removal', () => removeFaces(['t1']), '/faces/remove', { track_ids: ['t1'] }],
	['what was suggested', () => acceptFaces(['t1']), '/faces/accept', { track_ids: ['t1'] }],
	['Yes to one face', () => confirmFace('t/1', 'p1'), '/faces/t%2F1/confirm', { person_id: 'p1' }],
	['No to one face', () => rejectFace('t1', 'p1'), '/faces/t1/reject', { person_id: 'p1' }],
	['a group set aside', () => ignoreGroup('g1'), '/faces/groups/g1/ignore', undefined],
	['a group brought back', () => restoreGroup('g1'), '/faces/groups/g1/restore', undefined],
	['starters', () => useStarters(), '/faces/starters', undefined]
];

it.each(ANSWERS)('sends %s in one request', async (_name, answer, path, body) => {
	await answer();
	const calls = vi.mocked(api.post).mock.calls;
	expect(calls).toHaveLength(1);
	expect(calls[0][0]).toBe(path);
	expect(calls[0][1]?.body).toEqual(body);
});

it("asks for a group's faces as one person only where a review is about them", async () => {
	await faceGroup('g/1');
	await faceGroup('g1', { limit: 60, offset: 60 }, 'p1');
	expect(vi.mocked(api.get).mock.calls).toEqual([
		['/faces/groups/g%2F1', { query: { limit: '60', offset: '0' } }],
		['/faces/groups/g1', { query: { limit: '60', offset: '60', person: 'p1' } }]
	]);
});

describe('the tasks', () => {
	it('answers the job that is doing it', async () => {
		expect(await forgetFaces()).toBe('j1');
		expect(await regroupFaces()).toBe('j1');
		expect(await scanLibrary()).toBe('j1');
		expect(await scanLibrary({ everything: true })).toBe('j1');
		expect(vi.mocked(api.post).mock.calls).toEqual([
			['/faces/forget'],
			['/faces/regroup'],
			['/faces/scan', { query: undefined }],
			['/faces/scan', { query: { force: true } }]
		]);
	});
});

describe('the reads', () => {
	const asked = () => vi.mocked(api.get).mock.calls[0];

	it('sends the words of a search only where there are any', async () => {
		await toCheck({ limit: 24, offset: 0 }, 'waiting', 'group', ' ada ');
		expect(asked()).toEqual([
			'/faces/to-check',
			{ query: expect.objectContaining({ show: 'waiting', kind: 'group', q: 'ada' }) }
		]);
		vi.mocked(api.get).mockClear();
		await identifiedPeople({ limit: 24, offset: 0 }, 'only', '  ');
		expect(asked()[1]?.query).toMatchObject({ starters: 'only' });
		expect(asked()[1]?.query).not.toHaveProperty('q');
	});

	it("opens one person's faces and one group's ids from their own addresses", async () => {
		await identifiedForPerson('p/1', { limit: 60, offset: 60 });
		expect(asked()[0]).toBe('/faces/identified/people/p%2F1');
		expect(await pileTrackIds('g1')).toEqual(['t1']);
		await startersOffer();
		expect(
			vi
				.mocked(api.get)
				.mock.calls.map(([path]) => path)
				.slice(1)
		).toEqual(['/faces/groups/g1/tracks', '/faces/starters']);
	});

	it('are empty, not broken, while recognition is off', async () => {
		vi.mocked(api.get).mockRejectedValue(new ApiError(409, 'off', 'Recognition is off'));

		expect(await toCheck()).toMatchObject({ items: [], total: 0 });
		expect(await identifiedPeople()).toMatchObject({ people: [], total: 0 });
		expect(await recognitionOf('p1')).toBeNull();
		expect(await referenceStrengths()).toBeNull();
		expect(await faceSettings()).toBeNull();
		expect(await knownPeople('ada')).toEqual({
			items: [],
			total: 0,
			shareable: 0,
			declined: 'Recognition is off'
		});
	});

	it('reads a person with no verdict as having none', () => {
		const strengths = { verdicts: { p1: 'strong' } } as never;
		expect(referenceVerdict('p1', strengths)).toBe('strong');
		expect(referenceVerdict('p2', strengths)).toBe('none');
		expect(referenceVerdict('p1', null)).toBe('none');
	});
});

describe('what a run could not read', () => {
	/* A run of two pages, each with rows of its own; `s1` holds `first` of the failed files. */
	function run(first: number, second: number) {
		const files = (page: string, many: number) =>
			Array.from({ length: many }, (_one, at) => ({
				id: `${page}-${at}`,
				subject: `${page}-${at}.mp4`,
				subject_id: `file-${page}-${at}`,
				error: 'RuntimeError: The card is busy'
			}));
		const rows: Record<string, unknown[]> = { s1: files('s1', first), s2: files('s2', second) };
		vi.mocked(api.get).mockImplementation((async (
			_path: string,
			{ query }: { query: { parent_id: string; limit: number; offset?: number } }
		) => {
			const [all, from] = [rows[query.parent_id], query.offset ?? 0];
			return { jobs: all.slice(from, from + query.limit), total: all.length };
		}) as never);
	}

	it('is counted over its own pages, with the first reason as a sentence', async () => {
		run(2, 2);
		expect(await troubleThisRun(['s1', 's2'])).toEqual({
			failed: 4,
			reason: 'The card is busy',
			file: null
		});
	});

	it('is the file itself where it was one, whichever page holds it', async () => {
		run(0, 1);
		expect((await troubleThisRun(['s1', 's2'])).file).toEqual({
			key: 's2-0',
			id: 'file-s2-0',
			name: 's2-0.mp4',
			why: 'The card is busy'
		});
	});

	it('is listed a page at a time across the pages of the run, each file once', async () => {
		run(3, 4);
		const names: (string | null)[] = [];
		for (const offset of [0, 2, 4, 6]) {
			const read = await unreadThisRun(['s1', 's2'], 2, offset);
			expect(read.total).toBe(7);
			names.push(...read.items.map((one) => one.key));
		}
		expect(names).toEqual(['s1-0', 's1-1', 's1-2', 's2-0', 's2-1', 's2-2', 's2-3']);
	});

	it('is nothing, with nothing more asked, when no file failed', async () => {
		vi.mocked(api.get).mockResolvedValue({ jobs: [], total: 0 } as never);
		expect(await troubleThisRun(['s1'])).toEqual({ failed: 0, reason: null, file: null });
		expect(api.get).toHaveBeenCalledTimes(1);
	});
});
