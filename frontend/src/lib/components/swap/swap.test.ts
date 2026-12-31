/* The swap screens' own reading of a session: which step it is on, the estimate's words, the
 * pasted token as one string, the ended session's words and the tunnel's "can host" words.
 *
 * The step is where the one rule that matters most lives (the code comes before the offer) so
 * it is held here, over plain values, rather than only through a drawn page.
 */

import { describe, expect, it, vi } from 'vitest';
import { NOT_ENOUGH_TO_SAY } from '$lib/shell/when';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { AGAIN, DIRECTION, SESSION } from './samples';

const posted = vi.hoisted(() => [] as { path: string; body: unknown }[]);
vi.mock('$lib/api/client', async (real) => ({
	...(await real<typeof import('$lib/api/client')>()),
	api: {
		post: async (path: string, options?: { body?: unknown }) => {
			posted.push({ path, body: options?.body });
			return { session_id: 's1' };
		}
	}
}));

import {
	againReady,
	forWords,
	canHostWords,
	cutOffWords,
	gaveUp,
	endedWords,
	endingWords,
	roomWords,
	joinSwap,
	keptFiles,
	inFours,
	leftOutWords,
	addingWords,
	receivedWords,
	sendingWords,
	sentWords,
	startBlocked,
	startSwap,
	stageOf,
	timeLeft,
	timeLeftBothWays,
	tokenFrom,
	type SwapSession
} from './swap';

function session(over: Partial<SwapSession> = {}): SwapSession {
	return { ...SESSION, ...over };
}

const OFFER = {
	layout: 'rows' as const,
	rows: [],
	everyone: [],
	offered_files: 3,
	offered_bytes: 30,
	files: 3,
	bytes: 30,
	shared: 0,
	shared_file: null,
	unfiled_files: 0,
	unfiled_bytes: 0,
	uncompared: 0,
	held: []
};

describe('the step a session is on', () => {
	it('shows the host its token while it waits, and nothing else', () => {
		expect(stageOf(session({ role: 'host', state: 'waiting', token: 'AAAA' }), false)).toBe(
			'token'
		);
		expect(stageOf(session({ state: 'waiting', code: null }), false)).toBe('connecting');
	});

	it('holds the offer behind the code until the person here has compared it', () => {
		const offered = session({ state: 'offered', offer: OFFER });
		expect(stageOf(offered, false)).toBe('code');
		expect(stageOf(offered, true)).toBe('offer');
		expect(stageOf(offered, true, true)).toBe('starting');
	});

	it('waits for them once compared, on either side', () => {
		expect(stageOf(session({ role: 'host' }), true)).toBe('waiting-for-them');
		expect(stageOf(session({ role: 'host', state: 'offered' }), true)).toBe('waiting-for-them');
		expect(stageOf(session(), true)).toBe('waiting-for-them');
		expect(stageOf(session({ code: null }), true)).toBe('connecting');
	});

	it('moves and ends by the server alone', () => {
		expect(stageOf(session({ state: 'transferring' }), false)).toBe('progress');
		for (const state of ['done', 'ended', 'failed'] as const) {
			expect(stageOf(session({ state }), true)).toBe('ended');
		}
	});
});

describe("the estimate, from the session's own rate", () => {
	/* The same words every estimate says while it is measuring, from the one rule in `$lib/shell/when`,
	   never a sentence of the swap's own. */
	it('says there is not enough to say yet until a rate has been measured', () => {
		expect(timeLeft({ rate_bps: null, wanted_bytes: 1000, sent_bytes: 0 })).toBe(NOT_ENOUGH_TO_SAY);
		expect(timeLeft({ rate_bps: 0, wanted_bytes: 1000, sent_bytes: 0 })).toBe(NOT_ENOUGH_TO_SAY);
		expect(timeLeft({ rate_bps: 8000, wanted_bytes: null, sent_bytes: 0 })).toBe(NOT_ENOUGH_TO_SAY);
		expect(NOT_ENOUGH_TO_SAY).toBe('Not enough to say yet');
	});

	it('divides what is left by the rate, in bits', () => {
		// 3 GB left at 10 Mbit/s: 3e9 * 8 / 1e7 = 2400 s = 40 minutes, on a five-minute step.
		const left = { rate_bps: 10_000_000, wanted_bytes: 4_000_000_000, sent_bytes: 1_000_000_000 };
		expect(timeLeft(left)).toBe('About 40 minutes left');
		expect(timeLeft({ ...left, sent_bytes: 3_990_000_000 })).toBe('Under a minute left');
		expect(timeLeft({ ...left, wanted_bytes: 10_000_000_000, sent_bytes: 0 })).toBe(
			'About 2 to 3 hours left'
		);
		expect(timeLeft({ ...left, wanted_bytes: 400_000_000_000, sent_bytes: 0 })).toBe(
			'About 3 to 4 days left'
		);
		expect(timeLeft({ ...left, wanted_bytes: 90_000_000, sent_bytes: 0 })).toBe(
			'Under 5 minutes left'
		);
	});
});

