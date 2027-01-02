import { randomBytes, timingSafeEqual } from 'node:crypto';
import * as http from 'node:http';
import type { AddressInfo } from 'node:net';

import type { LibraryList, Settled } from '../../shared/bridge';
import type { FirewallReport, FirewallScope } from './firewall';
import { linesAsked, log } from './log';
import type { StartWithWindows } from './startup';
import type { StorageReport } from './storage';
import type { UpdateOutcome } from './update';
import type { ShellLog } from './verbs';

export interface LinkSharing {
	enabled: boolean;
	live: boolean;
	address: string | null;
	port: number;
}

export interface ShellActs {
	machine(): string | null;
	startup: StartWithWindows | null;
	sharing(): LinkSharing;
	firewall(): Promise<FirewallReport>;
	openFirewall(scope: FirewallScope): Promise<FirewallReport>;
	setSharing(on: boolean): Promise<Deferred<Settled>>;
	storage(): Promise<LinkStorage>;
	moveStorage(folder: string): Promise<Deferred<Settled>>;
	update(): Promise<Deferred<UpdateOutcome>>;
	log(lines: number): ShellLog;
	libraries(): LibraryList;
	openLibrary(dataDir: string): Promise<Deferred<Settled>>;
}

export interface Deferred<T> {
	answer: T;
	after?: () => Promise<void>;
}

export interface LastMove extends Settled {
	left: string[];
}

export interface LinkStorage extends StorageReport {
	lastMove: LastMove | null;
}

export interface ShellLink {
	url: string;
	token: string;
	close(): Promise<void>;
}

export interface ShellFacts {
	machine: string | null;
	startsWithWindows: boolean | null;
	sharing: LinkSharing;
}

const MAX_BODY = 1024;

export function carriesToken(header: string | undefined, token: string): boolean {
	if (typeof header !== 'string' || !header.startsWith('Bearer ')) return false;
	const given = Buffer.from(header.slice('Bearer '.length));
	const wanted = Buffer.from(token);
	return given.length === wanted.length && timingSafeEqual(given, wanted);
}

function answer(response: http.ServerResponse, status: number, body: unknown): void {
	const text = JSON.stringify(body);
	response.writeHead(status, {
		'content-type': 'application/json',
		'content-length': Buffer.byteLength(text)
	});
	response.end(text);
}

const TOO_BIG = Symbol('too-big');

function readBody(request: http.IncomingMessage): Promise<unknown> {
	return new Promise((resolve) => {
		let size = 0;
		const parts: Buffer[] = [];
		request.on('data', (chunk: Buffer) => {
			size += chunk.length;
			if (size > MAX_BODY) {
				resolve(TOO_BIG);
				return;
			}
			parts.push(chunk);
		});
		request.on('end', () => {
			if (size > MAX_BODY) return;
			try {
				resolve(JSON.parse(Buffer.concat(parts).toString('utf8')) as unknown);
			} catch {
				resolve(undefined);
			}
		});
	});
}

function field(body: unknown, name: string): unknown {
	return typeof body === 'object' && body !== null
		? (body as Record<string, unknown>)[name]
		: undefined;
}

export interface Done {
	status: number;
	body: unknown;
	after?: () => Promise<void>;
}

function deferred<T>(taken: Deferred<T>): Done {
	const done: Done = { status: 200, body: taken.answer };
	if (taken.after !== undefined) done.after = taken.after;
	return done;
}

function named(value: unknown): string | null {
	return typeof value === 'string' && value !== '' ? value : null;
}

export async function act(
	acts: ShellActs,
	method: string,
	path: string,
	body: unknown
): Promise<Done> {
	return (
		(await machineAct(acts, method, path, body)) ??
		(await storageAct(acts, method, path, body)) ?? {
			status: 404,
			body: { detail: 'No such act.' }
		}
	);
}

