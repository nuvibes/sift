/* The screen that makes a guest, and the promises its words make. */

import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick } from 'svelte';
import Users from './Users.svelte';
import { ONE_GUEST_EACH } from '$lib/library/sharing-marks';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	put: vi.fn(),
	del: vi.fn(),
	session: { viewer: { id: 'u1', username: 'kate', role: 'admin' }, isAdmin: true }
}));

vi.mock('$lib/api/client', async () => {
	const actual = await vi.importActual<typeof import('$lib/api/client')>('$lib/api/client');
	return {
		...actual,
		api: { get: mocks.get, post: mocks.post, put: mocks.put, del: mocks.del }
	};
});
vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));
/* No groups of guests in this file: the groups on this pane are `GuestGroups.svelte.test.ts`. */
vi.mock('$lib/library/guest-groups', async () => {
	const actual = await vi.importActual<typeof import('$lib/library/guest-groups')>(
		'$lib/library/guest-groups'
	);
	return { ...actual, fetchGroups: async () => [] };
});

const ADMIN = { id: 'u1', username: 'kate', role: 'admin', disabled: false, created_at: 0 };
const GUEST = { id: 'u2', username: 'sam', role: 'guest', disabled: false, created_at: 1 };
const BLOCKED = { ...GUEST, id: 'u3', username: 'alex', disabled: true };

let host: HTMLElement;

async function show(users: unknown[]) {
	mocks.get.mockResolvedValue(users);
	host = document.createElement('div');
	document.body.append(host);
	mount(Users, { target: host });
	flushSync();
	await tick();
	await tick();
	flushSync();
}

function text(): string {
	return host.textContent?.toLowerCase() ?? '';
}

function buttons(): HTMLButtonElement[] {
	return [...host.querySelectorAll('button')];
}

/* A guest's actions are behind one control, the same as a folder's, so reaching one means
 * opening it first. The menu is portalled to the end of the document, not inside the host. */
async function openMenu(): Promise<void> {
	const trigger = buttons().find((each) =>
		(each.getAttribute('aria-label') ?? '').startsWith('More for')
	);
	expect(trigger, 'no actions control on the row').toBeDefined();
	trigger?.click();
	await until(() => document.querySelectorAll('[role="menuitem"]').length > 0);
}

/** One of the actions, by the words on it. */
function action(words: string): HTMLElement | undefined {
	// The icon on a menu row is a LIGATURE, so its glyph is a private-use character sitting in
	// front of the words: part of the row's own text, which `trim()` does not touch.
	return [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(item) => item.textContent?.replace(/[\uE000-\uF8FF]/g, '').trim() === words
	);
}

/** Open the menu and press one of its actions. */
async function press(words: string): Promise<void> {
	await openMenu();
	const item = action(words);
	expect(item, `no "${words}" in the menu`).toBeDefined();
	item?.click();
	await tick();
}

/* The dialog is portalled to the end of the document, so it is not inside the mounted host. */
function cancel(): HTMLElement {
	const button = document.querySelector('.cancel');
	expect(button, 'the confirm dialog was not on screen').not.toBeNull();
	return button as HTMLElement;
}

/* The dialog leaves on a transition rather than in the same frame, so "it went" is a thing to
 * wait for. */
async function until(condition: () => boolean): Promise<void> {
	await vi.waitFor(() => expect(condition()).toBe(true));
}

beforeEach(() => {
	mocks.get.mockReset();
	mocks.post.mockReset();
	mocks.put.mockReset();
	mocks.del.mockReset();
});

afterEach(() => {
	host?.remove();
	/* And everything portalled out of it. */
	document.body.innerHTML = '';
});

describe('what the screen says about a new guest', () => {
	it('says the admin chooses the first password and the guest can change it', async () => {
		/* The decision this screen has to communicate honestly. */
		await show([ADMIN]);

		expect(text()).toContain('first password');
		expect(text()).toContain('they can only');
	});

	it('says plainly that no email is involved', async () => {
		// The absence people expect to be present. Somebody who assumes an invitation went out will
		// wait for the guest to receive one.
		await show([ADMIN]);

		expect(text()).toContain("sift doesn't send emails");
	});

	it('says a guest sees nothing until something is shared', async () => {
		/* Default-deny is the single most surprising thing about this feature: adding a user
		 * gives that person access to nothing whatsoever. */
		await show([ADMIN]);

		expect(text()).toContain("they can't see anything until you share it with them");
	});

	it('says, where a guest is created, what people using the same guest do to each other', async () => {
		await show([ADMIN]);

		expect(text()).toContain(ONE_GUEST_EACH.toLowerCase());
	});
});