describe('the words around a swap', () => {
	it('reads a pasted token as one string, whatever wrapped it', () => {
		expect(tokenFrom('  ABCD-EFGH\n-IJKL MNOP\t\n')).toBe('ABCD-EFGH-IJKLMNOP');
	});

	it('says whether a tunnel can host in three ways', () => {
		expect(canHostWords(true)).toBe('Can start a swap');
		expect(canHostWords(false)).toBe(
			"This tunnel can't start a swap, because it wasn't created on a P2P VPN server with port forwarding on."
		);
		expect(canHostWords(null)).toBe('Not tried for a swap yet');
	});

	it("says why a session ended in the reason's own words", () => {
		expect(endedWords(session({ state: 'failed', end_reason: 'lost', sent_files: 12 }))).toBe(
			'The connection was lost. 12 files received.'
		);
		expect(endedWords(session({ state: 'ended', end_reason: 'refused' }))).toBe(
			"The codes didn't match, so nothing was sent."
		);
		expect(
			endedWords(session({ role: 'host', state: 'done', end_reason: 'done', sent_files: 1 }))
		).toBe('The swap is finished: 1 file sent.');
		expect(endedWords(session({ state: 'ended', end_reason: 'ended by them' }))).toBe(
			'The other person ended the swap. 0 files received.'
		);
	});

	it('says a run-out token and a used one as their own reasons, never as a lost connection', () => {
		const expired = endedWords(session({ role: 'host', state: 'ended', end_reason: 'expired' }));
		const used = endedWords(session({ state: 'ended', end_reason: 'used' }));
		expect(expired).toBe(
			'The token ran out before anyone joined, so nothing was sent. Start a new swap to get another token.'
		);
		expect(used).toBe(
			'That token has been used already, so nothing was sent. Ask the other person to start a new swap.'
		);
		for (const said of [expired, used]) expect(said).not.toContain('lost');
		for (const two_way of [false, true]) {
			expect(endedWords(session({ role: 'host', end_reason: 'tried', two_way }))).toBe(
				'The token was tried too often, so nothing was sent. Start a new swap.'
			);
			expect(endedWords(session({ role: 'guest', end_reason: 'tried', two_way }))).toBe(
				'That token was tried too often, so nothing was sent. Ask the other person to start a new swap.'
			);
		}
		// One way from the guest to the host: a swap, its one direction's files, each side's verb.
		const way = { offered_files: 3, wanted_files: 3, files: 3, bytes: 9, done: true };
		const back = { two_way: true, end_reason: 'done', state: 'done' as const };
		expect(
			endedWords(
				session({ ...back, role: 'host', only: 'receive', receiving: { ...way } as never })
			)
		).toBe('The swap is finished: 3 files received.');
		expect(
			endedWords(session({ ...back, role: 'guest', only: 'send', sending: { ...way } as never }))
		).toBe('The swap is finished: 3 files sent.');
		expect(endedWords(session({ state: 'ended', end_reason: 'wrong device' }))).toBe(
			'A different device answered the token, so nothing was sent.'
		);
		expect(endedWords(session({ state: 'failed', end_reason: 'disk full' }))).toBe(
			'The swap stopped because this device ran out of disk space. Free some space, then swap again.'
		);
	});

	it('groups a device id in fours', () => {
		expect(inFours('abcdefghij')).toBe('ABCD-EFGH-IJ');
		expect(inFours('ABCD-EFGH')).toBe('ABCD-EFGH');
	});
});

