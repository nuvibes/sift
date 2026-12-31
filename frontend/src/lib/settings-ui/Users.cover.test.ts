/* Acting on a guest when it does not go through, the invite link by hand, and the page of what one
 * guest can see. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import Users from './Users.svelte';
import { GRANTS_PAGE } from './Users.search';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	put: vi.fn(),
	del: vi.fn(),
	copyText: vi.fn(),
	show: vi.fn(),
	/* A component that draws nothing: the groups and the rules have their own test files. */
	nothing: () => {}
}));

vi.mock('$lib/shell/session.svelte', () => ({
	session: { viewer: { id: 'u1', username: 'ada', role: 'admin' }, isAdmin: true, load: vi.fn() }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copyText }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, put: mocks.put, del: mocks.del }
}));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: async () => new Map([['network.public_address', '']])
}));
vi.mock('./GuestGroups.svelte', () => ({ default: mocks.nothing }));
vi.mock('./GuestRules.svelte', () => ({ default: mocks.nothing }));
/* Whose page is open is what this file asks of it. */
vi.mock('./UserGrants.svelte', () => ({
	default: (anchor: Comment, props: { user: string }) => {
		const page = document.createElement('p');
		page.className = 'the-grants';
		page.textContent = props.user;
		anchor.before(page);
	}
}));

const GUEST = {
	id: 'u2',
	username: 'wren',
	role: 'guest',
	disabled: false,
	created_at: 1,
	signed_in: 1,
	invite_ends_at: null as number | null
};
const OTHER = { ...GUEST, id: 'u3', username: 'heron' };

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

async function settle() {
	for (let round = 0; round < 10; round += 1) await tick();
	flushSync();
}

async function draw(users = [GUEST, OTHER]) {
	mocks.get.mockResolvedValue(users);
	host = document.createElement('div');
	document.body.append(host);
	drawn = [
		mount(Users, { target: host }),
		mount(DrilldownPage, { target: host, props: { behind: 'User Management' } })
	];
	await settle();
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();

/** Choose a verb from one guest's own menu. */
async function choose(verb: string, username = 'wren') {
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="menuitem"]')).toBeNull();
	});
	host.querySelector<HTMLElement>(`[aria-label="More for ${username}"]`)?.click();
	const item = await vi.waitFor(() => {
		flushSync();
		const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
			(one) => words(one) === verb
		);
		if (!found) throw new Error(`no ${verb} yet`);
		return found;
	});
	item.click();
	await settle();
}

async function press(label: string) {
	const button = [...host.querySelectorAll('button')].find((one) => words(one) === label);
	if (!button) throw new Error(`no button ${label}`);
	button.click();
	await settle();
}

function field(label: string): HTMLInputElement {
	const tag = [...host.querySelectorAll('label')].find((one) => words(one) === label);
	const box = tag ? document.getElementById(tag.htmlFor) : null;
	if (!(box instanceof HTMLInputElement)) throw new Error(`no field ${label}`);
	return box;
}

async function type(label: string, text: string) {
	field(label).value = text;
	field(label).dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
}

async function submit(label: string) {
	field(label)
		.closest('form')
		?.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
	await settle();
}

beforeEach(() => {
	for (const act of [mocks.post, mocks.put, mocks.del]) act.mockResolvedValue(undefined);
});

afterEach(() => {
	for (const one of drawn) unmount(one);
	drawn = [];
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('an act that does not go through', () => {
	it('says the guest was not signed out', async () => {
		mocks.post.mockRejectedValue(new Error('down'));
		await draw();

		await choose('Sign out everywhere');
		document.querySelector<HTMLElement>('[role="alertdialog"] .confirm')?.click();
		await settle();

		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/auth/users/u2/sign-out');
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't sign wren out", {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it('says no invite link was made, and shows none', async () => {
		mocks.post.mockRejectedValue(new Error('down'));
		await draw();

		await choose('Create invite link');

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't create a link for wren", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(host.textContent).not.toContain('Invite link for wren');
	});

	it('says the invite link was not canceled, and still offers to', async () => {
		mocks.del.mockRejectedValue(new Error('down'));
		await draw([{ ...GUEST, invite_ends_at: Math.floor(Date.now() / 1000) + 86_400 }]);
		const cancel = host.querySelector<HTMLButtonElement>(
			'[aria-label="Cancel the invite link for wren"]'
		);

		cancel?.click();
		await settle();

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't cancel the link for wren", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(cancel?.isConnected).toBe(true);
		expect(cancel?.disabled).toBe(false);
	});

	it('says under the name that a rename was not saved, and keeps what was typed', async () => {
		mocks.post.mockRejectedValue(new Error('down'));
		await draw();
		await choose('Rename');
		const form = [...host.querySelectorAll('form')].at(-1)!;
		const box = form.querySelector('input')!;
		expect(box.value).toBe('wren');
		box.value = 'marsh wren';
		box.dispatchEvent(new Event('input', { bubbles: true }));

		form.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
		await settle();

		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/auth/users/u2/username', {
			body: { username: 'marsh wren' }
		});
		expect(form.textContent).toContain("Sift couldn't save the username.");
		expect(box.value).toBe('marsh wren');
	});

	it('says under the password that a new one was not saved', async () => {
		mocks.post.mockRejectedValue(new Error('down'));
		await draw();
		await choose('Reset password');
		await type('New password', 'heron-lantern-quiet-74');
		await type('New password again', 'heron-lantern-quiet-74');

		await submit('New password');

		expect(host.textContent).toContain("Sift couldn't save the new password.");
		expect(field('New password').getAttribute('aria-invalid')).toBe('true');
	});
});

it('puts a password reset away with Cancel, sending nothing, and opens it empty again', async () => {
	await draw();
	await choose('Reset password');
	await type('New password', 'heron-lantern-quiet-74');
	await type('New password again', 'heron-lantern-quiet-74');

	await press('Cancel');
	expect(host.textContent).not.toContain('New password for wren');
	expect(mocks.post).not.toHaveBeenCalled();

	await choose('Reset password', 'heron');
	expect(host.textContent).toContain('New password for heron');
	expect(field('New password').value).toBe('');
	expect(field('New password again').value).toBe('');
});

it.each([
	[true, 'Link copied', 'success'],
	[false, "Sift couldn't copy the link. Select it and copy it yourself.", 'error']
])('copies the whole invite link, copied: %s', async (copied, sentence, tone) => {
	mocks.copyText.mockResolvedValue(copied);
	mocks.post.mockResolvedValue({ token: 'tok123', expires_at: 0 });
	await draw();
	await choose('Create invite link');

	await press('Copy link');

	expect(mocks.copyText).toHaveBeenCalledExactlyOnceWith(`${window.location.origin}/invite#tok123`);
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence, { tone });
});

it("draws the page of what one guest can see for that guest, then another's", async () => {
	await draw();
	const open = () => [...host.querySelectorAll('.the-grants')].at(-1)?.textContent;

	await choose(GRANTS_PAGE.verb);
	expect(open()).toBe('u2');
	expect(host.textContent).toContain(GRANTS_PAGE.title('wren'));

	drilldown.close();
	flushSync();
	await choose(GRANTS_PAGE.verb, 'heron');
	expect(open()).toBe('u3');
	expect(host.textContent).toContain(GRANTS_PAGE.title('heron'));
});
