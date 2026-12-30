// SPDX-License-Identifier: AGPL-3.0-or-later
/* The first screen of a start, drawn by the shell from a few kilobytes it holds itself: a sign-in
 * form whose fields take typing the moment they are drawn and keep it while the server starts, or a
 * plain starting screen where there is nobody to sign in yet. No bundle, no font file, no script:
 * the form's one behaviour, sending what was typed, is `door-preload.ts`. */

import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { app, ipcMain, type CookiesSetDetails, type WebContents } from 'electron';

import type { LibraryCheck } from './backend';
import { log } from './log';

/** The shell's own route the door is served at (`shellpage.ts`). */
export const DOOR_ROUTE = '/door';

/** A door with a form, or one that only says Sift is starting. */
export type DoorKind = 'sign-in' | 'starting';

/** The press, page to shell. Written out in `door-preload.ts` too, which can import nothing. */
export const DOOR_SIGN_IN = 'sift:doorSignIn';
/** How the press is getting on, shell to page. Written out in `door-preload.ts` too. */
export const DOOR_STATE = 'sift:doorState';
/** The library's check after an update, shell to page: how far it is, or null while there is none. Written out in `door-preload.ts` too. */
export const DOOR_START = 'sift:doorStart';

/* The display strings' ellipsis, by its code point: the source stays ASCII. */
const ELLIPSIS = String.fromCodePoint(0x2026);

/** Every word the door puts on screen, in one place. The rest are the server's own. */
export const DOOR_WORDS = {
	heading: 'Sign in',
	username: 'Username',
	password: 'Password',
	code: 'Code',
	codeHelp: 'From your authenticator app, or one of your backup codes.',
	action: 'Sign in',
	starting: `Starting Sift${ELLIPSIS}`,
	libraryCheck: `Checking your library after an update${ELLIPSIS}`,
	libraryCheckWhy:
		'The whole library file is read before an update changes it, so damage is found first.',
	refused: 'Incorrect username or password.',
	busy: 'A sign-in for that username is already being checked. Try again in a moment.',
	unreached: "Sift didn't answer. Try again in a moment."
} as const;

/** What a press waits in: the server starting, or the server checking it. */
export type DoorState = 'starting' | 'checking';

/** How far the check is, as the door draws it: one line, and the bar's percentage. */
export interface CheckShown {
	said: string;
	percent: number;
}

const UNITS = ['B', 'kB', 'MB', 'GB', 'TB'];

/** What the door shows of the library's check, empty before the server has said how far it is.
 *  The server counts low (`QuickCheck.progress`), so what is read is said as the least it can be.
 *  What follows the reading has no length known ahead, so no time. */
export function checkShown(check: LibraryCheck): Partial<CheckShown> {
	const { read, whole, secondsLeft } = check;
	if (read === undefined || !whole) return {};
	const step = Math.min(Math.floor(Math.log10(whole) / 3), UNITS.length - 1);
	const size = (bytes: number): string => (bytes / 1000 ** step).toFixed(step === 0 ? 0 : 1);
	const all = `${size(whole)} ${UNITS[step]}`;
	if (read >= whole)
		return { said: `All ${all} read. Finishing the check${ELLIPSIS}`, percent: 100 };
	const minutes = secondsLeft === undefined ? 0 : Math.round(secondsLeft / 60);
	const left =
		secondsLeft === undefined
			? ''
			: secondsLeft < 60
				? ', under a minute left'
				: `, about ${minutes} ${minutes === 1 ? 'minute' : 'minutes'} left`;
	return {
		said: `${read > 0 ? 'At least ' : ''}${size(read)} of ${all} read${left}`,
		percent: Math.floor((read / whole) * 100)
	};
}

/** The answer to a press: nothing more to do, or the sentence to show under the fields, with
 *  `code` when the server asks for a code as well. */
export type DoorAnswer = { ok: true } | { ok: false; problem: string; code?: true };

/** What was typed: the pair, and the code once the server has asked for one. */
export interface Typed {
	username: string;
	password: string;
	code?: string;
}

/** The header a server's 401 carries when the pair was right and a code is needed too. */
export const CODE_ASKED_HEADER = 'sift-code';

