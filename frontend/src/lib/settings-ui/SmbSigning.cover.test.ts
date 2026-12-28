import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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

describe('in a window that cannot change signing', () => {
	/** What the server says of the app on its computer, and of the library's folders. */
	function serverSays(hasApp: boolean, kind: 'nas' | 'local'): void {
		delete window.sift;
		vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
			path === '/desktop'
				? { has_app: hasApp, machine: 'harbor-pc', starts_with_windows: true, sharing: null }
				: { roots: [{ path: 'Z:\\harbor', kind }] }) as never);
	}
	const line = () => document.querySelector('[data-testid="smb-signing-elsewhere"]');

	it('says signing is set in the Sift app on the computer running Sift', async () => {
		serverSays(true, 'nas');
		draw();
		const said = (await until(line)).textContent;

		expect(said).toContain(COPY.heading);
		expect(said).toContain(
			'Set this in the Sift app on the computer running Sift, where Windows shows its own ' +
				"prompt. You can't change signing from here."
		);
		expect(said).toContain(COPY.what);
		expect(row()).toBeNull();
		expect(line()?.textContent).not.toContain(COPY.turnOff);
	});

	it.each([
		['no Sift app runs there', false, 'nas'],
		['no library folder is on a network share', true, 'local']
	] as const)('says nothing where %s', async (_why, hasApp, kind) => {
		serverSays(hasApp, kind);
		draw();
		await vi.waitFor(() => expect(api.get).toHaveBeenCalledWith('/desktop'));
		await new Promise((done) => setTimeout(done));
		flushSync();

		expect(line()).toBeNull();
	});

	it('says nothing when the folders cannot be read', async () => {
		serverSays(true, 'nas');
		const answers = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation(async (path, ...rest) => {
			if (path === '/library/roots') throw new Error('no answer');
			return answers(path, ...rest);
		});
		draw();
		await vi.waitFor(() => expect(api.get).toHaveBeenCalledWith('/library/roots'));
		await new Promise((done) => setTimeout(done));
		flushSync();

		expect(line()).toBeNull();
	});

	it('says nothing to a guest, and asks nothing', async () => {
		serverSays(true, 'nas');
		vi.spyOn(session, 'isAdmin', 'get').mockReturnValue(false);
		draw();
		await new Promise((done) => setTimeout(done));
		flushSync();

		expect(line()).toBeNull();
		expect(api.get).not.toHaveBeenCalled();
	});
});
