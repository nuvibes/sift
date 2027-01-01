import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { reply } from '../test/electron-stub';
import { type Arriving, type Fetch, markerFiles, markFailed, transferTo } from './transfer';

let temp: string;
let at: Arriving;

beforeEach(() => {
	temp = fs.mkdtempSync(path.join(os.tmpdir(), 'sift-transfer-'));
	const finished = path.join(temp, 'somewhere', 'clip.mp4');
	at = { partial: `${finished}.partial`, finished };
});

afterEach(() => {
	fs.rmSync(temp, { recursive: true, force: true });
});

const URL_ASKED = 'http://192.168.1.5:5171/api/assets/A/stream';

function answering(...answers: (Response | Error)[]): Fetch & { asked: string[] } {
	const asked: string[] = [];
	const impl = async (url: string): Promise<Response> => {
		asked.push(url);
		const next = answers.shift();
		if (next instanceof Error) throw next;
		return next ?? reply(null, { ok: false });
	};
	return Object.assign(impl, { asked });
}

describe('the markers', () => {
	it('marks the file done, before it renames it into place', async () => {
		await transferTo(answering(reply('hello')), URL_ASKED, {}, at, 5, () => {});

		expect(fs.existsSync(markerFiles(at).done)).toBe(true);
		expect(fs.existsSync(markerFiles(at).failed)).toBe(false);
	});

	it.runIf(process.platform === 'win32')(
		'carries the mark it is given under its finished name',
		async () => {
			const zone = '[ZoneTransfer]\r\nZoneId=3\r\n';
			await transferTo(answering(reply('hello')), URL_ASKED, {}, at, 5, () => {}, zone);
			expect(fs.readFileSync(`${at.finished}:Zone.Identifier`, 'utf8')).toBe(zone);
		}
	);

	it('marks a failure, so a reader is not left waiting out its patience', async () => {
		const written = await transferTo(
			answering(reply(null, { ok: false })),
			URL_ASKED,
			{},
			at,
			5,
			() => {}
		);

		expect(written).toBeNull();
		expect(fs.existsSync(markerFiles(at).failed)).toBe(true);
	});

	it('does not inherit what a previous attempt said about itself', async () => {
		fs.mkdirSync(path.dirname(at.partial), { recursive: true });
		fs.writeFileSync(markerFiles(at).failed, '');

		await transferTo(answering(reply('hello')), URL_ASKED, {}, at, 5, () => {});

		expect(fs.existsSync(markerFiles(at).failed)).toBe(false);
	});

	it('can be marked failed from outside, for a transfer whose process has gone', () => {
		fs.mkdirSync(path.dirname(at.partial), { recursive: true });

		markFailed(at);

		expect(fs.existsSync(markerFiles(at).failed)).toBe(true);
	});

	it('does not throw when the folder it would mark in is already gone', () => {
		expect(() => markFailed(at)).not.toThrow();
	});
});

describe('the transfer', () => {
	it('writes the bytes and answers where they went', async () => {
		const fetchImpl = answering(reply('hello'));

		const written = await transferTo(fetchImpl, URL_ASKED, {}, at, 5, () => {});

		expect(written).toBe(at.finished);
		expect(fs.readFileSync(at.finished, 'utf8')).toBe('hello');
		expect(fetchImpl.asked[0]).toBe(URL_ASKED);
	});

	it('sends the headers it was given', async () => {
		const seen: Record<string, string>[] = [];
		const fetchImpl: Fetch = async (_url, init) => {
			seen.push(init.headers);
			return reply('hello');
		};

		await transferTo(fetchImpl, URL_ASKED, { Cookie: 'sift=abc' }, at, 5, () => {});

		expect(seen[0]).toEqual({ Cookie: 'sift=abc' });
	});

	it('reuses a file it already has rather than fetching twice', async () => {
		const fetchImpl = answering(reply('hello'));
		const first = await transferTo(fetchImpl, URL_ASKED, {}, at, 5, () => {});

		const second = await transferTo(fetchImpl, URL_ASKED, {}, at, 5, () => {});

		expect(second).toBe(first);
		expect(fetchImpl.asked).toHaveLength(1);
	});

	it('leaves nothing behind when the transfer fails', async () => {
		const dies = {
			ok: true,
			body: new ReadableStream<Uint8Array>({
				start(controller) {
					controller.enqueue(new TextEncoder().encode('half'));
					controller.error(new Error('the network went away'));
				}
			})
		} as unknown as Response;

		expect(await transferTo(answering(dies), URL_ASKED, {}, at, 5, () => {})).toBeNull();
		expect(fs.existsSync(at.partial)).toBe(false);
		expect(fs.existsSync(at.finished)).toBe(false);

		const retried = await transferTo(answering(reply('whole')), URL_ASKED, {}, at, 5, () => {});
		expect(fs.readFileSync(retried as string, 'utf8')).toBe('whole');
	});

	it('leaves nothing behind a moment after the transfer fails either', async () => {
		const dies = {
			ok: true,
			body: new ReadableStream<Uint8Array>({
				start(controller) {
					controller.error(new Error('the network went away'));
				}
			})
		} as unknown as Response;

		expect(await transferTo(answering(dies), URL_ASKED, {}, at, 5, () => {})).toBeNull();
		await new Promise((resolve) => setTimeout(resolve, 150));

		expect(fs.existsSync(at.partial)).toBe(false);
		expect(fs.existsSync(at.finished)).toBe(false);
	});

	it('gives up on a stream that closed itself before the first bytes arrived', async () => {
		const unopenable = { ...at, partial: path.join(temp, 'gone', 'clip.mp4.partial') };
		const late = {
			ok: true,
			body: new ReadableStream<Uint8Array>({
				async pull(controller) {
					await new Promise((resolve) => setTimeout(resolve, 100));
					controller.enqueue(new TextEncoder().encode('late'));
				}
			})
		} as unknown as Response;

		const outcome = await Promise.race([
			transferTo(answering(late), URL_ASKED, {}, unopenable, 4, () => {}),
			new Promise((resolve) => setTimeout(() => resolve('still waiting'), 2000))
		]);

		expect(outcome).toBeNull();
		expect(fs.existsSync(unopenable.finished)).toBe(false);
	});

	it('says how far along it is, and finishes on the real total', async () => {
		const reports: [number, number | null][] = [];

		await transferTo(answering(reply('hello')), URL_ASKED, {}, at, 5, (received, total) =>
			reports.push([received, total])
		);

		expect(reports.at(-1)).toEqual([5, 5]);
	});

	it('answers nothing when the server cannot be reached', async () => {
		const written = await transferTo(
			answering(new Error('ECONNREFUSED')),
			URL_ASKED,
			{},
			at,
			5,
			() => {}
		);

		expect(written).toBeNull();
		expect(fs.existsSync(markerFiles(at).failed)).toBe(true);
	});
});