describe('the list', () => {
	it('shows the guests and leaves the admin out of the manageable rows', async () => {
		/* An admin is named on the screen (they are signed in as one and the screen says so),
		 * but they are not a row with Block and Remove beside them. */
		await show([ADMIN, GUEST]);

		expect(text()).toContain('sam');
		// One actions control per manageable row, named for whose row it is. An admin has none.
		const triggers = [...host.querySelectorAll('[aria-label]')]
			.map((element) => element.getAttribute('aria-label') ?? '')
			.filter((label) => label.startsWith('More for'));
		expect(triggers).toEqual(['More for sam']);
	});

	it('says out loud that blocking ends the sessions they already have', async () => {
		/* The half an admin would not assume. "Blocked" reads as "cannot sign in next time", and a
		 * guest sitting in front of an open browser is exactly the case somebody blocks a user
		 * for. */
		await show([ADMIN, GUEST]);

		expect(text()).toContain('turning off sign-in also signs the guest out everywhere immediately');
	});

	it('keeps a blocked user visible rather than hiding it', async () => {
		// Somebody wondering why a guest cannot get in needs to find the row, not lose it.
		await show([ADMIN, BLOCKED]);

		expect(text()).toContain('alex');
		expect(text()).toContain('sign-in turned off');
	});

	it('offers to allow a blocked user back in', async () => {
		await show([ADMIN, BLOCKED]);

		mocks.put.mockResolvedValue(BLOCKED);
		await press('Turn on sign-in');

		expect(mocks.put).toHaveBeenCalledWith('/auth/users/u3/disabled', {
			body: { disabled: false }
		});
	});

	it('says nobody can see anything when there are no guests', async () => {
		await show([ADMIN]);

		expect(text()).toContain('no guests yet');
	});
});

describe('the confirmation in front of removing somebody', () => {
	it('asks before removing, and removes nothing until it is answered', async () => {
		/* No bin and no undo: removing a user takes their sessions and every share ever made to
		 * them. The click that opens the question must not be the click that answers it. */
		await show([ADMIN, GUEST]);

		await press('Delete');

		expect(mocks.del).not.toHaveBeenCalled();
		expect(document.body.textContent).toContain('Delete sam?');
	});

	it('goes away when it is dismissed', async () => {
		await show([ADMIN, GUEST]);
		await press('Delete');

		cancel().click();

		await until(() => !document.body.textContent?.includes('Delete sam?'));
		expect(mocks.del).not.toHaveBeenCalled();
	});

	it('and can be asked again after saying no once', async () => {
		/* The bug this pins, and it is the quiet kind. Deriving the dialog's open state from "is
		 * somebody being removed" means the dialog owns that flag while it is up and this screen
		 * never hears about Cancel. */
		await show([ADMIN, GUEST]);
		await press('Delete');
		cancel().click();
		await until(() => !document.body.textContent?.includes('Delete sam?'));

		await press('Delete');

		await until(() => Boolean(document.body.textContent?.includes('Delete sam?')));
	});
});

describe('when the users cannot be loaded', () => {
	it('says so rather than drawing an empty list that reads as no guests', async () => {
		/* An empty list and a failed load look identical, and one of them is a lie that would have an
		 * admin believe they had removed somebody. */
		mocks.get.mockRejectedValue(new Error('nope'));
		host = document.createElement('div');
		document.body.append(host);
		mount(Users, { target: host });
		flushSync();
		await tick();
		await tick();
		flushSync();

		expect(text()).toContain("couldn't load these users");
		expect(text()).not.toContain('no guests yet');
	});
});

describe('the guest rows are the shared row', () => {
	it('opens its verbs from a right-click as well as from the three dots', () => {
		/* A list of rows carrying verbs must answer the right-click too. */
		const source = readFileSync('src/lib/settings-ui/Users.svelte', 'utf8');
		expect(source).toContain('<DataRow');
		expect(source).toMatch(/<DataRow[\s\S]*?verbs=\{userVerbs\(user\)\}/);
		expect(source, 'a bare RowMenu answers no right-click').not.toContain('<RowMenu');
	});

	it('draws the list through DataRows, which holds it still under a pointer', () => {
		// A live list that re-sorts under the cursor moves the row somebody is reaching for.
		const source = readFileSync('src/lib/settings-ui/Users.svelte', 'utf8');
		expect(source).toContain('<DataRows');
	});
});