async function machineAct(
	acts: ShellActs,
	method: string,
	path: string,
	body: unknown
): Promise<Done | null> {
	if (method === 'GET' && path === '/facts') {
		const facts: ShellFacts = {
			machine: acts.machine(),
			startsWithWindows: acts.startup?.read() ?? null,
			sharing: acts.sharing()
		};
		return { status: 200, body: facts };
	}
	if (method === 'PUT' && path === '/start-with-windows') {
		const on = field(body, 'on') === true;
		const now = acts.startup?.write(on) ?? null;
		log.info('shell_link.start_with_windows', { on, now });
		return { status: 200, body: { startsWithWindows: now } };
	}
	if (method === 'GET' && path === '/firewall') {
		return { status: 200, body: await acts.firewall() };
	}
	if (method === 'POST' && path === '/firewall') {
		const scope: FirewallScope = field(body, 'scope') === 'any' ? 'any' : 'private';
		log.info('shell_link.open_firewall', { scope });
		return { status: 200, body: await acts.openFirewall(scope) };
	}
	if (method === 'PUT' && path === '/sharing') {
		const on = field(body, 'on') === true;
		log.info('shell_link.sharing', { on });
		return deferred(await acts.setSharing(on));
	}
	return null;
}

async function storageAct(
	acts: ShellActs,
	method: string,
	path: string,
	body: unknown
): Promise<Done | null> {
	if (method === 'GET' && path === '/storage') {
		return { status: 200, body: await acts.storage() };
	}
	if (method === 'POST' && path === '/storage/move') {
		const folder = named(field(body, 'folder'));
		if (folder === null) return { status: 400, body: { detail: 'Name one folder.' } };
		log.info('shell_link.move_storage', {});
		return deferred(await acts.moveStorage(folder));
	}
	if (method === 'POST' && path === '/update') {
		log.info('shell_link.update', {});
		return deferred(await acts.update());
	}
	if (method === 'GET' && path === '/log') {
		return { status: 200, body: acts.log(linesAsked(field(body, 'lines'))) };
	}
	if (method === 'GET' && path === '/libraries') {
		return { status: 200, body: acts.libraries() };
	}
	if (method === 'POST' && path === '/libraries/open') {
		const dataDir = named(field(body, 'dataDir'));
		if (dataDir === null) return { status: 400, body: { detail: 'Name one library.' } };
		log.info('shell_link.open_library', {});
		return deferred(await acts.openLibrary(dataDir));
	}
	return null;
}

export function openShellLink(
	acts: ShellActs,
	token: string = randomBytes(32).toString('hex')
): Promise<ShellLink> {
	const server = http.createServer((request, response) => {
		void (async () => {
			if (!carriesToken(request.headers.authorization, token)) {
				answer(response, 401, { detail: 'Not this launch.' });
				return;
			}
			const [path = '', query = ''] = (request.url ?? '').split('?');
			const body =
				request.method === 'GET'
					? Object.fromEntries(new URLSearchParams(query))
					: await readBody(request);
			if (body === TOO_BIG) {
				answer(response, 413, { detail: 'Every act takes one word.' });
				return;
			}
			try {
				const done = await act(acts, request.method ?? '', path, body);
				const after = done.after;
				if (after !== undefined) {
					response.once('finish', () => {
						void after().catch((error: unknown) => {
							log.warning('shell_link.after_failed', {
								path,
								reason: error instanceof Error ? error.message : String(error)
							});
						});
					});
				}
				answer(response, done.status, done.body);
			} catch (error) {
				log.warning('shell_link.failed', {
					path,
					reason: error instanceof Error ? error.message : String(error)
				});
				answer(response, 500, { detail: "Sift couldn't finish that action." });
			}
		})();
	});
	return new Promise((resolve, reject) => {
		server.once('error', reject);
		server.listen(0, '127.0.0.1', () => {
			const { port } = server.address() as AddressInfo;
			resolve({
				url: `http://127.0.0.1:${port}`,
				token,
				close: () => new Promise((done) => server.close(() => done()))
			});
		});
	});
}
