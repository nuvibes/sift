import type { paths } from './schema';
import { CLIENT_HEADER, clientKind } from '$lib/shell/client-kind';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { faultSaid, isReference } from './fault';
import { toldSoFar } from './told';
import { writeAnswered, writeSent } from './writes';

/* The one way the app talks to the server. */

export const API_PREFIX = '/api';

const MUTATING = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

/** Server paths, from the generated schema, so a typo is a build error, not a 404 at runtime. */
type WithoutPrefix<Path> = Path extends `${typeof API_PREFIX}${infer Rest}` ? Rest : never;

/** `/folders/{folder_id}/vault` -> `/folders/${string}/vault`. */
type WithValues<Path extends string> = Path extends `${infer Head}{${string}}${infer Tail}`
	? `${Head}${string}${WithValues<Tail>}`
	: Path;

export type ApiPath = WithValues<WithoutPrefix<keyof paths>>;

export class ApiError extends Error {
	readonly status: number;
	/** What the server said, when it said anything, and nothing is shown from it unless a screen
	 * asks. */
	readonly detail?: string;

	/** The field a refusal is about, where the route names one (the `Sift-Field` header): so a
	 * form can say the refusal beside that field rather than at its foot, far from what to
	 * change. */
	readonly field?: string;

	/** A sign-in refused for want of a code (`Sift-Code: asked`): the form asks for one. */
	readonly codeAsked: boolean;

	/** Whether the message is the server's own sentence for the person (`Sift-Said: words`, or a
	 * pace refusal), so a screen says it rather than a wording of its own. */
	readonly said: boolean;

	/** The refusal as the server sent it, for a screen that reads more than its sentence. */
	readonly body?: unknown;

