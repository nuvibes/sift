/* Acting on guests: creating one by hand or at random, renaming, a new password, turning sign-in
 * off and deleting, with what each refusal says. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import Users from './Users.svelte';
import { ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { copyText } from '$lib/shell/clipboard';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	put: vi.fn(),
	del: vi.fn(),
	session: {
		viewer: { id: 'u1', username: 'ada', role: 'admin' },
		isAdmin: true,
		load: vi.fn(async () => {})
	}
}));

vi.mock('$lib/api/client', async () => {
	const actual = await vi.importActual<typeof import('$lib/api/client')>('$lib/api/client');
	return { ...actual, api: { get: mocks.get, post: mocks.post, put: mocks.put, del: mocks.del } };
});
vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));
vi.mock('$lib/shell/clipboard', async (original) => ({
	...(await original<typeof import('$lib/shell/clipboard')>()),
	copyText: vi.fn(async () => true)
}));
vi.mock('$lib/library/guest-groups', async () => {
	const actual = await vi.importActual<typeof import('$lib/library/guest-groups')>(
		'$lib/library/guest-groups'
	);
	return { ...actual, fetchGroups: async () => [] };
});

const ADMIN = { id: 'u1', username: 'ada', role: 'admin', disabled: false, created_at: 0 };
const GUEST = { id: 'u2', username: 'wren', role: 'guest', disabled: false, created_at: 1 };
const PASSWORD = 'heron-lantern-quiet-74';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 6; round += 1) {
		flushSync();
		await tick();
	}
	flushSync();
}

async function show(users: unknown[] = [ADMIN, GUEST]) {
	mocks.get.mockResolvedValue(users);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Users, { target: host });
	await settle();
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const said = () => vi.mocked(toasts.show).mock.calls.map(([message]) => message);

/** A field by the words of its label. */
function field(label: string, within: ParentNode = document): HTMLInputElement {
	const tag = [...within.querySelectorAll('label')].find((one) => words(one) === label);
	const box = tag?.htmlFor ? document.getElementById(tag.htmlFor) : null;
	if (!(box instanceof HTMLInputElement)) throw new Error(`no field labelled ${label}`);
	return box;
}

async function type(box: HTMLInputElement, text: string) {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
}

async function submitAround(box: HTMLInputElement) {
	box.closest('form')?.requestSubmit();
	await settle();
}