describe('a swap cut off by a tunnel', () => {
	it('is its own step, not an end', () => {
		expect(stageOf(session({ state: 'cut_off' }), true)).toBe('cut-off');
	});

	it('says the connection was lost and that the tries to rejoin end, with no time for them', () => {
		expect(cutOffWords({ role: 'host', token: null })).toBe(
			"The connection was lost, and a new token to send appears here if the other person's Sift can't rejoin."
		);
		expect(cutOffWords({ role: 'host', token: 'the-new-one' })).toBe(
			'The connection was lost, so send the new token below to the other person to paste in place of the old one.'
		);
		const trying = {
			role: 'guest',
			state: 'cut_off',
			rejoin_until: 1790000000,
			retry_at: 5
		} as const;
		expect(cutOffWords(trying)).toBe(
			'The connection was lost. Sift keeps trying to reach the other person, and asks you for a new token if that takes a few minutes.'
		);
		expect(gaveUp(trying)).toBe(false);
	});

	it('asks a guest that stopped dialling for the token the host shows now', () => {
		const stopped = {
			role: 'guest',
			state: 'cut_off',
			rejoin_until: 1790000000,
			retry_at: null
		} as const;
		expect(gaveUp(stopped)).toBe(true);
		expect(gaveUp({ ...stopped, role: 'host' })).toBe(false);
		expect(cutOffWords({ ...stopped, token_missed: false })).toBe(
			"The connection was lost, and Sift is still trying to reach the other person. To rejoin sooner, ask the other person for the token on the other person's screen now, then paste that token here."
		);
	});

	it('says a pasted token reached nothing, and only once Sift has stopped dialling', () => {
		const missed = {
			role: 'guest',
			state: 'cut_off',
			retry_at: null,
			token_missed: true
		} as const;
		expect(cutOffWords(missed)).toBe(
			"The token you pasted didn't reach the other person's Sift. Ask the other person for the token on the other person's screen now, then paste that token here."
		);
		expect(cutOffWords({ ...missed, retry_at: 5 })).not.toContain('The token you pasted');
	});
});

describe('what a cut-off swap leaves in place', () => {
	const NONE = { count: 0, here: '', there: '' };

	it("says a receiver's files stay in the receiver's own library", () => {
		expect(keptFiles(session({ kept_files: 1 }))).toEqual({
			count: 1,
			here: 'The file already added to your library stays there.',
			there: ''
		});
		expect(keptFiles(session({ kept_files: 92 }))).toEqual({
			count: 92,
			here: 'The 92 files already added to your library stay there.',
			there: ''
		});
		expect(keptFiles(session())).toEqual(NONE);
	});

	it('never tells a host that only sent that files were added to its own library', () => {
		const sent = { role: 'host', kept_files: 92, sent_files: 92 } as const;
		expect(keptFiles(session({ ...sent, added_files: 90 }))).toEqual({
			...NONE,
			there: "The 90 files already added to the other person's library stay there."
		});
		expect(keptFiles(session(sent))).toEqual(NONE);
	});

	it('says each library of an exchange on the host', () => {
		const both = session({
			role: 'host',
			two_way: true,
			kept_files: 5,
			sending: { ...DIRECTION, added_files: 4 },
			receiving: { ...DIRECTION, added_files: 1 }
		});
		expect(keptFiles(both)).toEqual({
			count: 1,
			here: 'The file already added to your library stays there.',
			there: "The 4 files already added to the other person's library stay there."
		});
	});
});

describe('joining a swap', () => {
	it('carries the tunnel chosen beside Join', async () => {
		await joinSwap('ABCD EFGH\n', 'f-recv', 't-harbor');
		expect(posted.at(-1)).toEqual({
			path: '/swap/join',
			body: { token: 'ABCDEFGH', dest_folder_id: 'f-recv', tunnel_id: 't-harbor' }
		});
	});
});

