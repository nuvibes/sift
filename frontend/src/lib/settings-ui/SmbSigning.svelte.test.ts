import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick } from 'svelte';

import { api } from '$lib/api/client';
import { session } from '$lib/shell/session.svelte';
import { askAgain } from '$lib/shell/ask-again.svelte';
import SmbSigning from './SmbSigning.svelte';
import SigningReminder from '$lib/components/shell/SigningReminder.svelte';
import {
	COPY,
	REMIND_EVERY_MS,
	changeSaid,
	reminderOwed,
	type SigningChange,
	type SigningReport
} from './smb-signing';

/* A fake desktop app: Windows' state, and what a change answers. Nothing reaches Windows. */
let report: SigningReport;
let change: SigningChange;
let asked: string[][];
let turned: boolean[];
let keptOff: number;
/* What the password dialog answers: given, or closed. */
let passwordGiven: boolean;
let passwordAsked: (string | null)[];
let host: HTMLElement;

function desktop(present = true): void {
	asked = [];
	turned = [];
	keptOff = 0;
	passwordGiven = true;
	passwordAsked = [];
	vi.spyOn(askAgain, 'ask').mockImplementation(async (why = null) => {
		passwordAsked.push(why);
		return passwordGiven;
	});
	window.sift = present
		? {
				smbSigning: async (folders: string[]) => {
					asked.push(folders);
					return report;
				},
				setSmbSigning: async (on: boolean) => {
					turned.push(on);
					report = { ...report, state: change.state, offFromSift: change.state !== 'required' };
					return change;
				},
				keepSmbSigningOff: async () => {
					keptOff += 1;
					report = { ...report, keptOff: true };
					return true;
				}
			}
		: { isDesktop: true };
}

async function draw(component: typeof SmbSigning, admin = true): Promise<void> {
	vi.spyOn(session, 'isAdmin', 'get').mockReturnValue(admin);
	vi.spyOn(api, 'get').mockResolvedValue({
		roots: [{ path: 'C:\\Photos' }, { path: 'Z:\\Photos' }]
	} as never);
	host = document.createElement('div');
	document.body.append(host);
	mount(component, { target: host });
	for (let i = 0; i < 6; i += 1) await tick();
	flushSync();
}

async function press(text: string): Promise<void> {
	const button = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes(text)
	);
	expect(button, text).toBeDefined();
	button?.click();
	for (let i = 0; i < 8; i += 1) await tick();
	flushSync();
}

afterEach(() => {
	vi.restoreAllMocks();
	vi.useRealTimers();
	host?.remove();
	document.body.innerHTML = '';
	delete window.sift;
});

describe('on Settings > Performance', () => {
	it('is drawn for an admin with a library folder on a share, and says what signing does', async () => {
		report = { state: 'required', offFromSift: false, keptOff: false, shares: true };
		desktop();
		await draw(SmbSigning);

		expect(asked).toEqual([['C:\\Photos', 'Z:\\Photos']]);
		const text = host.textContent ?? '';
		for (const said of [COPY.what, COPY.whole, COPY.speed, COPY.reconnect, COPY.nas]) {
			expect(text).toContain(said);
		}
		expect(host.querySelector('[data-testid="smb-signing-off"]')).toBeNull();
	});

	it('is not drawn with no folder on a share, for a guest, or where the app is not this PC-s', async () => {
		report = { state: 'required', offFromSift: false, keptOff: false, shares: false };
		desktop();
		await draw(SmbSigning);
		expect(host.querySelector('[data-testid="smb-signing"]')).toBeNull();

		report = { ...report, shares: true };
		host.remove();
		desktop();
		await draw(SmbSigning, false);
		expect(host.querySelector('[data-testid="smb-signing"]')).toBeNull();
		expect(asked).toEqual([]);

		/* A window showing Sift on another computer, or a browser: the verbs are not there. */
		host.remove();
		desktop(false);
		await draw(SmbSigning);
		expect(host.querySelector('[data-testid="smb-signing"]')).toBeNull();
	});

	it('says what Windows says after a press, with the caution standing while it is off', async () => {
		report = { state: 'required', offFromSift: false, keptOff: false, shares: true };
		change = { outcome: 'changed', state: 'not_required' };
		desktop();
		await draw(SmbSigning);
		await press(COPY.turnOff);

		expect(turned).toEqual([false]);
		expect(host.querySelector('[data-testid="smb-signing-off"]')?.textContent).toContain(
			COPY.stillOff
		);
		expect(host.textContent).toContain(COPY.turnBackOn);
	});

	it('says a refused approval as nothing changed', async () => {
		report = { state: 'required', offFromSift: false, keptOff: false, shares: true };
		change = { outcome: 'refused', state: 'required' };
		desktop();
		await draw(SmbSigning);
		await press(COPY.turnOff);

		expect(host.querySelector('[data-testid="smb-signing-said"]')?.textContent).toBe(
			COPY.nothingChanged
		);
		expect(host.querySelector('[data-testid="smb-signing-state"]')?.textContent).toBe(
			COPY.state.required
		);
	});
});