async function press(row: string) {
	const trigger = [...host.querySelectorAll('button')].find((each) =>
		(each.getAttribute('aria-label') ?? '').startsWith('More for')
	);
	trigger?.click();
	await vi.waitFor(() =>
		expect([...document.querySelectorAll('[role="menuitem"]')].map(words)).toContain(row)
	);
	[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
		.find((item) => words(item) === row)
		?.click();
	await settle();
}

beforeEach(() => {
	for (const mock of [mocks.get, mocks.post, mocks.put, mocks.del]) mock.mockReset();
	vi.mocked(toasts.show).mockClear();
	mocks.session.load.mockClear();
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe('creating a guest by hand', () => {
	async function fill(username: string, first: string, again: string) {
		await type(field('Username'), username);
		await type(field('First password'), first);
		await type(field('First password again'), again);
	}

	it('sends the name and the first password, empties the form and says so', async () => {
		await show();
		mocks.post.mockResolvedValue(GUEST);
		await fill('lark', PASSWORD, PASSWORD);

		await submitAround(field('Username'));

		expect(mocks.post).toHaveBeenCalledWith('/auth/users', {
			body: { username: 'lark', password: PASSWORD }
		});
		expect(field('Username').value).toBe('');
		expect(said()).toContain('Guest created');
	});

	it('sends nothing when the two passwords differ, and says so', async () => {
		await show();
		await fill('lark', PASSWORD, `${PASSWORD}x`);

		await submitAround(field('Username'));

		expect(mocks.post).not.toHaveBeenCalled();
		expect(host.textContent).toContain("The two passwords don't match.");
	});

	it("says the server's words under the name when the name is taken", async () => {
		await show();
		mocks.post.mockRejectedValue(new ApiError(409, 'Conflict', 'Somebody is called lark already.'));
		await fill('lark', PASSWORD, PASSWORD);

		await submitAround(field('Username'));

		expect(host.textContent).toContain('Somebody is called lark already.');
	});

	it('says under the password when the server refuses it', async () => {
		await show();
		mocks.post.mockRejectedValue(
			new ApiError(422, 'Unprocessable', 'That password is too common.')
		);
		await fill('lark', PASSWORD, PASSWORD);

		await submitAround(field('Username'));

		expect(host.textContent).toContain('That password is too common.');
	});

	it('says any other failure in a toast', async () => {
		await show();
		mocks.post.mockRejectedValue(new Error('down'));
		await fill('lark', PASSWORD, PASSWORD);

		await submitAround(field('Username'));

		expect(said()).toContain("Sift couldn't create the guest");
	});
});

describe('creating a guest at random', () => {
	const createButton = () =>
		[...host.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === 'Create');

	it('shows the name and the password once, copies it, and puts it away with Done', async () => {
		await show();
		mocks.post.mockResolvedValue({
			user: { ...GUEST, username: 'quiet-otter' },
			password: PASSWORD
		});

		createButton()?.click();
		await settle();

		expect(mocks.post).toHaveBeenCalledWith('/auth/users/generate');
		expect(host.querySelector('.generated .username')?.textContent).toBe('quiet-otter');
		expect(host.querySelector('.generated .password')?.textContent).toBe(PASSWORD);

		[...host.querySelectorAll<HTMLButtonElement>('.generated button')]
			.find((one) => words(one) === 'Copy password')
			?.click();
		await settle();
		expect(copyText).toHaveBeenCalledWith(PASSWORD);
		expect(said()).toContain('Password copied');

		[...host.querySelectorAll<HTMLButtonElement>('.generated button')]
			.find((one) => words(one) === 'Done')
			?.click();
		await settle();
		expect(host.querySelector('.generated')).toBeNull();
	});

	it('says to write the password down when it cannot be copied', async () => {
		await show();
		mocks.post.mockResolvedValue({ user: GUEST, password: PASSWORD });
		vi.mocked(copyText).mockResolvedValueOnce(false);
		createButton()?.click();
		await settle();

		[...host.querySelectorAll<HTMLButtonElement>('.generated button')]
			.find((one) => words(one) === 'Copy password')
			?.click();
		await settle();

		expect(said()).toContain("Sift couldn't copy the password. Write it down instead.");
	});

	it('says so when no guest could be created', async () => {
		await show();
		mocks.post.mockRejectedValue(new Error('down'));

		createButton()?.click();
		await settle();

		expect(said()).toContain("Sift couldn't create a guest");
	});
});

describe('renaming a guest', () => {
	it('opens on their name and sends the new one', async () => {
		await show();
		mocks.post.mockResolvedValue(GUEST);

		await press('Rename');
		expect(host.textContent).toContain('Rename wren');
		const name = [...host.querySelectorAll<HTMLInputElement>('input')].find(
			(one) => one.value === 'wren'
		) as HTMLInputElement;
		await type(name, 'wren-two');
		await submitAround(name);

		expect(mocks.post).toHaveBeenCalledWith('/auth/users/u2/username', {
			body: { username: 'wren-two' }
		});
		expect(said()).toContain('Guest renamed');
		expect(mocks.session.load).not.toHaveBeenCalled();
	});

	it("says the server's words when the name is taken", async () => {
		await show();
		mocks.post.mockRejectedValue(new ApiError(409, 'Conflict', 'That name is taken.'));

		await press('Rename');
		const name = [...host.querySelectorAll<HTMLInputElement>('input')].find(
			(one) => one.value === 'wren'
		) as HTMLInputElement;
		await submitAround(name);

		expect(host.textContent).toContain('That name is taken.');
	});
});

describe('a new password for a guest', () => {
	it('signs them out with the new password and says so', async () => {
		await show();
		mocks.post.mockResolvedValue(undefined);

		await press('Reset password');
		await type(field('New password'), PASSWORD);
		await type(field('New password again'), PASSWORD);
		await submitAround(field('New password'));

		expect(mocks.post).toHaveBeenCalledWith('/auth/users/u2/password', {
			body: { new_password: PASSWORD }
		});
		expect(said()).toContain('wren has been signed out and needs the new password');
	});

	it('sends nothing when the two differ', async () => {
		await show();

		await press('Reset password');
		await type(field('New password'), PASSWORD);
		await type(field('New password again'), 'other');
		await submitAround(field('New password'));

		expect(mocks.post).not.toHaveBeenCalled();
		expect(host.textContent).toContain("The two passwords don't match.");
	});

	it("says the server's words when it refuses the password", async () => {
		await show();
		mocks.post.mockRejectedValue(new ApiError(422, 'Unprocessable', 'Too short.'));

		await press('Reset password');
		await type(field('New password'), PASSWORD);
		await type(field('New password again'), PASSWORD);
		await submitAround(field('New password'));

		expect(host.textContent).toContain('Too short.');
	});
});

describe('turning sign-in off, and deleting', () => {
	it('turns a guest sign-in off', async () => {
		await show();
		mocks.put.mockResolvedValue(GUEST);

		await press('Turn off sign-in');

		expect(mocks.put).toHaveBeenCalledWith('/auth/users/u2/disabled', {
			body: { disabled: true }
		});
	});

	it('says so when sign-in could not be changed', async () => {
		await show();
		mocks.put.mockRejectedValue(new Error('down'));

		await press('Turn off sign-in');

		expect(said()).toContain("Sift couldn't change that guest's sign-in");
	});

	it('deletes after the question, and says it was deleted', async () => {
		await show();
		mocks.del.mockResolvedValue(undefined);

		await press('Delete');
		[...document.querySelectorAll<HTMLButtonElement>('button')]
			.find((one) => words(one) === 'Delete guest')
			?.click();
		await settle();

		expect(mocks.del).toHaveBeenCalledWith('/auth/users/u2');
		await vi.waitFor(() => expect(said()).toContain('wren was deleted'));
	});

	it('says when a guest could not be deleted', async () => {
		await show();
		mocks.del.mockRejectedValue(new Error('down'));

		await press('Delete');
		[...document.querySelectorAll<HTMLButtonElement>('button')]
			.find((one) => words(one) === 'Delete guest')
			?.click();
		await settle();

		await vi.waitFor(() => expect(said()).toContain("Sift couldn't delete wren"));
	});
});

describe('resetting one guest after another', () => {
	it('opens with nothing typed for the guest before', async () => {
		await show([ADMIN, GUEST]);
		await press('Reset password');
		await type(field('New password'), PASSWORD);
		await type(field('New password again'), 'something-else-19');
		await submitAround(field('New password'));
		expect(document.body.textContent).toContain("The two passwords don't match.");

		await press('Reset password');
		expect(field('New password').value).toBe('');
		expect(field('New password again').value).toBe('');
		expect(document.body.textContent).not.toContain("The two passwords don't match.");
	});
});