describe('a swap that sends and receives', () => {
	const BOTH = { two_way: true, offer: OFFER };

	it('compares the code first, then answers their offer, then watches both directions', () => {
		const offered = session({ state: 'offered', ...BOTH });
		expect(stageOf(offered, false)).toBe('code');
		expect(stageOf(offered, true)).toBe('offer');
		expect(stageOf({ ...offered, answered: true }, true)).toBe('progress');
		expect(stageOf(offered, true, true)).toBe('progress');
		// The host too: both ways, the host has an offer to answer.
		expect(stageOf(session({ role: 'host', state: 'offered', ...BOTH }), true)).toBe('offer');
		// Files moving the other way while theirs is still unanswered here: the offer comes first.
		expect(stageOf(session({ state: 'transferring', ...BOTH }), false)).toBe('offer');
		expect(stageOf(session({ state: 'transferring', ...BOTH, answered: true }), false)).toBe(
			'progress'
		);
	});

	it('says what went each way when it ends, and an older Sift in words', () => {
		const still = {
			...DIRECTION,
			bytes: 1,
			wanted_bytes: null,
			rate_bps: null,
			moving: false,
			received_files: null,
			streams: null,
			done: false
		};
		const ended = session({
			state: 'done',
			end_reason: 'done',
			two_way: true,
			sending: { ...still, offered_files: 3, wanted_files: 3, files: 3 },
			receiving: { ...still, offered_files: 1, wanted_files: 1, files: 1 }
		});
		// Both ways is an exchange, and its end says so.
		expect(endedWords(ended)).toBe('The exchange is finished: 3 files sent and 1 received.');
		expect(endedWords({ ...ended, end_reason: 'ended by them' })).toBe(
			'The other person ended the exchange. 3 files sent and 1 received.'
		);
		expect(endedWords({ ...ended, end_reason: 'refused' })).toBe(
			"The codes didn't match, so nothing was sent."
		);
		expect(endedWords(session({ state: 'ended', end_reason: 'older' }))).toContain(
			"The other person's Sift can't send files back"
		);
		// Another version of a swap: the words say which side updates, in a swap or an exchange.
		for (const two_way of [false, true]) {
			expect(endedWords(session({ state: 'ended', end_reason: 'theirs older', two_way }))).toBe(
				"The other person's Sift is older than yours, so nothing was sent. Ask the other person to update Sift, then swap again."
			);
			expect(endedWords(session({ state: 'ended', end_reason: 'mine older', two_way }))).toBe(
				"Your Sift is older than the other person's, so nothing was sent. Update Sift, then swap again."
			);
		}
	});

	it('estimates the whole by the slower direction, and only once each moving one has a pace', () => {
		const fast = {
			...DIRECTION,
			offered_files: 1,
			wanted_files: 1,
			files: 0,
			moving: true,
			received_files: null,
			streams: null,
			done: false
		};
		const both = {
			sending: { ...fast, bytes: 0, wanted_bytes: 600_000_000, rate_bps: 80_000_000 },
			receiving: { ...fast, bytes: 0, wanted_bytes: 60_000_000, rate_bps: 8_000_000 }
		};
		expect(timeLeftBothWays(both)).toBe(
			timeLeftBothWays({ sending: both.sending, receiving: null })
		);
		expect(timeLeftBothWays({ ...both, receiving: { ...both.receiving, rate_bps: null } })).toBe(
			NOT_ENOUGH_TO_SAY
		);
		expect(timeLeftBothWays({ sending: null, receiving: null })).toBe(NOT_ENOUGH_TO_SAY);
	});

	it('leaves a finished direction out of the estimate', () => {
		const slow = {
			...DIRECTION,
			offered_files: 1,
			wanted_files: 1,
			files: 1,
			moving: true,
			bytes: 0
		};
		const sending = {
			...slow,
			received_files: null,
			streams: null,
			done: false,
			wanted_bytes: 600_000_000,
			rate_bps: 80_000_000
		};
		const finished = { ...sending, done: true, wanted_bytes: 60_000_000, rate_bps: null };
		expect(timeLeftBothWays({ sending, receiving: finished })).toBe(
			timeLeftBothWays({ sending, receiving: null })
		);
	});
});

