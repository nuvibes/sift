/* A file moved away before or while a cell plays it: never attached or converted, on any path. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { Cell } from './cell.svelte';

const file = (id: string, media_type = 'video') => ({
	id,
	media_type,
	duration_ms: 1000,
	thumb: true,
	art: null,
	original_filename: null,
	favorite: false,
	rating: null,
	concealed: false,
	width: 1920,
	height: 1080
});

type Ask = { id: string; fallback: boolean };

let files: ReturnType<typeof file>[] = [];
/** The files no copy of which can be read now. */
let moved = new Set<string>();
let route = 'direct';
let asks: Ask[] = [];

beforeEach(() => {
	localStorage.clear();
	files = [file('a'), file('b'), file('c')];
	moved = new Set();
	route = 'direct';
	asks = [];
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/assets') return { items: files, total: files.length };
		if (path === '/assets/k') return file('k');
		return { sprite: null, vcodec: 'hevc', bit_depth: 8 };
	});
	vi.spyOn(api, 'post').mockImplementation(async (path: string, options?: unknown) => {
		const id = path.split('/')[2];
		const fallback = Boolean((options as { query?: { fallback?: boolean } })?.query?.fallback);
		asks.push({ id, fallback });
		// The server decides how it would play the file, and says beside it that no copy can be read.
		return {
			route: fallback ? 'transcode' : route,
			streamable: true,
			url: `/${id}/${fallback ? 'hls' : 'stream'}`,
			reason: '',
			unreadable: moved.has(id) ? 'gone' : null,
			scan_queued: false
		};
	});
});

async function playing(end: 'loop_all' | 'once' = 'loop_all'): Promise<Cell> {
	const cell = new Cell();
	cell.orderBy(null);
	cell.endBehaviour = end;
	await cell.restart();
	return cell;
}

describe('a file moved before the cell asks', () => {
	it('is stepped over on the first load', async () => {
		moved.add('a');
		const cell = await playing();
		expect(cell.playing?.id).toBe('b');
	});

	it('gives way when the cell is put on it', async () => {
		moved.add('k');
		const cell = new Cell();
		cell.orderBy(null);
		await cell.startOn(file('k') as never);
		expect(cell.playing?.id).toBe('a');
	});

	it('gives way when a wall is taken up again on it', async () => {
		moved.add('k');
		const cell = new Cell();
		cell.orderBy(null);
		await cell.resumeOn(cell.saved, { kind: 'file', id: 'k' }, 4);
		expect(cell.playing?.id).toBe('a');
	});

	it('is stepped over by Play through, found ahead or not', async () => {
		moved.add('b');
		const found = await playing();
		found.started();
		await vi.waitFor(() => expect(found.nextUp).toBe('c'));
		await found.ended();
		expect(found.playing?.id).toBe('c');

		const asked = await playing();
		await asked.ended();
		expect(asked.playing?.id).toBe('c');
	});

	it('is stepped over by Back, to the one before it', async () => {
		const cell = await playing();
		await cell.advance();
		await cell.advance();
		moved.add('b');
		await cell.back();
		expect(cell.playing?.id).toBe('a');
		expect(cell.hasBack).toBe(false);
	});

	it('leaves the cell as it is where Back has nothing it can reach', async () => {
		const cell = await playing();
		await cell.advance();
		moved.add('a');
		await cell.back();
		expect(cell.playing?.id).toBe('b');
		expect(cell.state).toBe('ready');
		expect(cell.hasBack).toBe(false);
	});
});

