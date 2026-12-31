// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each call about a request sends, and to which one. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	approveRequest,
	askForSwap,
	declineRequest,
	everyRequest,
	filesOfRequest,
	guestsSent,
	REQUEST_WORDS,
	sentBefore,
	sentToGuest,
	undoDecline,
	withdrawRequest
} from './requests';

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');

beforeEach(() => {
	get.mockReset().mockResolvedValue({ items: [], total: 0 });
	post.mockReset().mockResolvedValue({ id: 'r1' });
});

describe('a guest', () => {
	it('asks for files, or for things by kind and id', async () => {
		expect(await askForSwap(['a1'])).toEqual({ id: 'r1' });
		await askForSwap([], [{ kind: 'tag', id: 't1' }]);
		expect(post.mock.calls).toEqual([
			['/swap/requests', { body: { asset_ids: ['a1'], things: [] } }],
			['/swap/requests', { body: { asset_ids: [], things: [{ kind: 'tag', id: 't1' }] } }]
		]);
	});

	it('withdraws the one request, its id kept whole in the address', async () => {
		await withdrawRequest('r/1');
		expect(post).toHaveBeenCalledExactlyOnceWith('/swap/requests/r%2F1/withdraw');
	});
});

describe('an admin', () => {
	it('approves through a tunnel, leaving out what was sent before unless told to send it again', async () => {
		await approveRequest('r1', 'tun1');
		await approveRequest('r1', 'tun1', true);
		expect(post.mock.calls).toEqual([
			['/swap/requests/r1/approve', { body: { tunnel_id: 'tun1', send_again: false } }],
			['/swap/requests/r1/approve', { body: { tunnel_id: 'tun1', send_again: true } }]
		]);
	});

	it('declines a request, and puts it back to waiting', async () => {
		await declineRequest('r1');
		await undoDecline('r1');
		expect(post.mock.calls).toEqual([
			['/swap/requests/r1/decline'],
			['/swap/requests/r1/decline/undo']
		]);
	});
});

describe('the lists', () => {
	it('of what was asked for and what was sent read on from where they have got to', async () => {
		await filesOfRequest('r/1', 20);
		await sentBefore('r/1', 5);
		await sentToGuest('g/1', 40);
		expect(get.mock.calls).toEqual([
			['/swap/requests/r%2F1/files', { query: { offset: 20 } }],
			['/swap/requests/r%2F1/sent', { query: { offset: 5 } }],
			['/swap/sent/g%2F1', { query: { offset: 40 } }]
		]);
	});

	it('of guests who were sent files is at least a page, and read on past what one answer holds', async () => {
		get.mockImplementation(async (_path, options) => ({
			items: [{ guest_id: `g${options?.query?.offset}` }],
			total: 260
		}));
		for (const wanted of [0, 45]) await guestsSent(wanted);
		expect((await guestsSent(900)).items).toHaveLength(2);
		expect(get.mock.calls).toEqual([
			['/swap/sent', { query: { limit: 20, offset: 0 } }],
			['/swap/sent', { query: { limit: 45, offset: 0 } }],
			['/swap/sent', { query: { limit: 200, offset: 0 } }],
			['/swap/sent', { query: { limit: 200, offset: 200 } }]
		]);
	});

	it('of every request is read in as few answers as hold it, a row that moved said once', async () => {
		const rows = (from: number, count: number) =>
			Array.from({ length: count }, (_, at) => ({ id: `r${from + at}` }));
		get
			.mockResolvedValueOnce({ items: rows(0, 200), total: 260 })
			.mockResolvedValueOnce({ items: rows(199, 50), total: 260 });
		const read = await everyRequest(250);
		expect(get.mock.calls).toEqual([
			['/swap/requests', { query: { limit: 200, offset: 0 } }],
			['/swap/requests', { query: { limit: 50, offset: 200 } }]
		]);
		expect(read.items).toHaveLength(249);
		expect(read.total).toBe(260);
	});
});

it('says nothing is left by whose request it is', () => {
	expect(REQUEST_WORDS.noneFrom('wrenfield')).toBe(
		'None of the items wrenfield asked for are in your library anymore.'
	);
	expect(REQUEST_WORDS.noneOfYours).toBe(
		'None of the items you asked for are shared with you anymore.'
	);
});
