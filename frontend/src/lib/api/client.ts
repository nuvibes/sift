import type { AddressOf, Answer, Rest } from './by-address';
import type { paths } from './schema';
import { CLIENT_HEADER, clientKind } from '$lib/shell/client-kind';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { faultSaid, isReference } from './fault';
import { toldSoFar } from './told';
import { writeAnswered, writeSent } from './writes';

export const API_PREFIX = '/api';

const MUTATING = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

type WithoutPrefix<Path> = Path extends `${typeof API_PREFIX}${infer Rest}` ? Rest : never;

type WithValues<Path extends string> = Path extends `${infer Head}{${string}}${infer Tail}`
	? `${Head}${string}${WithValues<Tail>}`
	: Path;

export type ApiPath = WithValues<WithoutPrefix<keyof paths>>;

export class ApiError extends Error {
	readonly status: number;
	readonly detail?: string;

	readonly field?: string;

	readonly codeAsked: boolean;

	readonly said: boolean;

	readonly body?: unknown;

	readonly reference?: string;

	constructor(
		status: number,
		message: string,
		detail?: string,
		field?: string,
		codeAsked = false,
		said = false,
		body?: unknown,
		reference?: string
	) {
		super(message);
		this.name = 'ApiError';
		this.status = status;
		this.detail = detail;
		this.field = field;
		this.codeAsked = codeAsked;
		this.said = said;
		this.body = body;
		this.reference = reference;
	}
}

const FIELD_HEADER = 'Sift-Field';

const REFERENCE_HEADER = 'x-correlation-id';

const CODE_HEADER = 'Sift-Code';

const SAID_HEADER = 'Sift-Said';

const ASKS_HEADER = 'Sift-Asks';

const AGAIN_PATH: ApiPath = '/auth/again';

let askPassword: (() => Promise<boolean>) | null = null;
let asking: Promise<boolean> | null = null;

export function onPasswordAsked(ask: (() => Promise<boolean>) | null): void {
	askPassword = ask;
}

function passwordGiven(): Promise<boolean> {
	if (!askPassword) return Promise.resolve(false);
	asking ??= askPassword()
		.catch(() => false)
		.finally(() => (asking = null));
	return asking;
}

export class Unreachable extends Error {
	constructor() {
		super(UNREACHABLE);
		this.name = 'Unreachable';
	}
}

export function isMissing(error: unknown): boolean {
	return error instanceof ApiError && error.status === 404;
}

let csrfToken: string | null = null;

interface Person {
	id: string;
	role: string;
}

let person: Person | null = null;

export function setCsrfToken(token: string | null, whose: Person | null = null): void {
	person = whose && { id: whose.id, role: whose.role };
	holdToken(token);
}

let sessionMoved: (() => void) | null = null;

export function onSessionMoved(listener: (() => void) | null): void {
	sessionMoved = listener;
}

function holdToken(token: string | null): void {
	const moved = csrfToken !== null && token !== null && token !== csrfToken;
	csrfToken = token;
	if (moved) sessionMoved?.();
}

const CSRF_ANSWER_HEADER = 'Sift-Csrf';

let moves = 0;

const mayMove = new Set<Promise<void>>();

function takeNewToken(response: Response): void {
	const token = response.headers?.get(CSRF_ANSWER_HEADER);
	if (!token) return;
	moves += 1;
	holdToken(token);
}

async function movedSince(sentAt: number): Promise<boolean> {
	if (moves !== sentAt) return true;
	await Promise.allSettled([...mayMove]);
	return moves !== sentAt;
}

const UNAUTHORIZED = 401;

function mayMoveTheSession(method: string, path: ApiPath): () => void {
	if (!MUTATING.has(method.toUpperCase()) || !path.startsWith('/auth/')) return () => {};
	let settle = (): void => {};
	const settled = new Promise<void>((done) => (settle = done));
	mayMove.add(settled);
	void settled.then(() => mayMove.delete(settled));
	return settle;
}

let askingWho: Promise<(Person & { csrf_token: string }) | null> | null = null;

function whoNow(): Promise<(Person & { csrf_token: string }) | null> {
	askingWho ??= fetch(new URL(`${API_PREFIX}/auth/me`, window.location.origin), {
		headers: { [CLIENT_HEADER]: clientKind() },
		credentials: 'same-origin'
	})
		.then((response) => (response.ok ? response.json() : null))
		.catch(() => null)
		.finally(() => (askingWho = null));
	return askingWho;
}

async function stillTheirs(sender: Person | null, sentAt: number): Promise<boolean> {
	const moved = await movedSince(sentAt);
	if (sender === null) return moved;
	const now = await whoNow();
	if (now === null || now.id !== sender.id || now.role !== sender.role) return false;
	setCsrfToken(now.csrf_token, now);
	return true;
}

const NOT_ITS_TOKEN = 'missing or invalid CSRF token';