describe('signing a guest out, and inviting them', () => {
	it('says how many devices each guest is signed in on', async () => {
		await show([ADMIN, { ...GUEST, signed_in: 2 }, { ...BLOCKED, signed_in: 0 }]);

		expect(text()).toContain('signed in on 2 devices');
		expect(text()).toContain('not signed in anywhere');
	});

	it('signs a guest out everywhere only after the question naming them', async () => {
		await show([ADMIN, { ...GUEST, signed_in: 1 }]);
		await press('Sign out everywhere');
		await until(() => document.body.textContent?.includes('Sign sam out everywhere?') ?? false);
		expect(mocks.post).not.toHaveBeenCalled();

		mocks.post.mockResolvedValue(undefined);
		const confirm = [...document.querySelectorAll('button')].find(
			(each) => each.textContent?.trim() === 'Sign out everywhere'
		);
		confirm?.click();
		await until(() => mocks.post.mock.calls.length > 0);
		expect(mocks.post).toHaveBeenCalledWith('/auth/users/u2/sign-out');
	});

	it('shows the link once, with how it works, and copies it', async () => {
		await show([ADMIN, { ...GUEST, signed_in: 0 }]);
		mocks.post.mockResolvedValue({ token: 'tok123', expires_at: 0 });
		await press('Create invite link');
		await until(() => text().includes('/invite#tok123'));

		expect(text()).toContain(`${window.location.origin.toLowerCase()}/invite#tok123`);
		expect(text().replace(/\s+/g, ' ')).toContain('it works once and expires after a week');
		expect(text().replace(/\s+/g, ' ')).toContain('send it privately');
		expect(text().replace(/\s+/g, ' ')).toContain(
			"you haven't set a public address in privacy and security, so this link only works on your own network"
		);
		expect(mocks.post).toHaveBeenCalledWith('/auth/users/u2/invite');
	});
});

describe('a link made and not yet used', () => {
	it('says on the guest row that it is waiting and when it stops working, with Cancel', async () => {
		const ends = Math.floor(Date.now() / 1000) + 3 * 24 * 3600 + 60;
		await show([ADMIN, { ...GUEST, signed_in: 0, invite_ends_at: ends }]);

		expect(text()).toContain('an unused invite link stops working in 3 days');
		mocks.del.mockResolvedValue(undefined);
		const cancel = buttons().find(
			(each) => each.getAttribute('aria-label') === 'Cancel the invite link for sam'
		);
		expect(cancel, 'no Cancel on the row').toBeDefined();
		cancel?.click();
		await until(() => mocks.del.mock.calls.length > 0);
		expect(mocks.del).toHaveBeenCalledWith('/auth/users/u2/invite');
	});

	it('says nothing of a link where none is waiting', async () => {
		await show([ADMIN, { ...GUEST, signed_in: 0, invite_ends_at: null }]);

		expect(text()).not.toContain('unused invite link');
		expect(buttons().some((each) => each.textContent?.trim() === 'Cancel')).toBe(false);
	});
});

describe("where one guest's form opens", () => {
	/* Rename and Reset password open under the guest list, not below the rules for every guest,
	   where they would open out of sight. */
	it.each([
		['Rename', 'Rename sam'],
		['Reset password', 'New password for sam']
	])('opens %s between the guests and the rules for every guest', async (verb, heading) => {
		await show([ADMIN, GUEST]);
		await press(verb);
		await until(() => text().includes(heading.toLowerCase()));
		const form = [...host.querySelectorAll('h2, h3')].find((each) =>
			each.textContent?.includes(heading)
		);
		const guests = host.querySelector('[id="users.guests"]');
		const rules = host.querySelector('[id="users.guest_rules"]');
		expect(form && guests && rules).toBeTruthy();
		const after = (a: Node, b: Node) =>
			(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
		expect(after(guests!, form!)).toBe(true);
		expect(after(form!, rules!)).toBe(true);
	});
});

describe('what a guest can see', () => {
	it("opens that guest's own page from their row, titled with their name", async () => {
		const { drilldown } = await import('./drilldown.svelte');
		await show([ADMIN, GUEST]);
		await press('Show what this guest can see');
		expect(drilldown.title).toBe('What sam can see');
		expect(drilldown.door).toBe('Show what this guest can see');
		drilldown.close();
	});
});