describe('a file moved after the cell asked', () => {
	it('is never converted when the element refuses it', async () => {
		const cell = await playing();
		moved.add('a');
		await cell.refused();
		expect(asks).toContainEqual({ id: 'a', fallback: true });
		expect(cell.playing?.id).toBe('b');
		expect(cell.plan?.route).toBe('direct');
	});

	it('is said as out of reach where the cell holds on it', async () => {
		const cell = await playing('once');
		moved.add('a');
		await cell.refused();
		expect(cell.playing?.id).toBe('a');
		expect(cell.state).toBe('failed');
		expect(cell.unreachable).toBe(true);
	});

	it('is said as out of reach for a picture and a conversion, neither of which is converted', async () => {
		files = [file('a', 'image')];
		const picture = await playing('once');
		moved.add('a');
		await picture.refused();
		expect(picture.unreachable).toBe(true);

		moved.clear();
		files = [file('a')];
		route = 'transcode';
		const converted = await playing('once');
		moved.add('a');
		await converted.refused();
		expect(converted.unreachable).toBe(true);
		expect(asks.some((one) => one.fallback)).toBe(false);
	});

	it('does not count against its codec', async () => {
		localStorage.setItem('sift.played-codecs', '["hevc"]');
		const cell = await playing('once');
		await vi.waitFor(() => expect(cell.facts?.vcodec).toBe('hevc'));
		moved.add('a');
		await cell.refused();
		expect(localStorage.getItem('sift.played-codecs')).toBe('["hevc"]');
	});

	it('is moved on from when its stalled stream is asked for again', async () => {
		const cell = await playing();
		moved.add('a');
		await cell.reconnecting();
		expect(cell.playing?.id).toBe('b');
	});

	it('is left alone when it can be read, plays again, or the ask fails', async () => {
		const cell = await playing();
		await cell.reconnecting();
		expect(cell.playing?.id).toBe('a');

		moved.add('a');
		const asked = cell.reconnecting();
		cell.position = 5;
		await asked;
		expect(cell.playing?.id).toBe('a');

		vi.mocked(api.post).mockRejectedValue(new Error('timed out'));
		await cell.reconnecting();
		expect(cell.playing?.id).toBe('a');
	});
});

describe('a cell with nothing left it can reach', () => {
	it('says so rather than that it stopped at the end', async () => {
		const cell = await playing();
		for (const one of files) moved.add(one.id);
		await cell.ended();
		expect(cell.state).toBe('stopped');
		expect(cell.unreachable).toBe(true);
	});

	it('says so about a file another cell is on, which it would have shared', async () => {
		files = [file('a')];
		moved.add('a');
		const cell = new Cell();
		cell.orderBy(null);
		cell.elsewhere = () => new Set(['a']);
		await cell.restart();
		expect(cell.state).toBe('nothing_here');
		expect(cell.unreachable).toBe(true);
	});

	it('does not say so of a run that ended having stepped over one', async () => {
		moved.add('b');
		files = [file('a'), file('b')];
		const cell = await playing('once');
		await cell.advance();
		expect(cell.state).toBe('stopped');
		expect(cell.unreachable).toBe(false);
	});

	it('goes on once its files can be read again, and not before', async () => {
		for (const one of files) moved.add(one.id);
		const cell = await playing();
		expect([cell.state, cell.unreachable]).toEqual(['nothing_here', true]);
		asks = [];
		await cell.lookAgain();
		expect(asks, 'one file is asked for, not the whole run').toHaveLength(1);
		expect([cell.state, cell.unreachable]).toEqual(['nothing_here', true]);

		moved.clear();
		await cell.lookAgain();
		expect([cell.state, cell.playing?.id, cell.unreachable]).toEqual(['ready', 'a', false]);
	});

	it('goes on with the file it held, from where it had got to', async () => {
		const cell = await playing('once');
		await cell.advance();
		cell.position = 7;
		moved.add('b');
		await cell.refused();
		expect([cell.state, cell.unreachable]).toEqual(['failed', true]);
		moved.clear();
		await cell.lookAgain();
		expect([cell.state, cell.playing?.id, cell.resumeAt]).toEqual(['ready', 'b', 7]);
	});

	it('leaves a cell somebody moved on meanwhile, and one that is playing', async () => {
		const cell = await playing('once');
		asks = [];
		await cell.lookAgain();
		expect(asks).toEqual([]);

		moved.add('a');
		await cell.refused();
		moved.clear();
		const asked = cell.lookAgain();
		await cell.advance();
		await asked;
		expect(cell.playing?.id).toBe('b');
	});

	it('forgets it when the server says the file is gone and the next can be played', async () => {
		const cell = await playing('once');
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(404, 'gone'));
		await cell.refused();
		expect(cell.unreachable).toBe(true);
		await cell.advance();
		expect(cell.playing?.id).toBe('b');
		expect(cell.unreachable).toBe(false);
	});
});