describe('what the receiver and the picks say', () => {
	it('says sent and added, and only sent where the other side says no count', () => {
		expect(sentWords(38, 30, 38)).toBe(
			"38 of 38 files sent, 30 added to the other person's library"
		);
		expect(sentWords(12, null, 38)).toBe('12 of 38 files sent');
		expect(sentWords(12, undefined, 38)).toBe('12 of 38 files sent');
		expect(addingWords({ sent_files: 38, wanted_files: 38, finished: false })).toBe(
			"Waiting for the other person's Sift to add what you sent"
		);
		expect(addingWords({ sent_files: 38, wanted_files: 38, finished: true })).toBeNull();
		expect(addingWords({ sent_files: 12, wanted_files: 38 })).toBeNull();
		expect(addingWords({ sent_files: 0, wanted_files: 0 })).toBeNull();
	});

	it('says a token their Sift did not take in plain words', () => {
		const ended = { state: 'failed', end_reason: 'not taken' } as Partial<SwapSession>;
		expect(endedWords(session({ ...ended, role: 'guest' }))).toBe(
			"The other person's Sift didn't accept that token, so nothing was sent. The token may be from a swap that has ended, so ask for the one on the other person's screen now."
		);
		expect(endedWords(session({ ...ended, role: 'host' }))).toBe(
			"The other person's Sift didn't accept that token, so nothing was sent."
		);
	});

	it('says a swap that never got through was not reached, never lost', () => {
		const ended = (end_reason: string) =>
			endedWords(session({ state: 'failed', end_reason, role: 'guest' }));
		expect(ended('not reached')).toBe(
			"Sift couldn't reach the other person's Sift, so nothing was sent. Join again with the token on the other person's screen."
		);
		expect(ended('tunnel down')).toBe(
			"Your tunnel couldn't carry the swap, so nothing was sent. Check your tunnel in Settings > Sites and Tunnels, then join again."
		);
	});

	it('says what End still waits for, by what this side does', () => {
		const sent = "Waiting for the other person's Sift to add what you sent before the swap ends.";
		const received = 'Adding the files you received to your library before the swap ends.';
		expect(endingWords(session({ role: 'host' }))).toBe(sent);
		expect(endingWords(session({ role: 'guest' }))).toBe(received);
		expect(endingWords(session({ role: 'host', two_way: true, only: 'receive' }))).toBe(received);
		expect(endingWords(session({ role: 'guest', two_way: true, only: 'send' }))).toBe(sent);
		expect(endingWords(session({ role: 'host', two_way: true }))).toBe(
			'Both sides are adding the files received whole before the exchange ends.'
		);
	});

	it('says the free space kept back apart from what the files need', () => {
		const spare = 256 * 1024 ** 2;
		const room = { fits: true, needed: 5_200_000 + spare, spare, free: 500_000_000_000 };
		expect(roomWords({ ...room, folder: 'Inbox' })).toBe(
			'There\'s room on the disk the folder "Inbox" is on: 5.2 MB needed, 268 MB always left free, 500 GB free.'
		);
	});

	it('says a key that would not open is the cause on both sides, never a lost connection', () => {
		for (const role of ['host', 'guest'] as const)
			for (const two_way of [false, true])
				expect(
					endedWords(session({ state: 'failed', end_reason: 'device key', role, two_way }))
				).toBe(
					"Sift couldn't open the key for your device id, so nothing was sent. Try the swap again."
				);
	});

	it('says received and filed, and only filed where the count is not said', () => {
		expect(receivedWords(4293, 3100, 5000)).toBe(
			'4,293 of 5,000 files received, 3,100 added to your library'
		);
		expect(receivedWords(null, 12, 38)).toBe('12 of 38 files received');
		expect(receivedWords(undefined, 12, 38)).toBe('12 of 38 files received');
	});

	it('names a pick that one mark explains, and counts the rest', () => {
		const ava = {
			kind: 'person' as const,
			id: 'p',
			name: 'Ava Example',
			mark: 'local' as const,
			files: 1200
		};
		const said = (...asked: Parameters<typeof leftOutWords>) => leftOutWords(...asked).map(wordsOf);
		expect(said([ava], 0)).toEqual(["Ava Example is kept local: 1,200 files aren't offered."]);
		const one = { ...ava, kind: 'asset' as const, name: 'holiday.mp4', mark: 'swap' as const };
		const beach = {
			id: 'b',
			name: 'beach.mp4',
			mark: null,
			by: [{ kind: 'tag' as const, id: 't', name: 'private', mark: 'local' as const }]
		};
		expect(said([one], 1, beach)).toEqual([
			"holiday.mp4 isn't offered, because the file is kept out of swaps.",
			"beach.mp4 isn't offered, because the file is filed under the tag private, which is kept local."
		]);
		// One in locked Hidden has no name to say.
		expect(said([one], 1, { ...beach, id: null, name: null })[1]).toMatch(
			/^One more file isn't offered, because the file is filed under/
		);
		expect(said([], 3)).toEqual([
			"3 files aren't offered, because the files or something the files are filed under is kept local or kept out of swaps."
		]);
		expect(said([ava], 2)[1]).toBe(
			"Another 2 files aren't offered, because the files or something the files are filed under is kept local or kept out of swaps."
		);
		expect(said([], 0)).toEqual([]);
	});
});