/* Six digits, or a ten-character backup code, with room for spaces and dashes typed with them. */
const MOST_CODE = 32;

/* The longest either field may be: far past any real one, and short enough that a page cannot
 * hand the shell a megabyte. */
const MOST_TYPED = 1024;

const HEX = /^[0-9a-fA-F]{6}$/;

/** The door's address: which door, on which canvas colour (six hex digits, no `#`). */
export function doorAddress(origin: string, kind: DoorKind, canvas: string): string {
	const colour = canvas.replace(/^#/, '');
	return `${origin}${DOOR_ROUTE}?kind=${kind}&canvas=${HEX.test(colour) ? colour : '0a0b10'}`;
}

const CSS = (canvas: string): string => `
:root{color-scheme:dark;font:15px/1.45 system-ui,"Segoe UI",sans-serif;color:#eef1f6;background:#${canvas}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:52px 16px 16px}
.bar{position:fixed;inset:0 0 auto 0;height:36px;-webkit-app-region:drag}
.card{text-align:center;display:flex;flex-direction:column;gap:16px;width:100%;max-width:380px;padding:16px 32px 32px;border-radius:20px;background:#101219;border:1px solid #232838;box-shadow:0 28px 64px -16px rgba(0,0,0,.8),0 0 0 1px rgba(255,255,255,.06)}
.logo{align-self:center;height:32px;width:auto}
h1{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);margin:0}
label{display:flex;flex-direction:column;gap:6px;font-size:13px;color:#a4acbc}
input{font:inherit;color:#eef1f6;background:#0a0b10;border:1px solid #333a4b;border-radius:10px;padding:9px 12px;outline:none}
input:focus{border-color:#4d87fe;box-shadow:0 0 0 1px #4d87fe}
.problem{margin:0;color:#ff8a8a;font-size:14px}
.check{display:flex;flex-direction:column;gap:8px;font-size:13px;color:#a4acbc}
.problem:empty,[hidden]{display:none}
.help{font-size:12px}
button{font:inherit;font-weight:600;color:#fff;background:#2563eb;border:0;border-radius:10px;padding:10px 16px;cursor:pointer}
button:hover{background:#3b78f0}
button[aria-busy="true"]{opacity:.75;cursor:progress}
.starting{margin:0;color:#a4acbc}
.check p{margin:0}
.check progress{width:100%;height:6px;accent-color:#4d87fe}
#door-check-said{font-variant-numeric:tabular-nums}
`;

/* The lockup the app's own sign-in card draws, from the client's files the shell serves. */
const LOGO = '<img class="logo" src="/brand/lockup-dark.svg" alt="Sift" height="32">';

/* The library's check after an update: what is being done and why, and how far it is. Only the
 * first line is announced; the figures move every few seconds. */
function check(heading: boolean): string {
	const w = DOOR_WORDS;
	return (
		`<div class="check" id="door-check" hidden>` +
		(heading ? `<p role="status">${w.libraryCheck}</p>` : '') +
		`<p>${w.libraryCheckWhy}</p>` +
		`<progress id="door-check-bar" max="100" value="0" aria-labelledby="door-check-said" hidden></progress>` +
		`<p id="door-check-said"></p></div>`
	);
}

function form(): string {
	const w = DOOR_WORDS;
	return (
		`<form class="card" id="door" method="post" autocomplete="on">${LOGO}<h1>${w.heading}</h1>` +
		`<label>${w.username}<input id="door-username" name="username" type="text" autocomplete="username" autocapitalize="none" spellcheck="false" autofocus required maxlength="${MOST_TYPED}"></label>` +
		`<label>${w.password}<input id="door-password" name="password" type="password" autocomplete="current-password" required maxlength="${MOST_TYPED}"></label>` +
		`<label id="door-code-row" hidden>${w.code}<input id="door-code" name="code" type="text" inputmode="numeric" autocomplete="one-time-code" spellcheck="false" maxlength="${MOST_CODE}"><span class="help">${w.codeHelp}</span></label>` +
		`<p class="problem" id="door-problem" role="alert"></p>` +
		`<button id="door-action" type="submit" data-action="${w.action}" data-starting="${w.starting}">${w.action}</button>` +
		check(true) +
		`</form>`
	);
}

function starting(): string {
	return `<div class="card">${LOGO}<p class="starting" id="door-starting" role="status" data-starting="${DOOR_WORDS.starting}" data-library-check="${DOOR_WORDS.libraryCheck}">${DOOR_WORDS.starting}</p>${check(false)}</div>`;
}

/** The whole page and the policy it is served under: its one style block named by hash, no
 *  script at all, and a form that can be sent nowhere by the page itself. */
export function doorPage(kind: DoorKind, canvas: string): { html: string; policy: string } {
	const style = CSS(HEX.test(canvas) ? canvas : '0a0b10');
	const hash = createHash('sha256').update(style, 'utf8').digest('base64');
	const html =
		`<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Sift</title>` +
		`<style>${style}</style></head><body><div class="bar"></div>` +
		`${kind === 'sign-in' ? form() : starting()}</body></html>`;
	const policy =
		`default-src 'none'; style-src 'sha256-${hash}'; img-src 'self'; script-src 'none'; ` +
		`form-action 'none'; base-uri 'none'; frame-ancestors 'none'`;
	return { html, policy };
}

/** The door's page for a request to the shell's scheme, or null when the request is not for it. */
export function doorResponse(url: URL): Response | null {
	if (url.pathname !== DOOR_ROUTE) return null;
	const kind: DoorKind = url.searchParams.get('kind') === 'sign-in' ? 'sign-in' : 'starting';
	const { html, policy } = doorPage(kind, url.searchParams.get('canvas') ?? '');
	return new Response(html, {
		headers: {
			'content-type': 'text/html; charset=utf-8',
			'content-security-policy': policy,
			'cache-control': 'no-store'
		}
	});
}

/* --- Whether a library has somebody to sign in ------------------------------------------------ */

function accountsFile(): string {
	return path.join(app.getPath('userData'), 'door.json');
}

function readAccounts(): Record<string, boolean> {
	try {
		const parsed: unknown = JSON.parse(fs.readFileSync(accountsFile(), 'utf8'));
		if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
		return Object.fromEntries(
			Object.entries(parsed).filter(
				(entry): entry is [string, boolean] => typeof entry[1] === 'boolean'
			)
		);
	} catch {
		return {};
	}
}

const keyOf = (dataDir: string): string => path.resolve(dataDir).toLowerCase();

/** Whether the door for `dataDir` is a form: what its server last said, or, before it has said
 *  anything, whether this copy has opened that library before. */
export function hasAccount(dataDir: string, openedBefore: boolean): boolean {
	return readAccounts()[keyOf(dataDir)] ?? openedBefore;
}

/** Keep what the server said about `dataDir` for the next start's door. */
export function noteAccount(dataDir: string, has: boolean): void {
	const kept = readAccounts();
	if (kept[keyOf(dataDir)] === has) return;
	try {
		const target = accountsFile();
		fs.mkdirSync(path.dirname(target), { recursive: true });
		fs.writeFileSync(`${target}.tmp`, JSON.stringify({ ...kept, [keyOf(dataDir)]: has }), 'utf8');
		fs.renameSync(`${target}.tmp`, target);
	} catch (err) {
		log.warning('door.unkept', { reason: err instanceof Error ? err.message : String(err) });
	}
}

/* --- The press, held until the server answers ------------------------------------------------ */

/** The cookie jar the window's pages read: the default session's. */
export interface Jar {
	get(filter: { url: string; name: string }): Promise<{ value: string }[]>;
	set(details: CookiesSetDetails): Promise<void>;
}

/** A `Set-Cookie` line as the jar takes it, for `origin`; null for a line that sets nothing. */
export function cookieFrom(origin: string, line: string, now: number): CookiesSetDetails | null {
	const [pair = '', ...attributes] = line.split(';').map((part) => part.trim());
	const equals = pair.indexOf('=');
	if (equals <= 0) return null;
	const details: CookiesSetDetails = {
		url: origin,
		name: pair.slice(0, equals),
		value: pair.slice(equals + 1),
		path: '/'
	};
	for (const attribute of attributes) {
		const [key = '', value = ''] = attribute.split('=').map((part) => part.trim());
		const name = key.toLowerCase();
		if (name === 'httponly') details.httpOnly = true;
		else if (name === 'secure') details.secure = true;
		else if (name === 'path' && value !== '') details.path = value;
		else if (name === 'max-age') {
			const seconds = Number(value);
			if (!Number.isFinite(seconds) || seconds <= 0) return null;
			details.expirationDate = Math.floor(now / 1000) + seconds;
		} else if (name === 'samesite') {
			const lowered = value.toLowerCase();
			details.sameSite =
				lowered === 'strict' ? 'strict' : lowered === 'none' ? 'no_restriction' : 'lax';
		}
	}
	return details;
}

/** Send the typed pair to the server's own sign-in, and put the cookies it sets into the jar the
 *  window's pages read, as the page's own sign-in would have. */
export async function postSignIn(
	origin: string,
	typed: Typed,
	jar: Jar,
	send: typeof fetch = fetch,
	now: () => number = Date.now
): Promise<DoorAnswer> {
	/* The device this window already is, so a sign-in here is not counted as a new one. */
	const device = (await jar.get({ url: origin, name: 'sift_device' }).catch(() => []))[0]?.value;
	let response: Response;
	try {
		response = await send(`${origin}/api/auth/login`, {
			method: 'POST',
			headers: {
				'content-type': 'application/json',
				'sift-client': 'app',
				...(device === undefined ? {} : { cookie: `sift_device=${device}` })
			},
			body: JSON.stringify({
				username: typed.username,
				password: typed.password,
				...(typed.code === undefined ? {} : { code: typed.code })
			}),
			signal: AbortSignal.timeout(30_000)
		});
	} catch {
		return { ok: false, problem: DOOR_WORDS.unreached };
	}
	if (response.ok) {
		for (const line of response.headers.getSetCookie()) {
			const cookie = cookieFrom(origin, line, now());
			if (cookie !== null) await jar.set(cookie);
		}
		return { ok: true };
	}
	const detail = async (): Promise<string | null> => {
		const said = (await response.json().catch(() => null)) as { detail?: unknown } | null;
		return typeof said?.detail === 'string' ? said.detail : null;
	};
	if (response.status === 429) return { ok: false, problem: (await detail()) ?? DOOR_WORDS.busy };
	/* The pair was right and a code is wanted: asked for first, and a wrong one says why. */
	if (response.status === 401 && response.headers.get(CODE_ASKED_HEADER) === 'asked') {
		const problem = typed.code === undefined ? '' : ((await detail()) ?? DOOR_WORDS.refused);
		return { ok: false, problem, code: true };
	}
	if (response.status === 401 || response.status === 422) {
		return { ok: false, problem: DOOR_WORDS.refused };
	}
	/* A sign-in refused from where it was made (403), with the server's own reason. */
	if (response.status === 403)
		return { ok: false, problem: (await detail()) ?? DOOR_WORDS.refused };
	return { ok: false, problem: DOOR_WORDS.unreached };
}

/** Whether the server at `origin` still needs its first admin; null when it did not say. */
export async function needsSetup(
	origin: string,
	send: typeof fetch = fetch
): Promise<boolean | null> {
	try {
		const response = await send(`${origin}/api/auth/status`, {
			signal: AbortSignal.timeout(10_000)
		});
		if (!response.ok) return null;
		const said = (await response.json()) as { needs_setup?: unknown };
		return typeof said.needs_setup === 'boolean' ? said.needs_setup : null;
	} catch {
		return null;
	}
}

/** How a door's start ended: signed in through it, or there was nobody to sign in. */
export type DoorOutcome = 'signed in' | 'no account';

/** One start's sign-in door: presses are held until `serverReady`, then sent once each. */
export class Door {
	private origin: string | null = null;
	private readonly waiting: ((origin: string) => void)[] = [];
	private finish!: (outcome: DoorOutcome) => void;
	private inflight: Promise<DoorAnswer> | null = null;
	/** Settles when somebody has signed in through the door, or there is nobody to sign in. */
	readonly settled: Promise<DoorOutcome>;

	constructor(
		/** The door's page, the only sender a press is taken from; null once it has gone. */
		readonly page: () => WebContents | null,
		private readonly jar: Jar,
		private readonly send: typeof fetch = fetch
	) {
		this.settled = new Promise((done) => (this.finish = done));
	}

	/** The page's press. Held while the server starts, then checked; the answer is the page's. A
	 *  second press while one is out is answered with the first one's answer. */
	press(typed: Typed): Promise<DoorAnswer> {
		this.inflight ??= this.check(typed).finally(() => (this.inflight = null));
		return this.inflight;
	}

	private async check(typed: Typed): Promise<DoorAnswer> {
		const origin = this.origin ?? (await this.untilReady());
		this.tell('checking');
		const answer = await postSignIn(origin, typed, this.jar, this.send);
		if (answer.ok) this.finish('signed in');
		return answer;
	}

	private untilReady(): Promise<string> {
		this.tell('starting');
		return new Promise((ready) => this.waiting.push(ready));
	}

	/** The server at `origin` answers: a held press goes now. Settles as the door's start ends. */
	async serverReady(origin: string): Promise<DoorOutcome> {
		if ((await needsSetup(origin, this.send)) === true) {
			this.finish('no account');
			return this.settled;
		}
		this.origin = origin;
		for (const ready of this.waiting.splice(0)) ready(origin);
		return this.settled;
	}

	private tell(state: DoorState): void {
		const page = this.page();
		if (page !== null && !page.isDestroyed()) page.send(DOOR_STATE, state);
	}
}

/** Tell the door's page what the start is doing; both doors say it in place of their starting
 *  words. A page that is not a door hears nothing it listens for. */
export function tellStart(page: WebContents | null, check: LibraryCheck | null): void {
	if (page === null || page.isDestroyed()) return;
	page.send(DOOR_START, check === null ? null : checkShown(check));
}

/** A press as the page sent it: two strings of a sane length and maybe a code, or null. */
export function typedFrom(username: unknown, password: unknown, code?: unknown): Typed | null {
	if (typeof username !== 'string' || typeof password !== 'string') return null;
	if (username.length > MOST_TYPED || password.length > MOST_TYPED) return null;
	if (code === undefined) return { username, password };
	if (typeof code !== 'string' || code === '' || code.length > MOST_CODE) return null;
	return { username, password, code };
}

/** Where this start's door would ask: whether a form could be answered there at all (this copy's own
 *  library, past first run), the library's data folder, and whether this copy has opened it before. */
export interface DoorStart {
	answerable: boolean;
	dataDir: string;
	known: boolean;
}

/* The door this start is waiting on, while it is open. */
let open: Door | null = null;

/** Open this start's door: a form only where somebody can be signed in, else it says Sift is starting. */
export function openDoor(start: DoorStart, page: () => WebContents | null, jar: Jar): DoorKind {
	open = start.answerable && hasAccount(start.dataDir, start.known) ? new Door(page, jar) : null;
	return open === null ? 'starting' : 'sign-in';
}

/** Settles once somebody has signed in through the open door, the server at `origin` says there is
 *  nobody to sign in yet, or the door has `gone`; immediately with no door. Keeps what the server said. */
export async function throughTheDoor(
	origin: string,
	gone: Promise<void>,
	dataDir: string
): Promise<void> {
	const door = open;
	if (door === null) return;
	const outcome = await Promise.race([
		door.serverReady(origin),
		gone.then(() => 'door gone' as const)
	]);
	if (outcome !== 'door gone') noteAccount(dataDir, outcome === 'signed in');
	open = null;
}

/** Take presses from the door's own page and from nothing else. Called once, before any window. */
export function registerDoor(door: () => Door | null = () => open): void {
	ipcMain.handle(
		DOOR_SIGN_IN,
		async (event, username: unknown, password: unknown, code?: unknown) => {
			const open = door();
			const typed = typedFrom(username, password, code);
			if (open === null || typed === null || event.sender !== open.page()) {
				return { ok: false, problem: DOOR_WORDS.unreached } satisfies DoorAnswer;
			}
			return open.press(typed);
		}
	);
}
