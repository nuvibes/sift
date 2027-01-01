import { createServer, request, type IncomingMessage, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { HOST, PORT } from './own';

// quirk: Playwright's route takes a request before the browser takes a connection, so nothing queues

const APP = { host: HOST, port: PORT };
const PICTURE = /\/(crop|cover|thumb)$/;
const PIXEL = Buffer.from('R0lGODlhAQABAIAAAMLCwgAAACH5BAAAAAAALAAAAAABAAEAAAICRAEAOw==', 'base64');

export type Answer = (url: URL) => unknown | Promise<unknown>;

export interface Door {
	at: string;
	held: () => string[];
	reads: () => URL[];
	forget: () => void;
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
