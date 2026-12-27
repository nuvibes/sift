import { createServer, request, type IncomingMessage, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { HOST, PORT } from './own';

/*
 * The application behind a door that keeps every picture waiting until it is told to let them go.
 *
 * A route handler cannot stand for a slow picture: the browser hands it the request before a
 * connection is taken, so nothing queues. This is a real server on a port of its own, so the
 * browser's few connections to one address fill up as they do against a busy install.
 */

const APP = { host: HOST, port: PORT };
const PICTURE = /\/(crop|cover|thumb)$/;
/** One grey pixel: what a picture let go is answered with. */
const PIXEL = Buffer.from('R0lGODlhAQABAIAAAMLCwgAAACH5BAAAAAAALAAAAAABAAEAAAICRAEAOw==', 'base64');

/** What a read of the made-up library is answered with; nothing passes it on to the application. */
export type Answer = (url: URL) => unknown | Promise<unknown>;

export interface Door {
	/** Where the page is opened, in place of the application's own address. */
	at: string;
	/** The pictures holding a connection now, by path. */
	held: () => string[];
	/** The reads that reached the server since the last `forget`, by address. */
	reads: () => URL[];
	forget: () => void;
	/** Answer every picture, those held and those still to come. */
	letGo: () => void;
	close: () => Promise<void>;
}

export async function holdPictures(answer: Answer): Promise<Door> {
	const waiting = new Map<ServerResponse, string>();
	let holding = true;
	let reads: URL[] = [];

	function picture(response: ServerResponse): void {
		response.writeHead(200, { 'content-type': 'image/gif', 'cache-control': 'no-store' });
		response.end(PIXEL);
	}

	function passOn(asked: IncomingMessage, response: ServerResponse): void {
		const headers = { ...asked.headers, host: `${APP.host}:${APP.port}` };
		// The application refuses a write from an address that is not its own.
		if (headers.origin) headers.origin = `http://${APP.host}:${APP.port}`;
		delete headers.referer;
		const on = request(
			{ ...APP, path: asked.url, method: asked.method, headers, agent: false },
			(from) => {
				response.writeHead(from.statusCode ?? 502, from.headers);
				from.pipe(response);
			}
		);
		on.on('error', () => response.destroy());
		asked.pipe(on);
	}

	const server = createServer(async (asked, response) => {
		const url = new URL(asked.url ?? '/', `http://${APP.host}`);
		if (PICTURE.test(url.pathname)) {
			if (!holding) return picture(response);
			waiting.set(response, url.pathname);
			response.on('close', () => waiting.delete(response));
			return;
		}
		if (asked.method === 'GET' && url.pathname.startsWith('/api/')) {
			reads.push(url);
			const made = await answer(url);
			if (made !== undefined) {
				response.writeHead(200, { 'content-type': 'application/json' });
				response.end(JSON.stringify(made));
				return;
			}
		}
		passOn(asked, response);
	});
	// The live connection is not part of this: refused, the page reads without it.
	server.on('upgrade', (_asked, socket) => socket.destroy());
	await new Promise<void>((ready) => server.listen(0, APP.host, ready));

	return {
		at: `http://${APP.host}:${(server.address() as AddressInfo).port}`,
		held: () => [...waiting.values()],
		reads: () => reads,
		forget: () => (reads = []),
		letGo: () => {
			holding = false;
			for (const response of [...waiting.keys()]) picture(response);
			waiting.clear();
		},
		close: async () => {
			server.closeAllConnections();
			await new Promise((done) => server.close(done));
		}
	};
}