function refusedItsToken(refused: ApiError, sender: Person | null): boolean {
	return sender !== null && refused.status === 403 && refused.detail === NOT_ITS_TOKEN;
}

async function goesOnceMore(
	forItsSession: boolean,
	sent: { sender: Person | null; sentAt: number; afterMove: boolean }
): Promise<boolean> {
	return forItsSession && !sent.afterMove && stillTheirs(sent.sender, sent.sentAt);
}

export type AnswerListener = (address: string, askedAt: number, response: Response) => void;

let answered: AnswerListener | null = null;

export function onAnswered(listener: AnswerListener | null): void {
	answered = listener;
}

export async function fetchInSession(input: string, init?: RequestInit): Promise<Response> {
	const sentAt = moves;
	const sender = person;
	const askedAt = performance.now();
	const answer = await fetch(input, init);
	answered?.(input, askedAt, answer);
	if (answer.status !== UNAUTHORIZED || !(await stillTheirs(sender, sentAt))) return answer;
	return fetch(input, init);
}

function messageFor(status: number): string {
	switch (status) {
		case 400:
			return 'Something was wrong with that request.';
		case 401:
			return 'Sign in first.';
		case 403:
			return "You don't have permission to do that.";
		case 404:
			return "Sift couldn't find that.";
		case 409:
			return 'That was already done.';
		case 422:
			return "Some of those details aren't valid.";
		case 429:
			return 'Too many attempts. Wait a moment and try again.';
		default:
			return status >= 500
				? 'Something went wrong. Try again in a moment.'
				: "Sift couldn't do that. Try again in a moment.";
	}
}

function referenceOf(response: Response): string | undefined {
	if (response.status !== 500) return undefined;
	const id = response.headers?.get(REFERENCE_HEADER) ?? '';
	return isReference(id) ? id : undefined;
}

async function bodyOf(response: Response): Promise<unknown> {
	try {
		return await response.json();
	} catch {
		return undefined;
	}
}

const SENTENCE = /^[A-Z].*[.!?]$/;

function detailOf(body: unknown): string | undefined {
	const detail = (body as { detail?: unknown } | null | undefined)?.detail;
	return typeof detail === 'string' ? detail : undefined;
}

interface RequestOptions {
	body?: unknown;
	query?: Record<string, string | number | boolean | readonly string[] | undefined>;
	signal?: AbortSignal;
	keepalive?: boolean;
	asBlob?: boolean;
}

let inFlight = 0;

export function requestsInFlight(): boolean {
	return inFlight > 0;
}

const reading = new Map<
	string,
	{ read: Promise<unknown>; started: number; by: typeof fetch; told: number }
>();

const JOIN_MS = 250;

async function request<T>(method: string, path: ApiPath, options: RequestOptions = {}): Promise<T> {
	inFlight += 1;
	const counted = MUTATING.has(method.toUpperCase()) && writeSent();
	try {
		if (method !== 'GET' || options.signal || options.keepalive || options.asBlob) {
			return await send<T>(method, path, options);
		}
		const address = addressOf(path, options.query).toString();
		const going = reading.get(address);
		if (
			going !== undefined &&
			going.by === globalThis.fetch &&
			going.told === toldSoFar() &&
			performance.now() - going.started < JOIN_MS
		) {
			return structuredClone(await going.read) as T;
		}
		const read = send<T>(method, path, options);
		const entry = { read, started: performance.now(), by: globalThis.fetch, told: toldSoFar() };
		reading.set(address, entry);
		try {
			return await read;
		} finally {
			if (reading.get(address) === entry) reading.delete(address);
		}
	} finally {
		inFlight -= 1;
		writeAnswered(counted);
	}
}

function addressOf(path: ApiPath, query: RequestOptions['query']): URL {
	const url = new URL(API_PREFIX + path, window.location.origin);
	for (const [key, value] of Object.entries(query ?? {})) {
		if (value === undefined) continue;
		if (Array.isArray(value)) for (const one of value) url.searchParams.append(key, String(one));
		else url.searchParams.set(key, String(value));
	}
	return url;
}

