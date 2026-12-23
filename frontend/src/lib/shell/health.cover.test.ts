// SPDX-License-Identifier: AGPL-3.0-or-later
/* The engine the library is kept in, and the reads that carried the most rows. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchHealth, sqliteEngine } from './health';

function answers(body: unknown, ok = true): ReturnType<typeof vi.fn> {
	const fetched = vi.fn(async () => ({ ok, json: async () => body }) as unknown as Response);
	vi.stubGlobal('fetch', fetched);
	return fetched;
}

afterEach(() => {
	vi.unstubAllGlobals();
});

describe('which SQLite the server runs on', () => {
	it('is the version, and whether it carries the fix, asked as whoever is signed in', async () => {
		const fetched = answers({ sqlite: { version: '3.51.3', wal_reset_fixed: true } });
		expect(await sqliteEngine()).toEqual({ version: '3.51.3', fixed: true });
		expect(fetched).toHaveBeenCalledExactlyOnceWith('/health', { credentials: 'same-origin' });

		answers({ sqlite: { version: '3.50.0', wal_reset_fixed: false } });
		expect(await sqliteEngine()).toEqual({ version: '3.50.0', fixed: false });
	});

	for (const [who, body] of [
		['somebody who is not an admin', { status: 'ok' }],
		['an answer with nothing in it', null],
		['a version that is not words', { sqlite: { version: 3, wal_reset_fixed: true } }],
		['a fix nobody answered for', { sqlite: { version: '3.51.3' } }]
	] as const) {
		it(`is nothing, never unfixed, for ${who}`, async () => {
			answers(body);
			expect(await sqliteEngine()).toBeNull();
		});
	}

	it('is nothing where the server refuses, whatever it sent along', async () => {
		answers({ sqlite: { version: '3.51.3', wal_reset_fixed: true } }, false);
		expect(await sqliteEngine()).toBeNull();
	});

	it('is nothing where the server cannot be reached', async () => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => {
				throw new TypeError('unreachable');
			})
		);
		expect(await sqliteEngine()).toBeNull();
	});
});

describe('the reads that carried the most rows', () => {
	const widest = async (rows: unknown) => {
		answers({ loop: { worst_lag_seconds: 0, held_count: 0 }, widest_reads: rows });
		return (await fetchHealth())?.widest;
	};
	const wide = { read: 'select a', widest_rows: 900, runs: 2, total_rows: 1000 };

	it('are read in the order the server ranked them', async () => {
		expect(await widest([wide, { ...wide, read: 'select b', widest_rows: 40 }])).toEqual([
			{ read: 'select a', widestRows: 900, runs: 2, totalRows: 1000 },
			{ read: 'select b', widestRows: 40, runs: 2, totalRows: 1000 }
		]);
	});

	it('leave out a row with no words or a number missing, never drawn as none', async () => {
		const rows = [
			null,
			{ ...wide, read: '' },
			{ ...wide, read: 7 },
			{ ...wide, total_rows: undefined },
			wide
		];
		expect((await widest(rows))?.map((one) => one.read)).toEqual(['select a']);
	});
});