	/** What the server's log calls this fault in Sift itself (`x-correlation-id`, on a 500 only):
	 * a search of the log for it finds that fault's line. See `Problem`. */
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

/** The header a refusal names its field in. See `ApiError.field`. */
const FIELD_HEADER = 'Sift-Field';

/** What the server wrote its line about a request under. Every answer carries one. */
const REFERENCE_HEADER = 'x-correlation-id';

/** Says a sign-in needs a code from an authenticator app. */
const CODE_HEADER = 'Sift-Code';

/** Says a refusal's detail is a finished sentence for the person, shown in place of the status's
 * own wording. */
const SAID_HEADER = 'Sift-Said';

/** Says the password, given again, turns this refusal into a yes. */
const ASKS_HEADER = 'Sift-Asks';

/** Where the password is given again; never itself asked about, or the dialog waits on itself. */
const AGAIN_PATH: ApiPath = '/auth/again';

/* Who asks for the password again: the app's one dialog, true once it was accepted. */
let askPassword: (() => Promise<boolean>) | null = null;
let asking: Promise<boolean> | null = null;

export function onPasswordAsked(ask: (() => Promise<boolean>) | null): void {
	askPassword = ask;
}

/* Every request refused together waits on one dialog. */
function passwordGiven(): Promise<boolean> {
	if (!askPassword) return Promise.resolve(false);
	asking ??= askPassword()
		.catch(() => false)
		.finally(() => (asking = null));
	return asking;
}

/** The server did not answer at all: nothing came back to read a status from. */
export class Unreachable extends Error {
	constructor() {
		super(UNREACHABLE);
		this.name = 'Unreachable';
	}
}

/** Whether a failure actually means "there is no such thing", rather than "that did not work". */
export function isMissing(error: unknown): boolean {
	return error instanceof ApiError && error.status === 404;
}

/* The CSRF token, held in memory only. It is derived from the session cookie, so it is not a
 * second secret to look after: the server recomputes it per request and compares. */
let csrfToken: string | null = null;

/** As much of whoever is signed in as says whether two answers are about the same person. */
interface Person {
	id: string;
	role: string;
}

/* Whose token it is, for a request refused after another tab moved the session. */
let person: Person | null = null;

export function setCsrfToken(token: string | null, whose: Person | null = null): void {
	person = whose && { id: whose.id, role: whose.role };
	holdToken(token);
}

/* Told each time this page's session turns out to be another than it was. */
let sessionMoved: (() => void) | null = null;

/** Hear that the session under this page was replaced, here or in another tab, or stop with null:
 * what the page holds of the session itself is then another session's. */
export function onSessionMoved(listener: (() => void) | null): void {
	sessionMoved = listener;
}

/* The one place the token changes. It is made from the session's cookie, so another token is
 * another session; the first one, and none, are a sign-in and a sign-out. */
function holdToken(token: string | null): void {
	const moved = csrfToken !== null && token !== null && token !== csrfToken;
	csrfToken = token;
	if (moved) sessionMoved?.();
}

/** Carries the CSRF token of a session the server has just moved to a new token. */
const CSRF_ANSWER_HEADER = 'Sift-Csrf';

/* How many times this page's session has moved to a new token. */
let moves = 0;

/* Writes to the sign-in routes still on their way: any of them may move the session, and each
 * settles once its answer's new token, if any, has been taken. */
const mayMove = new Set<Promise<void>>();

/* Giving the password again moves the session: the cookie changes, the old one is dead immediately,
 * and the new CSRF token comes in a header. Taken from any answer, refusal or not. */
function takeNewToken(response: Response): void {
	const token = response.headers?.get(CSRF_ANSWER_HEADER);
	if (!token) return;
	moves += 1;
	holdToken(token);
}

/* Whether the session moved after a request carrying the old cookie was sent, waiting first for
 * any sign-in write still on its way, since its answer may be the one that moves it. */
async function movedSince(sentAt: number): Promise<boolean> {
	if (moves !== sentAt) return true;
	await Promise.allSettled([...mayMove]);
	return moves !== sentAt;
}

const UNAUTHORIZED = 401;

/* Marks a write to the sign-in routes as on its way, for `movedSince`; the call returned settles
 * it once the answer's new token, if any, has been taken. Anything else settles nothing. */
function mayMoveTheSession(method: string, path: ApiPath): () => void {
	if (!MUTATING.has(method.toUpperCase()) || !path.startsWith('/auth/')) return () => {};
	let settle = (): void => {};
	const settled = new Promise<void>((done) => (settle = done));
	mayMove.add(settled);
	void settled.then(() => mayMove.delete(settled));
	return settle;
}

/* One question in the air for everything refused together. */
let askingWho: Promise<(Person & { csrf_token: string }) | null> | null = null;

/* Who the browser's cookie signs in now, or null where it signs in nobody. Asked past `send`, so a
 * refusal of this question is never itself a reason to ask it. */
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

/*
 * Whether a request refused for its session may be sent once more. The session is the browser's and
 * not this tab's: another tab gives the password again or signs in, and what this tab sent on the
 * old cookie, or under the old token, is refused. The server is asked who the cookie signs in now,
 * and only the person who sent the request has it sent again, under the token that came with it.
 */
async function stillTheirs(sender: Person | null, sentAt: number): Promise<boolean> {
	// First, or a move this tab made is asked about before its new cookie has arrived.
	const moved = await movedSince(sentAt);
	// Sent by nobody, from the sign-in screen: this tab signing in is what answers it.
	if (sender === null) return moved;
	const now = await whoNow();
	if (now === null || now.id !== sender.id || now.role !== sender.role) return false;
	setCsrfToken(now.csrf_token, now);
	return true;
}

/* The server's words for a write whose token is not the session's: what a tab holding the token of
 * a session that another tab's sign-in replaced is told. Refused before the write is looked at. */
const NOT_ITS_TOKEN = 'missing or invalid CSRF token';

function refusedItsToken(refused: ApiError, sender: Person | null): boolean {
	return sender !== null && refused.status === 403 && refused.detail === NOT_ITS_TOKEN;
}

/* Whether this refusal has the request sent once more: never one that already was. */
async function goesOnceMore(
	forItsSession: boolean,
	sent: { sender: Person | null; sentAt: number; afterMove: boolean }
): Promise<boolean> {
	return forItsSession && !sent.afterMove && stillTheirs(sent.sender, sent.sentAt);
}

/** Told of each answer while a diagnostics recording listens: the address, when it was asked
 * (`performance.now`) and the response, whose correlation id joins it to the server's line. */
export type AnswerListener = (address: string, askedAt: number, response: Response) => void;

let answered: AnswerListener | null = null;

/** Listen to every answer, or stop with null: nothing is told while nobody records. */
export function onAnswered(listener: AnswerListener | null): void {
	answered = listener;
}

/**
 * `fetch` for a request that does not go through `api` (a HEAD before a download, a file's bytes):
 * a 401 that met a session this tab or another moved after it was sent is asked once more. Never a
 * write: only a request that changes nothing may be repeated here.
 */
export async function fetchInSession(input: string, init?: RequestInit): Promise<Response> {
	const sentAt = moves;
	const sender = person;
	const askedAt = performance.now();
	const answer = await fetch(input, init);
	answered?.(input, askedAt, answer);
	if (answer.status !== UNAUTHORIZED || !(await stillTheirs(sender, sentAt))) return answer;
	return fetch(input, init);
}

/* What a failed request says. 404 is the interesting one, and it is the only one worth being
 * careful about. */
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

/* Only a fault in Sift itself has one: a refusal is explained by its own words. */
function referenceOf(response: Response): string | undefined {
	if (response.status !== 500) return undefined;
	const id = response.headers?.get(REFERENCE_HEADER) ?? '';
	return isReference(id) ? id : undefined;
}

/** What a refusal carried, or undefined where it was not JSON. */
async function bodyOf(response: Response): Promise<unknown> {
	try {
		return await response.json();
	} catch {
		return undefined;
	}
}

/** A detail that is a sentence for the person: the sign-in's pace refusals are fragments. */
const SENTENCE = /^[A-Z].*[.!?]$/;

/** The server's own words for a refusal, if it sent any and they are words. */
function detailOf(body: unknown): string | undefined {
	const detail = (body as { detail?: unknown } | null | undefined)?.detail;
	return typeof detail === 'string' ? detail : undefined;
}

interface RequestOptions {
	body?: unknown;
	/* One value per name, or SEVERAL under one name. */
	query?: Record<string, string | number | boolean | readonly string[] | undefined>;
	signal?: AbortSignal;
	// Let the request finish even if the page is going away.
	keepalive?: boolean;
	/* Take the answer as bytes rather than parsing it. */
	asBlob?: boolean;
}

/* How many requests are on their way right now. */
let inFlight = 0;

/** Whether any request is still on its way. */
export function requestsInFlight(): boolean {
	return inFlight > 0;
}

/* Reads on their way, by address. */
const reading = new Map<
	string,
	{ read: Promise<unknown>; started: number; by: typeof fetch; told: number }
>();

/** How long a read on its way is joined rather than repeated: a first draw's burst is within a
 *  frame or two, and a read that has hung for longer must not hold up a later ask of the same. */
const JOIN_MS = 250;

export async function request<T>(
	method: string,
	path: ApiPath,
	options: RequestOptions = {}
): Promise<T> {
	inFlight += 1;
	const counted = MUTATING.has(method.toUpperCase()) && writeSent();
	try {
		if (method !== 'GET' || options.signal || options.keepalive || options.asBlob) {
			return await send<T>(method, path, options);
		}
		const address = addressOf(path, options.query).toString();
		const going = reading.get(address);
		/* A copy for whoever joined, so no caller can change what another holds. */
		/* Joined only while the same `fetch` is in place: a test that stands in another one, or
		   a page that was given a new one, must not share what the old one has on its way. */
		if (
			going !== undefined &&
			going.by === globalThis.fetch &&
			/* Nor to one sent before this tab was told of a change: its answer may be from before. */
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
		// `append` per value for an array, never `set`: `set` would replace the previous one, so a
		// list of three would arrive as its last member and read as a much wider question.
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

	// A file upload is multipart, and the browser has to write the content-type itself: it carries
	// a boundary marker only it knows, so setting the header by hand produces a body the server
	// cannot parse.
	const isForm = options.body instanceof FormData;

	const headers: Record<string, string> = {};
	if (options.body !== undefined && !isForm) headers['content-type'] = 'application/json';
	// Which kind of window asked, on every request, for the records the server stamps with it.
	headers[CLIENT_HEADER] = clientKind();

	// Only on the requests that change something. A GET carrying it would put the token in more
	// places for no gain: there is nothing for it to protect there.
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
			// The session is an http-only cookie: the app cannot read it, and does not need to.
			credentials: 'same-origin',
			body,
			signal: options.signal,
			keepalive: options.keepalive
		});
	} catch (error) {
		settle();
		// Aborted by the caller is the caller's to handle; anything else is a server that did not
		// answer.
		if (options.signal?.aborted || (error instanceof Error && error.name === 'AbortError')) {
			throw error;
		}
		throw new Unreachable();
	}
	takeNewToken(response);
	settle();
	answered?.(url.toString(), askedAt, response);