describe('what an answer says', () => {
	it('is what Windows read back, not what was asked', () => {
		expect(changeSaid({ outcome: 'not_held', state: 'required' })).toContain(
			"Signing is required. Windows didn't keep the change"
		);
		expect(changeSaid({ outcome: 'changed', state: 'required' })).toBe(
			'Signing is required again.'
		);
		expect(changeSaid({ outcome: 'changed', state: 'not_required' })).toContain(
			'Restart the computer running Sift to make sure'
		);
		for (const outcome of ['refused', 'canceled', 'unavailable'] as const) {
			expect(changeSaid({ outcome, state: 'not_required' })).toBe(COPY.nothingChanged);
		}
	});
});

describe('the reminder', () => {
	it('is owed only while it is off and was turned off from Sift', () => {
		expect(
			reminderOwed({ state: 'not_required', offFromSift: true, keptOff: false, shares: false })
		).toBe(true);
		expect(
			reminderOwed({ state: 'not_required', offFromSift: false, keptOff: false, shares: true })
		).toBe(false);
		expect(
			reminderOwed({ state: 'required', offFromSift: true, keptOff: false, shares: true })
		).toBe(false);
		expect(reminderOwed(null)).toBe(false);
	});

	it('stands at the start of the window, turns signing back on, and goes', async () => {
		report = { state: 'not_required', offFromSift: true, keptOff: false, shares: false };
		change = { outcome: 'changed', state: 'required' };
		desktop();
		await draw(SigningReminder);

		expect(host.querySelector('[data-testid="signing-reminder"]')?.textContent).toContain(
			COPY.reminder
		);
		await press(COPY.turnBackOn);
		expect(turned).toEqual([true]);
		expect(host.querySelector('[data-testid="signing-reminder"]')).toBeNull();
	});

	it('stays, saying what Windows says, when the change does not hold', async () => {
		report = { state: 'not_required', offFromSift: true, keptOff: false, shares: false };
		change = { outcome: 'not_held', state: 'not_required' };
		desktop();
		await draw(SigningReminder);
		await press(COPY.turnBackOn);

		const banner = host.querySelector('[data-testid="signing-reminder"]');
		expect(banner?.textContent).toContain("Windows didn't keep the change");
	});

	it('is not drawn for somebody whose PC never required it, nor for a guest', async () => {
		report = { state: 'not_required', offFromSift: false, keptOff: false, shares: false };
		desktop();
		await draw(SigningReminder);
		expect(host.querySelector('[data-testid="signing-reminder"]')).toBeNull();

		host.remove();
		report = { state: 'not_required', offFromSift: true, keptOff: false, shares: false };
		desktop();
		await draw(SigningReminder, false);
		expect(host.querySelector('[data-testid="signing-reminder"]')).toBeNull();
	});

	it('once dismissed, comes back a day later, read live', async () => {
		vi.useFakeTimers();
		report = { state: 'not_required', offFromSift: true, keptOff: false, shares: false };
		desktop();
		await draw(SigningReminder);
		await press(COPY.dismiss);
		expect(host.querySelector('[data-testid="signing-reminder"]')).toBeNull();

		await vi.advanceTimersByTimeAsync(REMIND_EVERY_MS);
		flushSync();
		expect(asked.length).toBe(2);
		expect(host.querySelector('[data-testid="signing-reminder"]')).not.toBeNull();
	});
});

describe('the password', () => {
	it('is asked every time before turning signing off, and a closed dialog changes nothing', async () => {
		report = { state: 'required', offFromSift: false, keptOff: false, shares: true };
		change = { outcome: 'changed', state: 'not_required' };
		desktop();
		passwordGiven = false;
		await draw(SmbSigning);
		await press(COPY.turnOff);

		expect(passwordAsked).toEqual([COPY.passwordWhy]);
		expect(turned).toEqual([]);
		expect(host.querySelector('[data-testid="smb-signing-said"]')?.textContent).toBe(
			COPY.nothingChanged
		);
	});

	it('is never asked to turn it back on', async () => {
		report = { state: 'not_required', offFromSift: true, keptOff: false, shares: true };
		change = { outcome: 'changed', state: 'required' };
		desktop();
		await draw(SmbSigning);
		await press(COPY.turnBackOn);

		expect(passwordAsked).toEqual([]);
		expect(turned).toEqual([true]);
	});

	it('says so when the app refuses a change with no fresh password', () => {
		expect(changeSaid({ outcome: 'password', state: 'required' })).toBe(COPY.passwordSaid);
	});
});

describe('Keep it off', () => {
	it('ends the reminder, and no reminder is owed while it is kept off', async () => {
		expect(
			reminderOwed({ state: 'not_required', offFromSift: true, keptOff: true, shares: false })
		).toBe(false);

		report = { state: 'not_required', offFromSift: true, keptOff: false, shares: false };
		desktop();
		await draw(SigningReminder);
		await press(COPY.keepOff);

		expect(keptOff).toBe(1);
		expect(turned).toEqual([]);
		expect(host.querySelector('[data-testid="signing-reminder"]')).toBeNull();
	});
});
