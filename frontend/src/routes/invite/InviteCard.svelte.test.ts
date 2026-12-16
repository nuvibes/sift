/* The invite page: the token read from the fragment and taken off the address, then a password. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({ page: { state: {} } }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post: vi.fn() }
}));

import InviteCard, { INVITE } from './InviteCard.svelte';
import { goto, replaceState } from '$app/navigation';
import { api, ApiError } from '$lib/api/client';
import { session, type Viewer } from '$lib/shell/session.svelte';

const GONE = "That link doesn't work. It may have been used already, or be more than a week old.";

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function draw(hash: string) {
	window.history.pushState({}, '', `/invite${hash}`);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(InviteCard, { target: host }) as Record<string, unknown>;
	flushSync();
}

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	session.viewer = undefined;
	window.history.pushState({}, '', '/');
	vi.clearAllMocks();
});

async function shows(words: string) {
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).toContain(words);
	});
}

function type(name: string, value: string) {
	const box = host.querySelector<HTMLInputElement>(`input[name="${name}"]`)!;
	box.value = value;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function submit() {
	host
		.querySelector('form')!
		.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
}

describe('an invite link', () => {
	it('takes the token off the address, says who it signs in, and signs them in', async () => {
		vi.mocked(api.post).mockResolvedValueOnce({ username: 'wren' });
		draw('#secret-token');
		expect(replaceState).toHaveBeenCalledWith('/invite', {});
		await shows(INVITE.lede('wren'));
		expect(api.post).toHaveBeenCalledWith('/auth/invite/look', { body: { token: 'secret-token' } });

		type('password', 'a long new password');
		type('confirmation', 'not the same');
		submit();
		await shows(INVITE.mismatch);

		const viewer = { id: 'g1', username: 'wren', role: 'guest', csrf_token: 'c' } as Viewer;
		vi.mocked(api.post).mockResolvedValueOnce(viewer);
		type('confirmation', 'a long new password');
		submit();
		await vi.waitFor(() => expect(goto).toHaveBeenCalledWith('/browse'));
		expect(api.post).toHaveBeenLastCalledWith('/auth/invite', {
			body: { token: 'secret-token', password: 'a long new password' }
		});
		expect(session.viewer?.id).toBe('g1');
	});

	it("says the server's sentence for a weak password", async () => {
		vi.mocked(api.post).mockResolvedValueOnce({ username: 'wren' });
		draw('#t');
		await shows(INVITE.lede('wren'));
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(422, 'bad', 'Use a longer password.'));
		type('password', 'short');
		type('confirmation', 'short');
		submit();
		await shows('Use a longer password.');
	});

	it('says a used or old link plainly, with a way to sign in', async () => {
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(404, 'gone', GONE));
		draw('#used');
		await shows(GONE);
		[...host.querySelectorAll('button')].find((b) => b.textContent?.includes('Sign in'))!.click();
		expect(goto).toHaveBeenCalledWith('/login');
	});

	it('says a link with no token is not complete, and asks nothing', async () => {
		draw('');
		await shows(INVITE.incomplete);
		expect(api.post).not.toHaveBeenCalled();
		expect(replaceState).not.toHaveBeenCalled();
	});

	it('says who this browser is signed in as, and lets them go on', async () => {
		session.viewer = { id: 'a1', username: 'heron', role: 'admin' } as Viewer;
		vi.mocked(api.post).mockResolvedValueOnce({ username: 'wren' });
		draw('#t');
		await shows('This browser is signed in as heron');
		[...host.querySelectorAll('button')]
			.find((b) => b.textContent?.includes('Continue as heron'))!
			.click();
		expect(goto).toHaveBeenCalledWith('/browse');
	});
});
