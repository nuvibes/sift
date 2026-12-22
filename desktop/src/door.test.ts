/* The door: a page whose fields work as drawn, and a press held until the server answers, then sent
 * once to the server's own sign-in with its cookies put where the window's pages read them. */

import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { handlers, paths, resetElectronStub } from '../test/electron-stub';
import {
	cookieFrom,
	Door,
	DOOR_ROUTE,
	DOOR_SIGN_IN,
	DOOR_STATE,
	DOOR_WORDS,
	doorPage,
	doorResponse,
	hasAccount,
	noteAccount,
	postSignIn,
	registerDoor,
	typedFrom,
	type Jar
} from './door';

const ORIGIN = 'http://127.0.0.1:5171';
const TYPED = { username: 'alex', password: 'correct horse' };

let folder: string;

beforeEach(() => {
	resetElectronStub();
	folder = fs.mkdtempSync(path.join(os.tmpdir(), 'sift-door-'));
	paths.userData = folder;
});

afterEach(() => {
	fs.rmSync(folder, { recursive: true, force: true });
});

/** A jar that remembers what it was given. */
function jar(device: string | null = null): Jar & { set_: unknown[] } {
	const set_: unknown[] = [];
	return {
		set_,
		get: async () => (device === null ? [] : [{ value: device }]),
		set: async (details) => {
			set_.push(details);
		}
	};
}

/** A server that answers each request from a queue, and remembers what it was asked. */
function server(...answers: (Response | Error)[]) {
	const asked: { url: string; init: RequestInit | undefined }[] = [];
	const send = (async (url: string, init?: RequestInit) => {
		asked.push({ url, init });
		const next = answers.shift();
		if (next === undefined || next instanceof Error) throw next ?? new Error('nothing queued');
		return next;
	}) as unknown as typeof fetch;
	return { asked, send };
}

function signedIn(): Response {
	const headers = new Headers({ 'content-type': 'application/json' });
	headers.append('set-cookie', 'sift_session=tok; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax');
	headers.append(
		'set-cookie',
		'sift_device=dev123; HttpOnly; Max-Age=34560000; Path=/; SameSite=lax'
	);
	return new Response('{"id":"u1"}', { status: 200, headers });
}

const status = (needsSetup: boolean): Response =>
	new Response(JSON.stringify({ needs_setup: needsSetup }), { status: 200 });