	if (!response.ok) {
		/* Sent on a cookie the session has since moved away from: sent once more with the new token
		 * rather than read as signed out. Safe for a write: this 401 is given before a route runs. */
		const sent = { sender, sentAt, afterMove };
		if (await goesOnceMore(endsTheSession(response), sent)) {
			return send<T>(method, path, options, again, true);
		}
		const refused = await refusalOf(response);
		// The same, where another tab's sign-in began a session this tab has no token of.
		if (await goesOnceMore(refusedItsToken(refused, sender), sent)) {
			return send<T>(method, path, options, again, true);
		}
		// Sent once more, body and all (a FormData is read afresh), after the password is given.
		if (!again && path !== AGAIN_PATH && asksPassword(response) && (await passwordGiven())) {
			return send<T>(method, path, options, true, afterMove);
		}
		throw refused;
	}

	if (response.status === 204) return undefined as T;
	if (options.asBlob) return (await response.blob()) as T;
	return (await response.json()) as T;
}

/* What a refusal says, after the session-wide answers to it have been acted on. */
async function refusalOf(response: Response): Promise<ApiError> {
	if (endsTheSession(response)) onSessionEnded();
	if (locksTheSession(response)) onSessionLocked();
	const body = await bodyOf(response);
	const detail = detailOf(body);
	// A sentence the server wrote for the person (`Sift-Said: words`, or a pace refusal, which
	// any route may answer) is said as it stands. Never a 404's, which says nothing about why.
	const said =
		(response.headers?.get(SAID_HEADER) === 'words' && response.status !== 404) ||
		(response.status === 429 && SENTENCE.test(detail ?? ''));
	const inWords = said && detail ? detail : undefined;
	const reference = inWords === undefined ? referenceOf(response) : undefined;
	const fault = reference === undefined ? undefined : faultSaid(reference);
	return new ApiError(
		response.status,
		inWords ?? fault ?? messageFor(response.status),
		// A fault's as well: half the screens say the detail where there is one.
		fault ?? detail,
		response.headers?.get(FIELD_HEADER) ?? undefined,
		response.headers?.get(CODE_HEADER) === 'asked',
		inWords !== undefined,
		body,
		reference
	);
}

