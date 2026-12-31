/* Sign-in codes when something goes another way: a failed read, a refusal with no reason, backing
 * out of setting up, and the key copied by hand. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import SignInCodes from './SignInCodes.svelte';
import { CODES } from './Profile.search';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	copyText: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: false } }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copyText }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

const KEY = 'ABCDEFGHIJKLMNOP';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 10; round += 1) await tick();
	flushSync();
}

async function draw(on: boolean) {
	mocks.get.mockResolvedValue({ on, backup_codes_left: 8 });
	drawn = mount(SignInCodes, { target: host });
	await settle();
}

const box = () => host.querySelector<HTMLInputElement>('form input')!;

function type(text: string) {
	box().value = text;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

async function submit() {
	host
		.querySelector('form')
		?.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
	await settle();
}

async function press(words: string) {
	const button = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes(words)
	);
	if (!button) throw new Error(`no button ${words}`);
	button.click();
	await settle();
}

/** As far as the drawn code and the key beside it. */
async function offered() {
	await draw(false);
	mocks.post.mockResolvedValue({ address: `otpauth://totp/Sift?secret=${KEY}`, typed: KEY });
	type('my password');
	await submit();
	expect(host.textContent).toContain('ABCD EFGH IJKL MNOP');
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

it('says the codes could not be loaded, and offers nothing to fill in', async () => {
	mocks.get.mockRejectedValue(new Error('down'));

	drawn = mount(SignInCodes, { target: host });
	await settle();

	expect(host.textContent).toContain("Sift couldn't load sign-in codes.");
	expect(host.querySelector('form')).toBeNull();
});

it.each([
	[false, "Sift couldn't set up sign-in codes."],
	[true, "Sift couldn't turn off sign-in codes."]
])('says what could not be done where no reason came back, codes on: %s', async (on, sentence) => {
	mocks.post.mockRejectedValue(new Error('down'));
	await draw(on);
	type('my password');

	await submit();

	expect(host.textContent).toContain(sentence);
	expect(box().getAttribute('aria-invalid')).toBe('true');
	expect(box().value).toBe('my password');
});

it('backs out of setting up with nothing turned on, and asks for the password again', async () => {
	await offered();
	mocks.post.mockRejectedValue(new Error('down'));
	type('123456');
	await submit();
	expect(host.textContent).toContain("Sift couldn't turn on sign-in codes.");

	await press('Cancel');

	expect(host.textContent).not.toContain('ABCD');
	expect(host.textContent).toContain(CODES.password);
	expect(box().value).toBe('');

	mocks.post.mockResolvedValue({ address: `otpauth://totp/Sift?secret=${KEY}`, typed: KEY });
	type('my password');
	await submit();
	expect(box().value).toBe('');
	expect(host.textContent).not.toContain("Sift couldn't turn on sign-in codes.");
});

it.each([
	[true, 'Key copied', 'success'],
	[false, "Sift couldn't copy the key. Type the key instead.", 'error']
])('copies the key without its spaces, copied: %s', async (copied, sentence, tone) => {
	mocks.copyText.mockResolvedValue(copied);
	await offered();

	await press('Copy key');

	expect(mocks.copyText).toHaveBeenCalledExactlyOnceWith(KEY);
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence, { tone });
});

it('says the codes are off once they are, and offers to set them up again', async () => {
	await draw(true);
	mocks.post.mockResolvedValue(undefined);
	mocks.get.mockResolvedValue({ on: false, backup_codes_left: 0 });
	type('my password');

	await submit();

	expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/auth/codes/off', {
		body: { password: 'my password' }
	});
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith('Sign-in codes turned off', {
		tone: 'success'
	});
	expect(host.textContent).not.toContain(CODES.left);
	expect(host.querySelector('button[type="submit"]')?.textContent).toContain('Continue');
	expect(box().value).toBe('');
});
