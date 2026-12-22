/* The signed-out card's words, and where the caution about the one admin account sits. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import authCardSource from './AuthCard.svelte?raw';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn(), preloadCode: vi.fn(async () => undefined) }));

import { preloadCode } from '$app/navigation';
import AuthCard from './AuthCard.svelte';
import { api, ApiError } from '$lib/api/client';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	vi.restoreAllMocks();
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
});

function render(mode: 'setup' | 'login'): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AuthCard, { target: host, props: { mode } });
	flushSync();
	return host;
}

function caution(where: HTMLElement): Element | undefined {
	return [...where.querySelectorAll('p')].find((one) =>
		one.textContent?.includes('Keep this username and password to yourself')
	);
}

describe('creating the first account', () => {
	it('says what is being created, in the heading and on the button', () => {
		const where = render('setup');

		expect(where.querySelector('h1')?.textContent?.trim()).toBe('Create your Sift admin account');
		const submit = where.querySelector('button[type="submit"]');
		expect(submit?.textContent?.trim()).toBe('Create account');
	});

	it('puts the caution under the password fields, where the password is chosen', () => {
		const where = render('setup');
		const note = caution(where);
		const again = where.querySelector('input[name="confirmation"]');
		const username = where.querySelector('input[name="username"]');

		expect(note).toBeDefined();
		expect(again).not.toBeNull();
		expect(again!.compareDocumentPosition(note!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
		expect(
			username!.compareDocumentPosition(note!) & Node.DOCUMENT_POSITION_FOLLOWING
		).toBeTruthy();
	});
});

describe('signing in', () => {
	it('has no caution about choosing a password, and a plain Sign in', () => {
		const where = render('login');

		expect(caution(where)).toBeUndefined();
		expect(where.querySelector('button[type="submit"]')?.textContent?.trim()).toBe('Sign in');
	});

	it('draws Sign in as wide as the fields, the shape Unlock has on the other door', () => {
		const where = render('login');

		expect(where.querySelector('button[type="submit"]')?.classList.contains('full')).toBe(true);
	});

	it('takes typing in the username immediately, and fetches where it lands while it is filled in', () => {
		vi.mocked(preloadCode).mockClear();
		const where = render('login');

		expect(document.activeElement).toBe(where.querySelector('input[name="username"]'));
		expect(preloadCode).toHaveBeenCalledWith('/browse');
	});
});

describe('the card follows the button and error rules every form does', () => {
	it('says a refusal in the shared problem line, announced', async () => {
		const where = render('setup');
		const type = (name: string, value: string) => {
			const box = where.querySelector<HTMLInputElement>(`input[name="${name}"]`);
			if (!box) throw new Error(`no ${name} box`);
			box.value = value;
			box.dispatchEvent(new Event('input', { bubbles: true }));
		};
		type('username', 'kate');
		type('password', 'one long password');
		type('confirmation', 'another long password');
		where
			.querySelector('form')
			?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
		flushSync();

		const said = where.querySelector('.problem[role="alert"]');
		expect(said?.textContent).toContain("Those two passwords aren't the same.");
	});

	it('keeps its words while busy and wears the spinner, rather than swapping in a second label', async () => {
		expect(authCardSource).toMatch(
			/<Button tone="primary" type="submit" full \{busy\}>\{action\}<\/Button>/
		);
		expect(authCardSource).not.toMatch(/Working/);
	});
});

describe('a sign-in that asks for a code', () => {
	const asked = (detail: string, status = 401) =>
		new ApiError(status, 'Please sign in.', detail, undefined, true);

	function send(where: HTMLElement) {
		where
			.querySelector('form')
			?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	}

	it('draws one more field, and sends the code with the password', async () => {
		const post = vi
			.spyOn(api, 'post')
			.mockRejectedValueOnce(asked('Enter the code from your app.'))
			.mockRejectedValueOnce(asked("That code isn't right."))
			.mockRejectedValueOnce(asked('Too many wrong codes. Try again in 15 minutes.', 429));
		const where = render('login');
		expect(where.querySelector('input[name="code"]')).toBeNull();
		send(where);

		await vi.waitFor(() => {
			flushSync();
			expect(where.querySelector('input[name="code"]')).not.toBeNull();
		});
		const box = where.querySelector<HTMLInputElement>('input[name="code"]')!;
		await vi.waitFor(() => expect(document.activeElement).toBe(box));
		expect(box.getAttribute('autocomplete')).toBe('one-time-code');
		expect(box.getAttribute('inputmode')).toBe('numeric');
		expect(box.type).toBe('text');
		expect(where.textContent).toContain(
			'From your authenticator app, or one of your backup codes.'
		);
		// The first ask is the field appearing, not a refusal.
		expect(where.querySelector('.problem[role="alert"]')?.textContent ?? '').not.toContain(
			'Enter the code'
		);

		box.value = 'ab12-cd34';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		send(where);
		await vi.waitFor(() => {
			flushSync();
			expect(where.querySelector('.problem[role="alert"]')?.textContent).toContain(
				"That code isn't right."
			);
		});
		expect(post.mock.calls[1][1]).toEqual({
			body: { username: '', password: '', code: 'ab12-cd34' }
		});

		send(where);
		await vi.waitFor(() => {
			flushSync();
			expect(where.querySelector('.problem[role="alert"]')?.textContent).toContain(
				'Too many wrong codes.'
			);
		});
	});
});

describe('a sign-in the server refuses', () => {
	/* A sign-in turned away because another for the same name is being checked is not a wrong
	   password, and must not be told as one to somebody who typed the right one. */
	it('says a sign-in is already being checked, never that the password is wrong', async () => {
		const busy = 'A sign-in for that username is already being checked. Try again in a moment.';
		vi.spyOn(api, 'post').mockRejectedValue(new ApiError(429, 'Too many requests.', busy));
		const where = render('login');
		where
			.querySelector('form')
			?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));

		await vi.waitFor(() => {
			flushSync();
			expect(where.querySelector('.problem[role="alert"]')?.textContent).toContain(busy);
		});
		expect(where.textContent).not.toContain('Incorrect username or password.');
	});

	/* One sentence for a wrong username and a wrong password alike, so the screen never says
	   which half was right. */
	it('says Incorrect username or password, whichever half was wrong', async () => {
		vi.spyOn(api, 'post').mockRejectedValue(new ApiError(401, 'Incorrect username or password.'));
		const where = render('login');
		for (const [name, value] of [
			['username', 'kate'],
			['password', 'not the password']
		]) {
			const box = where.querySelector<HTMLInputElement>(`input[name="${name}"]`);
			if (!box) throw new Error(`no ${name} box`);
			box.value = value;
			box.dispatchEvent(new Event('input', { bubbles: true }));
		}
		where
			.querySelector('form')
			?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));

		await vi.waitFor(() => {
			flushSync();
			expect(where.querySelector('.problem[role="alert"]')?.textContent).toContain(
				'Incorrect username or password.'
			);
		});
	});
});
