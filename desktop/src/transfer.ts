import * as fs from 'node:fs';
import * as path from 'node:path';

import { markFromElsewhere } from './zone';

export interface Arriving {
	partial: string;
	finished: string;
}

export type Progress = (received: number, total: number | null) => void;

export function markerFiles(at: Arriving): { done: string; failed: string } {
	return { done: `${at.partial}.done`, failed: `${at.partial}.failed` };
}

export function mark(file: string): void {
	try {
		fs.writeFileSync(file, '');
	} catch {}
}

export function markFailed(at: Arriving): void {
	mark(markerFiles(at).failed);
}

const PROGRESS_INTERVAL_MS = 500;

export type Fetch = (url: string, init: { headers: Record<string, string> }) => Promise<Response>;

export async function transferTo(
	fetchImpl: Fetch,
	url: string,
	headers: Record<string, string>,
	at: Arriving,
	total: number | null,
	onProgress: Progress,
	zone: string | null = null
): Promise<string | null> {
	if (fs.existsSync(at.finished)) return at.finished;
	fs.mkdirSync(path.dirname(at.finished), { recursive: true });
	const marks = markerFiles(at);
	fs.rmSync(marks.done, { force: true });
	fs.rmSync(marks.failed, { force: true });

	let response: Response;
	try {
		response = await fetchImpl(url, { headers });
	} catch {
		mark(marks.failed);
		return null;
	}
	if (!response.ok || response.body === null) {
		mark(marks.failed);
		return null;
	}

	const out = fs.createWriteStream(at.partial);
	out.on('error', () => {});
	let received = 0;
	let announced = 0;

	try {
		for await (const chunk of streamOf(response.body)) {
			await write(out, chunk);
			received += chunk.byteLength;
			const now = Date.now();
			if (now - announced >= PROGRESS_INTERVAL_MS) {
				announced = now;
				onProgress(received, total);
			}
		}
	} catch {
		await closed(out);
		fs.rmSync(at.partial, { force: true });
		mark(marks.failed);
		return null;
	}
	await new Promise<void>((resolve) => out.end(resolve));
	mark(marks.done);
	markFromElsewhere(at.partial, zone);
	fs.renameSync(at.partial, at.finished);
	onProgress(received, total);
	return at.finished;
}

async function* streamOf(body: ReadableStream<Uint8Array>): AsyncGenerator<Uint8Array> {
	const reader = body.getReader();
	try {
		for (;;) {
			const { done, value } = await reader.read();
			if (done) return;
			if (value !== undefined) yield value;
		}
	} finally {
		reader.releaseLock();
	}
}

export function closed(out: fs.WriteStream): Promise<void> {
	return new Promise((resolve) => {
		if (out.closed) {
			resolve();
			return;
		}
		out.once('close', () => resolve());
		out.destroy();
	});
}

function write(out: fs.WriteStream, chunk: Uint8Array): Promise<void> {
	return new Promise((resolve, reject) => {
		out.write(chunk, (error) => (error ? reject(error) : resolve()));
	});
}
