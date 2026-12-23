import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { COPY, REMIND_EVERY_MS, type SigningReport } from '$lib/settings-ui/smb-signing';
import { session } from '$lib/shell/session.svelte';
import SigningReminder from './SigningReminder.svelte';

const OFF: SigningReport = {
	state: 'not_required',
	offFromSift: true,
	keptOff: false,
	shares: true
};

/* The desktop app's verbs, faked; nothing reaches the PC. */
const read = vi.fn<(folders: string[]) => Promise<SigningReport>>();
const turn = vi.fn();
const keep = vi.fn<() => Promise<boolean>>();

let mounted: Record<string, unknown> | undefined;

beforeEach(async () => {
	vi.useFakeTimers();
	read.mockReset().mockResolvedValue(OFF);
	turn.mockReset();
	keep.mockReset();
	window.sift = { smbSigning: read, setSmbSigning: turn, keepSmbSigningOff: keep };
	vi.spyOn(session, 'isAdmin', 'get').mockReturnValue(true);
	mounted = mount(SigningReminder, { target: document.body }) as Record<string, unknown>;
	await settle();
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = undefined;
	delete window.sift;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.useRealTimers();
});

async function settle(): Promise<void> {
	await vi.advanceTimersByTimeAsync(0);
	flushSync();
}

const banner = () => document.querySelector<HTMLElement>('[data-testid="signing-reminder"]');
const button = (label: string) =>
	[...banner()!.querySelectorAll('button')].find((one) => words(one) === label)!;

async function press(label: string): Promise<void> {
	button(label).click();
	await settle();
}

describe('the reminder that signing is off', () => {
	it('goes when a later look cannot be answered, since it no longer knows', async () => {
		expect(banner()?.textContent).toContain(COPY.reminder);

		read.mockRejectedValue(new Error('no answer'));
		await vi.advanceTimersByTimeAsync(REMIND_EVERY_MS);
		flushSync();

		expect(read).toHaveBeenCalledTimes(2);
		expect(banner()).toBeNull();
	});

	it('says nothing was changed when keeping it off fails, and can be asked again', async () => {
		keep.mockRejectedValueOnce(new Error('no answer')).mockResolvedValueOnce(true);

		await press(COPY.keepOff);
		expect(banner()?.textContent).toContain(COPY.nothingChanged);
		expect(banner()?.textContent).not.toContain(COPY.reminder);

		await press(COPY.keepOff);
		expect(banner()).toBeNull();
	});

	it('says nothing was changed when turning it back on fails, and frees the press', async () => {
		let fail: (why: Error) => void = () => {};
		turn.mockReturnValue(new Promise((_, reject) => (fail = reject)));

		await press(COPY.turnBackOn);
		expect(button(COPY.turnBackOn).disabled).toBe(true);

		fail(new Error('no answer'));
		await settle();
		expect(turn).toHaveBeenCalledExactlyOnceWith(true);
		expect(banner()?.textContent).toContain(COPY.nothingChanged);
		expect(button(COPY.turnBackOn).disabled).toBe(false);
	});
});