describe('the page', () => {
	it('is a plain form with no script, whose fields need nothing before they take typing', () => {
		const { html, policy } = doorPage('sign-in', '0a0b10');
		expect(html).not.toMatch(/<script/i);
		expect(html).not.toMatch(/\son[a-z]+=/i);
		expect(html).toContain('name="username"');
		expect(html).toMatch(/<input id="door-username"[^>]*autofocus/);
		expect(html).toMatch(/<input id="door-password"[^>]*type="password"/);
		expect(policy).toContain("script-src 'none'");
		expect(policy).toContain("form-action 'none'");
		expect(policy).toContain("default-src 'none'");
		for (const words of [DOOR_WORDS.username, DOOR_WORDS.password, DOOR_WORDS.action]) {
			expect(html).toContain(words);
		}
		/* Its one style block, named by hash in the policy, so no other style can be added. */
		const style = /<style>([\s\S]*)<\/style>/.exec(html)?.[1] ?? '';
		const hash = createHash('sha256').update(style, 'utf8').digest('base64');
		expect(policy).toContain(`'sha256-${hash}'`);
	});

	it('weighs no more than its recorded budget, with no script and no font file', () => {
		/* The budget lives with the client's ratchets: a rise fails here, and a fall is written
		 * into the file by hand in the same change, so it cannot be given back. */
		const recorded = JSON.parse(
			fs.readFileSync(
				path.join(__dirname, '..', '..', 'frontend', 'scripts', 'gate-baselines.json'),
				'utf8'
			)
		)['sign-in-door'] as { bytes: number; scripts: number; fonts: number };
		const { html } = doorPage('sign-in', '0a0b10');
		expect(Buffer.byteLength(html, 'utf8')).toBeLessThanOrEqual(recorded.bytes);
		expect((html.match(/<script|<link|@import|url\(/gi) ?? []).length).toBeLessThanOrEqual(
			recorded.scripts
		);
		expect((html.match(/@font-face|\.woff/gi) ?? []).length).toBeLessThanOrEqual(recorded.fonts);
	});

	it('the starting door is plainly not a form: nothing on it can be typed in or pressed', () => {
		const { html } = doorPage('starting', '0a0b10');
		expect(html).not.toMatch(/<(input|form|button|textarea|select)\b/i);
		expect(html).toContain(DOOR_WORDS.starting);
	});

	it('is drawn on the kept canvas, and on the default for anything that is not a colour', () => {
		expect(doorPage('sign-in', '10141c').html).toContain('background:#10141c');
		expect(doorPage('sign-in', '10141c;}body{').html).toContain('background:#0a0b10');
	});

	it('answers its own route only, with its policy and never from a cache', async () => {
		expect(doorResponse(new URL('sift-shell://app/opening'))).toBeNull();
		const answer = doorResponse(
			new URL(`sift-shell://app${DOOR_ROUTE}?kind=sign-in&canvas=10141c`)
		);
		expect(answer?.headers.get('content-security-policy')).toContain("script-src 'none'");
		expect(answer?.headers.get('cache-control')).toBe('no-store');
		expect(await answer?.text()).toContain('id="door-username"');
		/* An unknown kind is the starting door, never a form. */
		const other = doorResponse(new URL(`sift-shell://app${DOOR_ROUTE}?kind=other`));
		expect(await other?.text()).not.toContain('<input');
	});
});

describe('the cookies a sign-in sets', () => {
	it('are put in the jar as the server set them', () => {
		expect(
			cookieFrom(ORIGIN, 'sift_session=tok; HttpOnly; Max-Age=60; Path=/; SameSite=lax', 1_000_000)
		).toEqual({
			url: ORIGIN,
			name: 'sift_session',
			value: 'tok',
			path: '/',
			httpOnly: true,
			sameSite: 'lax',
			expirationDate: 1060
		});
		expect(cookieFrom(ORIGIN, 'a=b; Secure; SameSite=Strict', 0)).toMatchObject({
			secure: true,
			sameSite: 'strict'
		});
		expect(cookieFrom(ORIGIN, 'gone=; Max-Age=0', 0)).toBeNull();
		expect(cookieFrom(ORIGIN, 'no pair here', 0)).toBeNull();
	});
});

describe('the sign-in sent for the door', () => {
	it('goes to the server own sign-in, as this window, and its cookies land in the jar', async () => {
		const { asked, send } = server(signedIn());
		const cookies = jar('dev123');
		expect(await postSignIn(ORIGIN, TYPED, cookies, send, () => 0)).toEqual({ ok: true });

		expect(asked).toHaveLength(1);
		expect(asked[0]?.url).toBe(`${ORIGIN}/api/auth/login`);
		expect(asked[0]?.init?.method).toBe('POST');
		expect(JSON.parse(String(asked[0]?.init?.body))).toEqual(TYPED);
		expect(asked[0]?.init?.headers).toMatchObject({
			'sift-client': 'app',
			cookie: 'sift_device=dev123'
		});
		expect(cookies.set_).toEqual([
			expect.objectContaining({ name: 'sift_session', value: 'tok', httpOnly: true }),
			expect.objectContaining({ name: 'sift_device', value: 'dev123', httpOnly: true })
		]);
	});

	/* From outside the home network the server may want a code as well as the pair. */
	it('asks for a code when the server does, sends it with the same pair, and says why one failed', async () => {
		const asked = () =>
			new Response(JSON.stringify({ detail: 'That code is not right.' }), {
				status: 401,
				headers: { 'Sift-Code': 'asked' }
			});
		const first = server(asked());
		expect(await postSignIn(ORIGIN, TYPED, jar(), first.send)).toEqual({
			ok: false,
			problem: '',
			code: true
		});

		const wrong = server(asked());
		expect(await postSignIn(ORIGIN, { ...TYPED, code: '000000' }, jar(), wrong.send)).toEqual({
			ok: false,
			problem: 'That code is not right.',
			code: true
		});
		expect(JSON.parse(String(wrong.asked[0]?.init?.body))).toEqual({ ...TYPED, code: '000000' });

		const right = server(signedIn());
		expect(await postSignIn(ORIGIN, { ...TYPED, code: '123456' }, jar(), right.send)).toEqual({
			ok: true
		});

		const outside = server(
			new Response(JSON.stringify({ detail: 'Not from outside.' }), { status: 403 })
		);
		expect(await postSignIn(ORIGIN, TYPED, jar(), outside.send)).toEqual({
			ok: false,
			problem: 'Not from outside.'
		});
		expect(typedFrom('alex', 'pw', '123456')).toEqual({
			username: 'alex',
			password: 'pw',
			code: '123456'
		});
		for (const bad of ['', 42, 'x'.repeat(33)]) expect(typedFrom('alex', 'pw', bad)).toBeNull();
	});

	it('says the app own sentence for a refusal, the server own for a busy name', async () => {
		const refused = server(new Response('{}', { status: 401 }));
		expect(await postSignIn(ORIGIN, TYPED, jar(), refused.send)).toEqual({
			ok: false,
			problem: DOOR_WORDS.refused
		});
		const busy = server(
			new Response(JSON.stringify({ detail: 'Wait a moment.' }), { status: 429 })
		);
		expect(await postSignIn(ORIGIN, TYPED, jar(), busy.send)).toEqual({
			ok: false,
			problem: 'Wait a moment.'
		});
		const gone = server(new Error('refused'));
		expect(await postSignIn(ORIGIN, TYPED, jar(), gone.send)).toEqual({
			ok: false,
			problem: DOOR_WORDS.unreached
		});
		const broken = server(new Response('{}', { status: 500 }));
		const cookies = jar();
		expect((await postSignIn(ORIGIN, TYPED, cookies, broken.send)).ok).toBe(false);
		expect(cookies.set_).toEqual([]);
	});
});

describe('a press', () => {
	/** The door's page as the main process sees it: what it was sent, and whether it has gone. */
	function page() {
		const sent: unknown[] = [];
		return {
			sent,
			isDestroyed: () => false,
			send: (_channel: string, state: unknown) => sent.push(state)
		};
	}

	it('made before the server answers is held, told so, then sent once when it does', async () => {
		const view = page();
		const { asked, send } = server(status(false), signedIn());
		const door = new Door(() => view as never, jar(), send);

		const answer = door.press(TYPED);
		const again = door.press(TYPED);
		await new Promise((done) => setImmediate(done));
		expect(view.sent).toEqual(['starting']);
		expect(asked).toEqual([]);

		const outcome = door.serverReady(ORIGIN);
		expect(await answer).toEqual({ ok: true });
		expect(await again).toEqual({ ok: true });
		expect(await outcome).toBe('signed in');
		expect(view.sent).toEqual(['starting', 'checking']);
		expect(asked.map((one) => one.url)).toEqual([
			`${ORIGIN}/api/auth/status`,
			`${ORIGIN}/api/auth/login`
		]);
	});

	it('made after the server answers goes immediately, and a refusal leaves the door open', async () => {
		const view = page();
		const { send } = server(status(false), new Response('{}', { status: 401 }), signedIn());
		const door = new Door(() => view as never, jar(), send);
		const outcome = door.serverReady(ORIGIN);
		await new Promise((done) => setImmediate(done));

		expect(await door.press(TYPED)).toEqual({ ok: false, problem: DOOR_WORDS.refused });
		expect(await door.press(TYPED)).toEqual({ ok: true });
		expect(await outcome).toBe('signed in');
		expect(view.sent).toEqual(['checking', 'checking']);
	});

	it('is never sent when the server says there is nobody to sign in yet', async () => {
		const { asked, send } = server(status(true));
		const door = new Door(() => null, jar(), send);
		void door.press(TYPED);
		expect(await door.serverReady(ORIGIN)).toBe('no account');
		expect(asked.map((one) => one.url)).toEqual([`${ORIGIN}/api/auth/status`]);
	});

	it('is taken from the door own page only, and only as two strings of a sane length', async () => {
		const view = page();
		const { send } = server(status(false), signedIn());
		const door = new Door(() => view as never, jar(), send);
		registerDoor(() => door);
		const handle = handlers.get(DOOR_SIGN_IN);
		void door.serverReady(ORIGIN);

		const elsewhere = await handle?.({ sender: page() }, 'alex', 'pw');
		expect(elsewhere).toEqual({ ok: false, problem: DOOR_WORDS.unreached });
		expect(typedFrom('alex', 7)).toBeNull();
		expect(typedFrom('a'.repeat(1025), 'pw')).toBeNull();
		expect(await handle?.({ sender: view }, 'alex', 'x'.repeat(2000))).toMatchObject({ ok: false });
		expect(await handle?.({ sender: view }, 'alex', 'pw')).toEqual({ ok: true });
		expect(DOOR_STATE).toBe('sift:doorState');
	});
});

describe('whether a library has somebody to sign in', () => {
	it('is what its server last said, and before that whether it was opened before', () => {
		expect(hasAccount('C:\\Lib\\data', true)).toBe(true);
		expect(hasAccount('C:\\Lib\\data', false)).toBe(false);
		noteAccount('C:\\Lib\\data', false);
		expect(hasAccount('C:\\Lib\\data', true)).toBe(false);
		noteAccount('C:\\LIB\\data', true);
		noteAccount('C:\\Lib\\data', true);
		expect(hasAccount('C:\\Lib\\data', false)).toBe(true);
	});

	it('reads anything that is not a kept answer as nothing kept, and a failed write stops nothing', () => {
		fs.writeFileSync(path.join(folder, 'door.json'), '[true]');
		expect(hasAccount('C:\\Lib\\data', true)).toBe(true);
		const blocker = path.join(folder, 'blocker');
		fs.writeFileSync(blocker, '');
		paths.userData = blocker;
		noteAccount('C:\\Lib\\data', false);
		expect(hasAccount('C:\\Lib\\data', true)).toBe(true);
	});
});

describe('a server that answers oddly', () => {
	it('is asked without a device when the jar cannot be read, and its busy answer is said plainly', async () => {
		const { asked, send } = server(new Response('not json', { status: 429 }));
		const broken: Jar = { get: () => Promise.reject(new Error('locked')), set: async () => {} };
		expect(await postSignIn(ORIGIN, TYPED, broken, send)).toEqual({
			ok: false,
			problem: DOOR_WORDS.busy
		});
		expect(asked[0]?.init?.headers).not.toHaveProperty('cookie');
	});

	it('that did not say whether it needs setup still takes the press', async () => {
		const { send } = server(new Response('{}', { status: 500 }), signedIn());
		const door = new Door(() => null, jar(), send);
		const outcome = door.serverReady(ORIGIN);
		expect(await door.press(TYPED)).toEqual({ ok: true });
		expect(await outcome).toBe('signed in');
	});
});