describe('whether Start can go', () => {
	const person = [{ kind: 'person' as const, id: 'p' }];
	const nothing = { files: 0, bytes: 0, left_out: [], left_out_other: 0 };

	it('is off for a swap that only sends and whose picks offer no file', () => {
		expect(startBlocked(nothing, person, false)).toBe(
			"None of what you picked can be sent, so there's nothing to start."
		);
		expect(sendingWords(nothing, person, false)).toBe(startBlocked(nothing, person, false));
	});

	it('is on for an exchange, for facial fingerprints, for a file, and before the weigh', () => {
		expect(startBlocked(nothing, person, true)).toBeNull();
		expect(sendingWords(nothing, person, true)).toBe(
			'You would send no files, and still receive what the other person sends.'
		);
		const faces = [{ kind: 'facial_fingerprints' as const, id: 'p' }];
		expect(startBlocked(nothing, faces, false)).toBeNull();
		expect(sendingWords(nothing, faces, false)).toBe(
			'You would send facial fingerprints and no files.'
		);
		expect(startBlocked({ ...nothing, files: 1 }, person, false)).toBeNull();
		expect(startBlocked(null, person, false)).toBeNull();
	});
});

describe('Start', () => {
	it('sends Send, Receive and Exchange as the server reads them', async () => {
		posted.length = 0;
		const picked = [{ kind: 'person' as const, id: 'p' }];
		await startSwap(picked, 't', true);
		await startSwap(picked, 't', true, 'f');
		await startSwap(picked, 't', true, 'f', 'receive');
		await startSwap(picked, 't', true, null, 'send', 'DEVICE-ONE');
		expect(posted.map((one) => one.body)).toEqual([
			{ chosen: picked, tunnel_id: 't', share_boxes: true },
			{ chosen: picked, tunnel_id: 't', share_boxes: true, dest_folder_id: 'f', two_way: true },
			{ chosen: [], tunnel_id: 't', share_boxes: true, dest_folder_id: 'f', receive: true },
			{ chosen: picked, tunnel_id: 't', share_boxes: true, for_device: 'DEVICE-ONE' }
		]);
	});
});

describe('Swap again', () => {
	const person = [{ kind: 'person' as const, id: 'p' }];
	const last = { ...AGAIN, chosen: person, tunnel_id: 't', dest_folder_id: 'f' };

	it('starts at once only with something to offer, a folder to take into, and a tunnel', () => {
		expect(againReady({ ...last, way: 'send' })).toBe(true);
		expect(againReady({ ...last, way: 'exchange' })).toBe(true);
		expect(againReady({ ...last, way: 'receive', chosen: [] })).toBe(true);
		expect(againReady({ ...last, way: 'send', chosen: [] })).toBe(false);
		expect(againReady({ ...last, way: 'receive', dest_folder_id: null })).toBe(false);
		expect(againReady({ ...last, way: 'send', tunnel_id: null })).toBe(false);
	});

	it('says who the token is for, by the name given it or its id', () => {
		expect(forWords('ABCD-EFGH', 'Hollis')).toBe(
			'This token is for Hollis only. No other device can join with it.'
		);
		expect(forWords('ABCD-EFGH', null)).toContain('is for ABCD-EFGH only.');
	});

	it('tells the host another device was refused, and that guest only that it was not taken', () => {
		expect(endedWords(session({ role: 'host', end_reason: 'other guest' }))).toContain(
			'A different device tried to join this swap'
		);
		expect(endedWords(session({ role: 'guest', end_reason: 'other guest' }))).toBe(
			"The other person's Sift didn't accept that token, so nothing was sent."
		);
	});
});

describe('the receipt of a swap that sent files', () => {
	it('says how many the other side had added only where that is not all of them', async () => {
		const { addedWords, headlineWords } = await import('./receipt');
		const there = { device: 'NBQ7', device_name: 'LAPTOP' };
		expect(addedWords({ ...there, role: 'host', files: 40, added: 31 })).toBe(
			'31 of the files had been added to the library on LAPTOP (NBQ7) when the swap ended.'
		);
		expect(addedWords({ ...there, role: 'host', files: 40, added: 40 })).toBeNull();
		expect(addedWords({ ...there, role: 'host', files: 40, added: null })).toBeNull();
		expect(addedWords({ ...there, role: 'guest', files: 40, added: 3 })).toBeNull();
		expect(headlineWords({ ...there, reason: 'not taken', two_way: false })).toBe(
			"LAPTOP (NBQ7) didn't accept the token"
		);
	});
});