/* The session has ended underneath somebody who is still looking at the app. */
function endsTheSession(response: Response): boolean {
	return response.status === 401 && response.headers.get('www-authenticate') === 'Session';
}

function asksPassword(response: Response): boolean {
	return response.status === 403 && response.headers?.get(ASKS_HEADER) === 'password';
}

/* Sift is locked on this session. A different answer from a 401 and it has to stay different. */
const LOCKED = 423;

function locksTheSession(response: Response): boolean {
	return response.status === LOCKED && response.headers.get('sift-locked') === 'session';
}

/* Screens a session refusal must NEVER navigate away from. */
const NO_SESSION_TO_END_HERE = ['/connect', '/setup', '/login', '/invite'];

function noSessionToEndHere(): boolean {
	if (typeof window === 'undefined') return false;
	return NO_SESSION_TO_END_HERE.some((path) => window.location.pathname.startsWith(path));
}

function onSessionLocked(): void {
	if (typeof window === 'undefined') return;
	if (noSessionToEndHere()) return;
	if (window.location.pathname.startsWith('/locked')) return;
	// A full load, for the reason the sign-out below does one: everything the page is holding was
	// fetched while the session was open, and the point of locking is that it stops being on screen.
	window.location.replace('/locked');
}

function onSessionEnded(): void {
	if (typeof window === 'undefined') return;
	/* `/login` is not checked again below: two guards where either one alone holds is a rule no
	 * test can fail on, so breaking one of them would go unnoticed. */
	if (noSessionToEndHere()) return;
	// A full load rather than a client-side navigation, deliberately.
	window.location.replace('/login');
}

export const api = {
	get: <T>(path: ApiPath, options?: RequestOptions) => request<T>('GET', path, options),
	post: <T>(path: ApiPath, options?: RequestOptions) => request<T>('POST', path, options),
	put: <T>(path: ApiPath, options?: RequestOptions) => request<T>('PUT', path, options),
	patch: <T>(path: ApiPath, options?: RequestOptions) => request<T>('PATCH', path, options),
	del: <T>(path: ApiPath, options?: RequestOptions) => request<T>('DELETE', path, options),
	/* A POST whose answer is a file rather than JSON. */
	postForFile: (path: ApiPath, body: unknown) => request<Blob>('POST', path, { body, asBlob: true })
};
