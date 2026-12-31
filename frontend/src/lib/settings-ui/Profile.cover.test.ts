/* Profile's forms sent: a password, a PIN and a username that were taken, and what is said beside
 * which box when one was not. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { session, type Viewer } from '$lib/shell/session.svelte';
import Profile from './Profile.svelte';
import { PASSWORD, PIN, SIGN_OUT } from './Profile.search';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	put: vi.fn(),
	show: vi.fn(),
	signOut: vi.fn()
}));

vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, put: mocks.put }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/sign-out', () => ({ signOut: mocks.signOut }));
/* The groups with their own reads and their own test files, stood in for here. */
vi.mock('./SignInCodes.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./SignedInDevices.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const VIEWER = {
	id: 'u-1',
	username: 'Bryn Calloway',
	role: 'admin',
	csrf_token: 'token'
} as Viewer;

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
/* What the server says of the account now. */
let pinSet: boolean;
let username: string;

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

/** One group of the pane, by the address its heading carries. */
function group(id: string): HTMLElement {
	const found = document.getElementById(id)?.closest<HTMLElement>('.group');
	if (!found) throw new Error(`no group ${id}`);
	return found;
}

/** The form in one group. */
function form(id: string): HTMLFormElement {
	const found = group(id).querySelector('form');
	if (!found) throw new Error(`no form in ${id}`);
	return found;
}

/** The box a label names, inside one form. */
function box(id: string, label: string): HTMLInputElement {
	const named = [...form(id).querySelectorAll('label')].find(
		(one) => one.textContent?.trim() === label
	);
	const found = named && document.getElementById(named.htmlFor);
	if (!(found instanceof HTMLInputElement)) throw new Error(`no box ${label}`);
	return found;
}

function type(id: string, label: string, text: string) {
	const into = box(id, label);
	into.value = text;
	into.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

async function save(id: string) {
	const press = form(id).querySelector<HTMLButtonElement>('button[type="submit"]');
	expect(press?.disabled).toBe(false);
	form(id).dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	await settle();
}

/** What is said under one box, announced as it appears. */
const under = (id: string, label: string) =>
	box(id, label).closest('.field-row')?.querySelector('[role="alert"]')?.textContent ?? null;

beforeEach(async () => {
	pinSet = false;
	username = VIEWER.username;
	mocks.get.mockImplementation(async (path: string) =>
		path === '/auth/me' ? { ...VIEWER, username } : { unlocked: false, pin_set: pinSet }
	);
	mocks.post.mockResolvedValue(undefined);
	mocks.put.mockResolvedValue(undefined);
	session.viewer = { ...VIEWER };
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Profile, { target: host });
	await settle();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	session.viewer = undefined;
	vi.resetAllMocks();
});

describe('changing the password', () => {
	const AT = 'profile.password';
	const BOXES = ['Current password', 'New password', 'New password again'] as const;

	function fill(old: string, next: string, again: string) {
		[old, next, again].forEach((text, at) => type(AT, BOXES[at], text));
	}

	it('sends both passwords, empties the boxes and says other devices are signed out', async () => {
		fill('old words', 'new long words', 'new long words');
		await save(AT);

		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/auth/password', {
			body: { old_password: 'old words', new_password: 'new long words' }
		});
		expect(BOXES.map((label) => box(AT, label).value)).toEqual(['', '', '']);
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
			'Password changed. Other devices have been signed out.',
			{ tone: 'success' }
		);
	});

	it('sends nothing while the two new ones differ, and says so under the first', async () => {
		fill('old words', 'new long words', 'new long word');
		await save(AT);

		expect(mocks.post).not.toHaveBeenCalled();
		expect(under(AT, 'New password')).toBe("The two new passwords don't match.");
	});

	it.each([
		[401, undefined, 'Current password', "That isn't your current password."],
		[422, 'Use at least 12 characters.', 'New password', 'Use at least 12 characters.'],
		[422, undefined, 'New password', "That password doesn't meet the requirements."]
	])('answers a %i saying %s under %s', async (status, detail, label, sentence) => {
		mocks.post.mockRejectedValue(new ApiError(status, 'Refused', detail));
		fill('old words', 'new long words', 'new long words');
		await save(AT);

		expect(BOXES.filter((one) => under(AT, one) !== null)).toEqual([label]);
		expect(under(AT, label)).toBe(sentence);
		expect(box(AT, 'Current password').value).toBe('old words');
		expect(mocks.show).not.toHaveBeenCalled();
	});

	it('says it could not be changed for any other failure, under no box', async () => {
		mocks.post.mockRejectedValue(new Error('down'));
		fill('old words', 'new long words', 'new long words');
		await save(AT);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't change the password", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(form(AT).querySelector('[role="alert"]')).toBeNull();
		expect(form(AT).querySelector<HTMLButtonElement>('button[type="submit"]')?.disabled).toBe(
			false
		);
	});

	it("says the server's own sentence where the refusal has one", async () => {
		const why = 'Too many tries. Wait a minute, then try again.';
		mocks.post.mockRejectedValue(new ApiError(429, why, why, undefined, false, true));
		fill('old words', 'new long words', 'new long words');
		await save(AT);

		expect(mocks.show.mock.calls.map(([one]) => one)).toEqual([why]);
	});

	it('tells an admin what it does to the other devices', () => {
		expect(group(AT).textContent).toContain(PASSWORD.ledeAdmin);
	});
});

describe('the PIN', () => {
	const AT = 'profile.pin';

	it('is saved with the password, and the form then offers to replace it', async () => {
		expect(group(AT).textContent).toContain(PIN.ledeUnset);
		type(AT, 'Your password', 'old words');
		type(AT, 'New PIN', '482915');
		pinSet = true;
		await save(AT);

		expect(mocks.put).toHaveBeenCalledExactlyOnceWith('/auth/pin', {
			body: { pin: '482915', current_password: 'old words' }
		});
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith('PIN saved', { tone: 'success' });
		expect([box(AT, 'Your password').value, box(AT, 'New PIN').value]).toEqual(['', '']);
		expect(group(AT).textContent).toContain(PIN.ledeSet);
	});

	it.each([
		['the password is wrong', new ApiError(401, 'Refused'), "That password isn't correct."],
		['the server is away', new Error('down'), "Sift couldn't save the PIN."]
	])('keeps what was typed and says so when %s', async (_what, refusal, sentence) => {
		mocks.put.mockRejectedValue(refusal);
		type(AT, 'Your password', 'old words');
		type(AT, 'New PIN', '482915');
		await save(AT);

		expect(under(AT, 'New PIN')).toBe(sentence);
		expect(box(AT, 'New PIN').value).toBe('482915');
		expect(mocks.show).not.toHaveBeenCalled();
	});
});

describe('the rest of the pane', () => {
	it('draws the new username once the server has taken it', async () => {
		type('profile.name', 'Username', 'Esme Wrenfield');
		username = 'Esme Wrenfield';
		await save('profile.name');

		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/auth/users/u-1/username', {
			body: { username: 'Esme Wrenfield' }
		});
		expect(group('profile.who').textContent).toContain('Esme Wrenfield');
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith('Username changed', { tone: 'success' });
	});

	it('signs this browser out', async () => {
		const row = host.querySelector('[id="profile.sign-out"]');
		expect(row?.textContent).toContain(SIGN_OUT.help);

		row?.querySelector('button')?.click();

		expect(mocks.signOut).toHaveBeenCalledOnce();
	});
});
