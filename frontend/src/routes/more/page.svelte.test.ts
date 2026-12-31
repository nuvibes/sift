/* More, the phone's list of Settings and the account. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { SETTINGS_SECTIONS } from '$lib/settings-ui/sections';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
import { noServerAt } from '../../test-setup';

/* The messages row counts on its way up. */
noServerAt('/api/messages/unread');

const mocks = vi.hoisted(() => ({
	admin: true,
	openSettingsInstead: vi.fn((event: MouseEvent) => event.preventDefault()),
	signOut: vi.fn(async () => undefined)
}));

vi.mock('$lib/shell/session.svelte', () => ({
	session: {
		get isAdmin() {
			return mocks.admin;
		},
		get viewer() {
			return { username: 'wren', role: mocks.admin ? 'admin' : 'guest' };
		}
	}
}));
vi.mock('$lib/settings-ui/settings-view', () => ({
	openSettingsInstead: mocks.openSettingsInstead
}));
vi.mock('$lib/shell/sign-out', () => ({ signOut: mocks.signOut }));

const Page = (await import('./+page.svelte')).default;

let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	phoneWidth.yes = false;
	vault.loaded = vault.unlocked = vault.pinSet = false;
	vi.restoreAllMocks();
	vi.clearAllMocks();
});

function open(admin: boolean): HTMLElement {
	mocks.admin = admin;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	flushSync();
	return host;
}

function sections(page: HTMLElement): string[] {
	return [...page.querySelectorAll<HTMLAnchorElement>('a.go')].map(
		(row) => row.getAttribute('href') ?? ''
	);
}

describe('the More list', () => {
	it('lists every section of Settings for an admin, in the order Settings does', () => {
		expect(sections(open(true))).toEqual(SETTINGS_SECTIONS.map((one) => `/settings/${one.id}`));
	});

	it("leaves a phone's list without the keys, and names Downloads apart from its tab", () => {
		phoneWidth.yes = true;
		const page = open(true);
		expect(sections(page)).toEqual(
			SETTINGS_SECTIONS.filter((one) => one.id !== 'shortcuts').map((one) => `/settings/${one.id}`)
		);
		const downloads = page.querySelector('a[href="/settings/downloads"] .name');
		expect(downloads?.textContent).toBe('Download settings');
	});

	it('offers a guest only the sections a guest can open', () => {
		expect(sections(open(false))).toEqual(
			SETTINGS_SECTIONS.filter((one) => !one.admin).map((one) => `/settings/${one.id}`)
		);
	});

	it('opens a section over this list rather than leaving it', () => {
		const page = open(true);
		const appearance = page.querySelector<HTMLAnchorElement>('a[href="/settings/appearance"]');

		appearance?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));

		expect(mocks.openSettingsInstead).toHaveBeenCalledWith(expect.any(MouseEvent), 'appearance');
	});

	it('says who is signed in, and signs out from here', () => {
		const page = open(true);

		expect(page.textContent?.replace(/\s+/g, ' ')).toContain('Signed in as wren');
		const button = [...page.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === 'Sign out'
		);
		button?.click();
		flushSync();

		expect(mocks.signOut).toHaveBeenCalledOnce();
	});

	it('ends with Sign out, below every section, for an admin and a guest alike', () => {
		for (const admin of [true, false]) {
			const page = open(admin);
			const rows = [...page.querySelectorAll('a.go')];
			const button = [...page.querySelectorAll('button')].find(
				(one) => one.textContent?.trim() === 'Sign out'
			);
			expect(button, `admin ${admin}`).toBeDefined();
			/* Following: the button comes after the last section's row in the page's own order. */
			const after = rows.at(-1)!.compareDocumentPosition(button!);
			expect(after & Node.DOCUMENT_POSITION_FOLLOWING, `admin ${admin}`).toBeTruthy();
			unmount(drawn!);
			drawn = undefined;
			host?.remove();
		}
	});

	it('heads the sections with the groups Settings uses', () => {
		const text = open(true).textContent ?? '';

		for (const heading of ['Settings', 'Library', 'Recognition', 'Personal', 'System']) {
			expect(text).toContain(heading);
		}
	});
});

describe("what a phone's top bar does not hold", () => {
	const words = (page: HTMLElement) =>
		[...page.querySelectorAll('button')].map((one) => one.textContent?.trim() ?? '');

	it('is Messages, first on the page, and nothing on a wide window', () => {
		phoneWidth.yes = true;
		vault.loaded = true;
		const first = open(false).querySelector('.section-stack button');
		expect(first?.getAttribute('aria-label')).toBe('Messages');
		unmount(drawn!);
		host?.remove();

		phoneWidth.yes = false;
		const wide = open(false);
		expect(wide.querySelector('button[aria-label="Messages"]')).toBeNull();
		expect(words(wide).join(' ')).not.toContain('Hidden');
	});

	it('is Hidden, in the words of the press the desk has', () => {
		phoneWidth.yes = true;
		expect(words(open(true)).join(' '), 'drawn before its state is known').not.toContain('Hidden');

		vault.loaded = true;
		flushSync();
		expect(words(host!).join(' ')).toContain('Create a PIN to use Hidden');
		vault.pinSet = true;
		flushSync();
		const ask = vi.spyOn(vaultPrompt, 'ask').mockImplementation(() => undefined);
		const press = (say: string) =>
			[...host!.querySelectorAll('button')].find((one) => one.textContent?.includes(say))!.click();
		press('Unlock Hidden with your PIN');
		expect(ask).toHaveBeenCalledOnce();

		vault.unlocked = true;
		flushSync();
		const lock = vi.spyOn(vault, 'lock').mockResolvedValue(true);
		press('Lock Hidden');
		expect(lock).toHaveBeenCalledOnce();
	});
});