async function send<T>(
	method: string,
	path: ApiPath,
	options: RequestOptions,
	again = false,
	afterMove = false
): Promise<T> {
	const url = addressOf(path, options.query);

	// quirk: A browser writes the multipart boundary only when the content-type header is left unset
	const isForm = options.body instanceof FormData;

	const headers: Record<string, string> = {};
	if (options.body !== undefined && !isForm) headers['content-type'] = 'application/json';
	headers[CLIENT_HEADER] = clientKind();

	if (MUTATING.has(method.toUpperCase()) && csrfToken) {
		headers['x-csrf-token'] = csrfToken;
	}

	const body =
		options.body === undefined
			? undefined
			: isForm
				? (options.body as FormData)
				: JSON.stringify(options.body);

	const sentAt = moves;
	const sender = person;
	const settle = mayMoveTheSession(method, path);

	let response: Response;
	const askedAt = performance.now();
	try {
		response = await fetch(url, {
			method,
			headers,
			credentials: 'same-origin',
			body,
			signal: options.signal,
			keepalive: options.keepalive
		});
	} catch (error) {
		settle();
		if (options.signal?.aborted || (error instanceof Error && error.name === 'AbortError')) {
			throw error;
		}
		throw new Unreachable();
	}
	takeNewToken(response);
	settle();
	answered?.(url.toString(), askedAt, response);

	if (!response.ok) {
		const sent = { sender, sentAt, afterMove };
		if (await goesOnceMore(endsTheSession(response), sent)) {
			return send<T>(method, path, options, again, true);
		}
		const refused = await refusalOf(response);
		if (await goesOnceMore(refusedItsToken(refused, sender), sent)) {
			return send<T>(method, path, options, again, true);
		}
		if (!again && path !== AGAIN_PATH && asksPassword(response) && (await passwordGiven())) {
			return send<T>(method, path, options, true, afterMove);
		}
		throw refused;
	}

	if (response.status === 204) return undefined as T;
	if (options.asBlob) return (await response.blob()) as T;
	return (await response.json()) as T;
}

async function refusalOf(response: Response): Promise<ApiError> {
	if (endsTheSession(response)) onSessionEnded();
	if (locksTheSession(response)) onSessionLocked();
	const body = await bodyOf(response);
	const detail = detailOf(body);
	const said =
		(response.headers?.get(SAID_HEADER) === 'words' && response.status !== 404) ||
		(response.status === 429 && SENTENCE.test(detail ?? ''));
	const inWords = said && detail ? detail : undefined;
	const reference = inWords === undefined ? referenceOf(response) : undefined;
	const fault = reference === undefined ? undefined : faultSaid(reference);
	return new ApiError(
		response.status,
		inWords ?? fault ?? messageFor(response.status),
		fault ?? detail,
		response.headers?.get(FIELD_HEADER) ?? undefined,
		response.headers?.get(CODE_HEADER) === 'asked',
		inWords !== undefined,
		body,
		reference
	);
}

function endsTheSession(response: Response): boolean {
	return response.status === 401 && response.headers.get('www-authenticate') === 'Session';
}

function asksPassword(response: Response): boolean {
	return response.status === 403 && response.headers?.get(ASKS_HEADER) === 'password';
}

const LOCKED = 423;

function locksTheSession(response: Response): boolean {
	return response.status === LOCKED && response.headers.get('sift-locked') === 'session';
}

const NO_SESSION_TO_END_HERE = ['/connect', '/setup', '/login', '/invite'];

function noSessionToEndHere(): boolean {
	if (typeof window === 'undefined') return false;
	return NO_SESSION_TO_END_HERE.some((path) => window.location.pathname.startsWith(path));
}

function onSessionLocked(): void {
	if (typeof window === 'undefined') return;
	if (noSessionToEndHere()) return;
	if (window.location.pathname.startsWith('/locked')) return;
	window.location.replace('/locked');
}

function onSessionEnded(): void {
	if (typeof window === 'undefined') return;
	if (noSessionToEndHere()) return;
	window.location.replace('/login');
}

export const api = {
	get: <const Path extends AddressOf<'get'>>(path: Path, ...given: Rest<'get', Path>) =>
		request<Answer<'get', Path>>('GET', path as ApiPath, given[0] as RequestOptions),
	post: <const Path extends AddressOf<'post'>>(path: Path, ...given: Rest<'post', Path>) =>
		request<Answer<'post', Path>>('POST', path as ApiPath, given[0] as RequestOptions),
	put: <const Path extends AddressOf<'put'>>(path: Path, ...given: Rest<'put', Path>) =>
		request<Answer<'put', Path>>('PUT', path as ApiPath, given[0] as RequestOptions),
	patch: <const Path extends AddressOf<'patch'>>(path: Path, ...given: Rest<'patch', Path>) =>
		request<Answer<'patch', Path>>('PATCH', path as ApiPath, given[0] as RequestOptions),
	del: <const Path extends AddressOf<'delete'>>(path: Path, ...given: Rest<'delete', Path>) =>
		request<Answer<'delete', Path>>('DELETE', path as ApiPath, given[0] as RequestOptions),
	file: <const Path extends AddressOf<'get'>>(path: Path, ...given: Rest<'get', Path>) =>
		request<Blob>('GET', path as ApiPath, { ...(given[0] as RequestOptions), asBlob: true }),
	postForFile: <const Path extends AddressOf<'post'>>(path: Path, ...given: Rest<'post', Path>) =>
		request<Blob>('POST', path as ApiPath, { ...(given[0] as RequestOptions), asBlob: true })
};
