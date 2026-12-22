// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each press of a swap asks of the server. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	addHeldFaces,
	againReady,
	answerCode,
	endSwap,
	forgetPartner,
	groupFiles,
	heldFaces,
	hostJoined,
	namePartner,
	partnerWords,
	pastSwaps,
	readSession,
	readToken,
	rememberHost,
	resetDevice,
	retrySwap,
	swapAgainOf,
	swapDevice,
	swapPartners,
	swapTunnels,
	takeOffer,
	weighAnswer,
	weighPicks,
	type SwapAgain,
	type SwapPartner
} from './swap';

beforeEach(() => {
	for (const verb of ['get', 'post', 'put', 'del'] as const) {
		vi.spyOn(api, verb).mockResolvedValue({} as never);
	}
});

afterEach(() => {
	vi.restoreAllMocks();
});

const PICKS = [{ kind: 'asset', id: 'f1' }] as never;

/* The press, the verb and address it goes to, and what it carries. */
const PRESSES: [string, () => Promise<unknown>, 'get' | 'post' | 'put' | 'del', string, unknown][] =
	[
		[
			'weighing the picks',
			() => weighPicks(PICKS),
			'post',
			'/swap/weigh',
			{ body: { chosen: PICKS } }
		],
		[
			'reading a pasted token',
			() => readToken(' ab\n cd '),
			'post',
			'/swap/token/read',
			{ body: { token: 'abcd' } }
		],
		['reading a swap', () => readSession('s/1'), 'get', '/swap/sessions/s%2F1', undefined],
		['trying again', () => retrySwap('s/1'), 'post', '/swap/sessions/s%2F1/retry', undefined],
		['ending', () => endSwap('s/1'), 'post', '/swap/sessions/s%2F1/end', undefined],
		[
			'They match',
			() => answerCode('s1', true),
			'post',
			'/swap/sessions/s1/code',
			{ body: { match: true } }
		],
		[
			'They match, offering something back',
			() => answerCode('s1', true, { chosen: PICKS, shareBoxes: false }),
			'post',
			'/swap/sessions/s1/code',
			{ body: { match: true, chosen: PICKS, share_boxes: false } }
		],
		[
			'one group of files',
			() => groupFiles('s1', 'person:p/1', 100),
			'get',
			'/swap/sessions/s1/groups/person%3Ap%2F1/files',
			{ query: { offset: 100, limit: 100 } }
		],
		[
			'past swaps',
			() => pastSwaps(10, 5),
			'get',
			'/swap/past',
			{ query: { offset: 10, limit: 5 } }
		],
		['the devices met', () => swapPartners(), 'get', '/swap/partners', undefined],
		[
			'naming a device',
			() => namePartner('d/1', null),
			'put',
			'/swap/partners/d%2F1',
			{ body: { name: null } }
		],
		['forgetting a device', () => forgetPartner('d/1'), 'del', '/swap/partners/d%2F1', undefined],
		['swapping again', () => swapAgainOf('d/1'), 'get', '/swap/partners/d%2F1/again', undefined],
		[
			'the faces held for a person',
			() => heldFaces('p/1'),
			'get',
			'/swap/people/p%2F1/held-faces',
			undefined
		],
		[
			'adding those faces',
			() => addHeldFaces('p/1'),
			'post',
			'/swap/people/p%2F1/held-faces',
			undefined
		],
		['the tunnels', () => swapTunnels(), 'get', '/swap/tunnels', undefined],
		['this device', () => swapDevice(), 'get', '/swap/device', undefined],
		['a new device id', () => resetDevice(), 'post', '/swap/device/reset', undefined]
	];

it.each(PRESSES)('%s is one request', async (_name, press, verb, path, carried) => {
	await press();
	const calls = vi.mocked(api[verb]).mock.calls as unknown[][];
	expect(calls).toHaveLength(1);
	expect(calls[0][0]).toBe(path);
	expect(calls[0][1]).toEqual(carried);
});

describe('taking an offer', () => {
	it('names only what was left out, and a lookalike only when one is taken anyway', async () => {
		await takeOffer('s1', [2], ['f9']);
		await weighAnswer('s1', [], [], ['site:s1'], ['f3']);
		expect(vi.mocked(api.post).mock.calls).toEqual([
			['/swap/sessions/s1/take', { body: { skipped: [2], unticked: ['f9'] } }],
			[
				'/swap/sessions/s1/weigh',
				{ body: { skipped: [], unticked: [], skipped_groups: ['site:s1'], ticked: ['f3'] } }
			]
		]);
	});
});

describe('Swap again', () => {
	const again = (over: Partial<SwapAgain>): SwapAgain =>
		({ way: 'send', chosen: PICKS, tunnel_id: 't1', dest_folder_id: null, ...over }) as SwapAgain;

	it('starts at once only with everything its way needs', () => {
		expect(againReady(again({}))).toBe(true);
		expect(againReady(again({ tunnel_id: null }))).toBe(false);
		expect(againReady(again({ chosen: [] }))).toBe(false);
		expect(againReady(again({ way: 'receive', chosen: [] }))).toBe(false);
		expect(againReady(again({ way: 'receive', chosen: [], dest_folder_id: 'd1' }))).toBe(true);
	});

	it('says how often a device was met, and when', () => {
		const met = (swaps: number) => ({ swaps, last_at: 5 }) as SwapPartner;
		expect(partnerWords(met(1), () => 'yesterday')).toBe('1 swap, yesterday');
		expect(partnerWords(met(3), () => 'yesterday')).toBe('3 swaps, the last yesterday');
	});

	it('remembers whose token a swap was joined with', () => {
		rememberHost('s1', 'ABCD');
		rememberHost('s2', null);
		expect(hostJoined('s1')).toBe('ABCD');
		expect(hostJoined('s2')).toBeNull();
	});
});
