import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { session } from '$lib/shell/session.svelte';
import { COPY, type SigningReport } from './smb-signing';
import SmbSigning from './SmbSigning.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

const off: SigningReport = {
	state: 'not_required',
	offFromSift: false,
	keptOff: false,
	shares: true
};
const smbSigning = vi.fn(async () => off);
const setSmbSigning = vi.fn();

beforeEach(() => {
	smbSigning.mockReset().mockResolvedValue(off);
	setSmbSigning.mockReset();
	vi.spyOn(session, 'isAdmin', 'get').mockReturnValue(true);
	vi.spyOn(api, 'get').mockResolvedValue({ roots: [{ path: 'Z:\\harbor' }] } as never);
	window.sift = { smbSigning, setSmbSigning, keepSmbSigningOff: async () => true };
});

afterEach(() => {
	delete window.sift;
});

const row = () => document.querySelector('[data-testid="smb-signing"]');

function draw(): void {
	drawn = mount(SmbSigning, { target: document.body }) as Record<string, unknown>;
}

it('draws nothing where the app cannot ask Windows', async () => {
	smbSigning.mockRejectedValue(new Error('no answer'));
	draw();
	await vi.waitFor(() => expect(smbSigning).toHaveBeenCalledOnce());
	await vi.waitFor(() => expect(smbSigning.mock.settledResults[0].type).toBe('rejected'));
	flushSync();

	expect(row()).toBeNull();
});

it('says nothing was changed when the app fails to turn signing on, and may be pressed again', async () => {
	setSmbSigning.mockRejectedValue(new Error('no answer'));
	draw();
	await until(row);
	const press = () =>
		document.querySelector<HTMLButtonElement>('[data-testid="smb-signing"] button')!;
	press().click();

	await until(
		() =>
			document.querySelector('[data-testid="smb-signing-said"]')?.textContent ===
			COPY.nothingChanged
	);
	expect(setSmbSigning).toHaveBeenCalledExactlyOnceWith(true);
	expect(press().disabled).toBe(false);
	expect(document.querySelector('[data-testid="smb-signing-state"]')?.textContent).toBe(
		COPY.state.not_required
	);
});
