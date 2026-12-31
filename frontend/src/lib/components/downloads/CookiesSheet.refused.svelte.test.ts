// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the cookies sheet says when part of a press is refused, and answers that land once the
 * sheet is on another Site. The cookies here are made up. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { api, ApiError } from '$lib/api/client';
import { faultSaid } from '$lib/api/fault';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import CookiesSheet from './CookiesSheet.svelte';

const SITE = {
	key: 'tidewater',
	name: 'Tidewater',
	hosts: [],
	cookies: 'required',
	cookies_why: null
};
const OTHER = { ...SITE, key: 'marchfield', name: 'Marchfield' };
const SAVED = {
	id: 'c1',
	site: 'tidewater',
	state: 'saved',
	expires_at: null,
	expires_last: null,
	last_used_at: null,
	status: null,
	updated_at: 1
};
const GOOD = { cookies: 1, domains: [], expires_at: null, expired: false };
const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const NOT_STARTED = "Sift saved your cookies, but couldn't start the download again.";

let drawn: Record<string, unknown> | undefined;
let rows: object[];
let answer: (path: string) => unknown;

beforeEach(() => {
	vi.useFakeTimers();
	show.mockReset();
	rows = [];
	answer = (path) => (path.endsWith('/preview') ? GOOD : {});
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === '/supported-sites' ? [SITE, OTHER] : rows) as never);
	vi.spyOn(api, 'post').mockImplementation((async (path: string) => answer(path)) as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.restoreAllMocks();
});

async function settle(ms = 0): Promise<void> {
	for (let turn = 0; turn < 3; turn += 1) {
		flushSync();
		await vi.advanceTimersByTimeAsync(turn === 0 ? ms : 0);
	}
	flushSync();
}

async function draw(over: object = {}) {
	const props = reactiveProps({
		open: true,
		site: 'tidewater' as string | null,
		retry: 'd1' as string | null,
		onsaved: vi.fn(),
		...over
	});
	drawn = mount(CookiesSheet, { target: document.body, props: props as never });
	await settle();
	return props;
}

const text = () => words(document.body);
const box = () => document.querySelector('textarea')!;
const button = (label: RegExp) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => label.test(words(one)) || label.test(one.getAttribute('aria-label') ?? '')
	);

async function type(what: string): Promise<void> {
	box().value = what;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	await settle(400);
}

async function press(label: RegExp): Promise<void> {
	button(label)!.click();
	await settle();
}

/* A request that waits for the test. */
function later() {
	let land!: (value: unknown) => void;
	let refuse!: (why: Error) => void;
	const wait = new Promise((yes: (value: unknown) => void, no: (why: Error) => void) => {
		land = yes;
		refuse = no;
	});
	return { wait, land, refuse };
}

describe('a save whose download could not start again', () => {
	const refused = (path: string) => {
		if (path.endsWith('/retry')) throw new ApiError(409, 'x', 'That download is gone.');
		return path.endsWith('/preview') ? GOOD : {};
	};

	it('says the cookies are saved and why the download is not, and tells the page', async () => {
		answer = refused;
		const props = await draw();
		await type('# made up');
		await press(/^Save/);
		expect(props.onsaved).toHaveBeenCalledWith('tidewater');
		expect(props.open).toBe(true);
		expect(text()).toContain(`${NOT_STARTED} That download is gone.`);
		expect(document.querySelector('textarea')).toBeNull();
	});

	it('gives the reference of a fault in Sift after the words, in the sheet and in a toast', async () => {
		const said = faultSaid(REFERENCE);
		const failure = new ApiError(500, said, said, undefined, false, false, undefined, REFERENCE);
		const retrying = later();
		answer = (path) => {
			if (path.endsWith('/retry')) throw failure;
			return refused(path);
		};
		await draw();
		await type('# made up');
		await press(/^Save/);
		expect(text()).toContain(`${NOT_STARTED} Reference: ${REFERENCE}.`);

		void unmount(drawn!);
		answer = (path) => (path.endsWith('/retry') ? retrying.wait : refused(path));
		const props = await draw();
		await type('# made up');
		await press(/^Save/);
		props.open = false;
		await settle();
		retrying.refuse(failure);
		await settle();
		expect(show).toHaveBeenCalledWith(NOT_STARTED, { tone: 'error', partFailure: failure });
	});

	it('says it in a toast once the sheet is shut', async () => {
		const retrying = later();
		answer = (path) => (path.endsWith('/retry') ? retrying.wait : refused(path));
		const props = await draw();
		await type('# made up');
		await press(/^Save/);
		props.open = false;
		await settle();
		retrying.refuse(new ApiError(409, 'x', 'That download is gone.'));
		await settle();
		expect(show).toHaveBeenCalledWith(`${NOT_STARTED} That download is gone.`, {
			tone: 'error',
			partFailure: expect.any(ApiError)
		});
	});
});

describe('a save answered once the sheet has moved on', () => {
	it('leaves the sheet open on the list, and names the Site it saved', async () => {
		const saving = later();
		answer = (path) => (path === '/site-connections' ? saving.wait : GOOD);
		const props = await draw({ retry: null });
		await type('# made up');
		await press(/^Save/);
		await press(/^Cancel/);
		saving.land({});
		await settle();
		expect(props.onsaved).toHaveBeenCalledWith('tidewater');
		expect(props.open).toBe(true);
	});

	it('says a refusal in a toast rather than nowhere', async () => {
		const saving = later();
		answer = (path) => (path === '/site-connections' ? saving.wait : GOOD);
		await draw({ retry: null });
		await type('# made up');
		await press(/^Save/);
		await press(/^Cancel/);
		saving.refuse(new ApiError(409, 'x', 'Sign in with your password first.'));
		await settle();
		expect(show).toHaveBeenCalledWith('Sign in with your password first.', { tone: 'error' });
	});
});

it('does not let the read of one text vouch for the next', async () => {
	const first = later();
	answer = (path) => (path.endsWith('/preview') ? first.wait : {});
	await draw();
	await type('# good');
	box().value = '# not read yet';
	box().dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
	first.land(GOOD);
	await settle();
	expect(button(/^Save/)!.disabled).toBe(true);
});

it('says why when the cookies could not be deleted', async () => {
	rows = [SAVED];
	vi.spyOn(api, 'del').mockRejectedValue(new ApiError(423, 'x', 'The library is busy.'));
	await draw({ site: null, retry: null });
	document
		.querySelector('.site .menu-dots')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await settle();
	[...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')]
		.find((one) => words(one) === 'Delete')!
		.click();
	await settle(500);
	[...document.querySelectorAll<HTMLButtonElement>('button.confirm')].at(-1)!.click();
	await settle();
	expect(text()).toContain("Sift couldn't delete the saved cookies. The library is busy.");
});
