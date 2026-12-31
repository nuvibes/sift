/* Sign-in codes on Profile: set up from a scanned code, backup codes shown once, turned off. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: vi.fn() }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));
vi.mock('$lib/capture/copy-out', () => ({ triggerDownload: vi.fn() }));
vi.mock('$lib/shell/clipboard', () => ({ copyText: vi.fn(async () => true) }));

import SignInCodes from './SignInCodes.svelte';
import { api, ApiError } from '$lib/api/client';
import { triggerDownload } from '$lib/capture/copy-out';
import { copyText } from '$lib/shell/clipboard';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { CODES } from './Profile.search';

const ADDRESS = 'otpauth://totp/Sift:wren?secret=JBSWY3DPEHPK3PXP&issuer=Sift';
const BACKUP = Array.from({ length: 10 }, (_, i) => `code-${i}`);

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function draw(on: boolean, left = 10, role = 'guest') {
	session.viewer = { id: 'u1', username: 'wren', role } as Viewer;
	vi.mocked(api.get).mockResolvedValue({ on, backup_codes_left: left });
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(SignInCodes, { target: host }) as Record<string, unknown>;
}

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	session.viewer = undefined;
	vi.clearAllMocks();
});

function type(value: string, selector = 'input') {
	const box = host.querySelector<HTMLInputElement>(selector)!;
	box.value = value;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function submit() {
	host
		.querySelector('form')!
		.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
}

async function settled(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

describe('sign-in codes, off', () => {
	it('explains them, and for an admin that outside sign-ins wait for them', async () => {
		draw(false, 0, 'admin');
		await settled(() => expect(host.textContent).toContain(CODES.ledeOffAdmin));
	});

	it('sets up from the password, a drawn code and the first code, then shows the backup codes once', async () => {
		draw(false);
		await settled(() => expect(host.textContent).toContain(CODES.ledeOff));
		vi.mocked(api.post).mockResolvedValueOnce({ address: ADDRESS, typed: 'JBSWY3DPEHPK3PXP' });
		type('my password');
		submit();
		await settled(() =>
			expect(host.querySelector('img.qr')?.getAttribute('src')).toMatch(/^data:image\/svg\+xml,/)
		);
		expect(api.post).toHaveBeenCalledWith('/auth/codes/offer', {
			body: { password: 'my password' }
		});
		expect(host.textContent).toContain('JBSW Y3DP EHPK 3PXP');

		vi.mocked(api.post).mockRejectedValueOnce(
			new ApiError(422, 'invalid', "That code isn't right.")
		);
		type('123 456', 'input[autocomplete="one-time-code"]');
		submit();
		await settled(() => expect(host.textContent).toContain("That code isn't right."));

		vi.mocked(api.post).mockResolvedValueOnce({ codes: BACKUP });
		submit();
		await settled(() => expect(host.querySelectorAll('.backup li')).toHaveLength(10));
		expect(api.post).toHaveBeenLastCalledWith('/auth/codes', {
			body: { password: 'my password', code: '123 456' }
		});

		const press = (words: string) =>
			[...host.querySelectorAll('button')].find((b) => b.textContent?.includes(words))!.click();
		press('Copy');
		await settled(() => expect(copyText).toHaveBeenCalledWith(expect.stringContaining('code-9')));
		press('Save as a text file');
		expect(triggerDownload).toHaveBeenCalledWith(expect.any(String), 'sift-backup-codes.txt');

		vi.mocked(api.get).mockResolvedValue({ on: true, backup_codes_left: 10 });
		press('Done');
		await settled(() => expect(host.querySelector('.backup')).toBeNull());
		expect(host.textContent).toContain(CODES.ledeOn);
	});

	it('says a wrong password beside the field', async () => {
		draw(false);
		await settled(() => expect(host.querySelector('input')).not.toBeNull());
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(401, 'no'));
		type('wrong');
		submit();
		await settled(() => expect(host.textContent).toContain("That isn't your password."));
	});
});

describe('sign-in codes, on', () => {
	it('counts the backup codes left, with a caution when few are', async () => {
		draw(true, 2);
		await settled(() => expect(host.textContent).toContain("You're running out of backup codes"));
		expect(host.textContent).toContain('Backup codes left');
	});

	it('turns off with the password, and says the refusal from outside', async () => {
		draw(true, 8);
		await settled(() => expect(host.textContent).not.toContain('running out of backup codes'));
		vi.mocked(api.post).mockRejectedValueOnce(
			new ApiError(
				403,
				'no',
				'You can only do this from the same network as the computer running Sift.'
			)
		);
		type('my password');
		submit();
		await settled(() =>
			expect(host.textContent).toContain(
				'You can only do this from the same network as the computer running Sift.'
			)
		);
		expect(api.post).toHaveBeenCalledWith('/auth/codes/off', { body: { password: 'my password' } });
	});
});
