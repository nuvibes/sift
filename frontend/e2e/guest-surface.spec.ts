import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin, signInByForm } from './admin';
import { csrfOf, removePhotos, seedPhotos } from './seed';

/* A guest is never offered a control the server will refuse them, menus included. The walls
 * are filled by intercepting the lists: an empty wall offers nothing and would pass unchecked. */

/* One at a time: a test here turns an application setting on and off, and the others read it. */
test.describe.configure({ mode: 'default' });

const GUEST = `e2e-surface-${Date.now()}`;
const GUEST_PASSWORD = 'A-Guest-Passphrase-9';

const REACHABLE = [
	'/browse',
	'/collections',
	'/people',
	'/sites',
	'/tags',
	'/favorites',
	'/settings/profile'
];

/** Walls with a right-click menu on whatever they are made of. */
const WALLS = ['/collections', '/people', '/sites', '/tags'];

/* Labels only an admin's routes accept. Hide is not one: hiding is personal. Rename is, since
 * on a wall it renames what everybody shares. */
const FORBIDDEN = [
	/^Delete/i,
	/^Remove$/i,
	/^Rename/i,
	/^Edit\b/i,
	/^Share\b/i,
	/^Restrict\b/i,
	/^Add (guest|collection|tag|folder)/i,
	/^Create/i,
	/^Choose as the cover/i,
	/^Block$/i,
	/^Reset password/i
];

let made = false;

/** Make the guest once per run: a second create is refused and stops the setup. */
async function ensureGuest(page: Page): Promise<void> {
	// Signed in for every test, the guest made once: each test has a page of its own.
	await signInAsAdmin(page);
	if (made) return;
	await page.goto('/settings/users');
	if ((await page.getByText(GUEST).count()) === 0) {
		await page.getByLabel('Username').fill(GUEST);
		await page.getByLabel('First password', { exact: true }).fill(GUEST_PASSWORD);
		await page.getByLabel('First password again').fill(GUEST_PASSWORD);
		await page.getByRole('button', { name: 'Create guest' }).click();
	}
	await expect(page.getByText(GUEST)).toBeVisible();
	made = true;
}

async function fillTheWalls(page: Page): Promise<void> {
	const json = (body: unknown) => ({
		status: 200,
		contentType: 'application/json',
		body: JSON.stringify(body)
	});
	// One shape for four walls; each ignores the fields it does not read.
	const entity = (id: string, name: string) => ({
		id,
		name,
		cover_asset_id: null,
		favorite: false,
		rating: null,
		vault: false,
		asset_count: 3,
		item_count: 3,
		account_count: 1,
		alias_count: 0,
		// Without the count a site's card throws.
		people_count: 0,
		color: 'slate',
		kind: 'site'
	});

	// The real paged shape: the wrong shape reads as an empty wall, which passes unchecked.
	const paged = (row: ReturnType<typeof entity>) => ({
		items: [row],
		total: 1,
		limit: 50,
		offset: 0
	});

	for (const [path, body] of [
		['**/api/collections*', paged(entity('c1', 'A shared collection'))],
		['**/api/tags*', paged(entity('t1', 'a-shared-tag'))],
		['**/api/people*', paged(entity('p1', 'A Shared Person'))],
		['**/api/sites*', paged(entity('s1', 'A Shared Site'))]
	] as const) {
		await page.route(path, (route) =>
			route.request().method() === 'GET' ? route.fulfill(json(body)) : route.continue()
		);
	}
}

async function signInAsGuest(page: Page): Promise<void> {
	await page.goto('/login');
	await page.getByLabel('Username').fill(GUEST);
	await page.getByLabel('Password', { exact: true }).fill(GUEST_PASSWORD);
	await page.getByRole('button', { name: 'Sign in' }).click();
	await expect(page).toHaveURL(/\/browse/);
	await fillTheWalls(page);
}

/** Every label a person could press on this screen right now. */
async function pressableLabels(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const roles = 'button, a, [role="menuitem"], [role="button"]';
		return Array.from(document.querySelectorAll(roles))
			.filter((el) => (el as HTMLElement).offsetParent !== null || el.closest('[role="menu"]'))
			.map((el) => (el.textContent ?? '').trim() || (el.getAttribute('aria-label') ?? '').trim())
			.filter((text) => text.length > 0);
	});
}

/* Profile's Rename and Create PIN are the guest's own, accepted from a guest, and so is a
 * collection of their own; named by screen and label so a Rename anywhere else still counts. */
const THEIRS: Record<string, RegExp[]> = {
	'/settings/profile': [/^Rename$/i, /^(Create|Save) PIN$/i],
	'/collections': [/^Add Collection$/i]
};

function offending(labels: string[], where = ''): string[] {
	const allowed = THEIRS[where] ?? [];
	return labels.filter(
		(label) =>
			FORBIDDEN.some((rule) => rule.test(label)) && !allowed.some((rule) => rule.test(label))
	);
}

test('a guest is offered nothing the server would refuse them', async ({ page, browser }) => {
	await ensureGuest(page);

	const theirs = await browser.newContext();
	const guest = await theirs.newPage();
	try {
		await signInAsGuest(guest);

		for (const where of REACHABLE) {
			await guest.goto(where);
			await expect(guest.locator('h1').first()).toBeVisible();

			const found = offending(await pressableLabels(guest), where);
			expect(found, `${where} offers a guest: ${found.join(', ')}`).toEqual([]);
		}
	} finally {
		await theirs.close();
	}
});

test('a guest asks for nothing the server refuses them, on any screen', async ({
	page,
	browser
}) => {
	await ensureGuest(page);

	const theirs = await browser.newContext();
	const guest = await theirs.newPage();
	const said: string[] = [];
	guest.on('console', (message) => {
		if (message.type() === 'error') said.push(`console: ${message.text()}`);
	});
	guest.on('pageerror', (error) => said.push(`pageerror: ${error.message}`));
	guest.on('response', (response) => {
		if (response.status() >= 400) said.push(`${response.status()} ${response.url()}`);
	});
	try {
		await guest.goto('/login');
		await guest.getByLabel('Username').fill(GUEST);
		await guest.getByLabel('Password', { exact: true }).fill(GUEST_PASSWORD);
		await guest.getByRole('button', { name: 'Sign in' }).click();
		await expect(guest).toHaveURL(/\/browse/);
		// The sign-in page's own question about who is signed in is asked before anybody is.
		said.length = 0;

		// The Settings panes a guest has too, beside rows about the computer running Sift.
		for (const where of [...REACHABLE, '/settings/general', '/settings/privacy']) {
			await guest.goto(where);
			await expect(guest.locator('h1').first()).toBeVisible();
			// Long enough for a screen's first reads and anything that follows them.
			await guest.waitForTimeout(1500);
		}
		expect(said, said.join('\n')).toEqual([]);
	} finally {
		await theirs.close();
	}
});

test('and nothing appears in a right-click menu either', async ({ page, browser }) => {
	// Rename and Delete can hide a right-click away.
	await ensureGuest(page);

	const theirs = await browser.newContext();
	const guest = await theirs.newPage();
	try {
		await signInAsGuest(guest);

		for (const where of WALLS) {
			await guest.goto(where);
			await expect(guest.locator('h1').first()).toBeVisible();

			const card = guest.locator('.card, .chip, li .cover').first();
			await expect(card, `${where} should have a row to right-click`).toBeVisible();
			await card.click({ button: 'right' });

			const menu = guest.locator('[role="menu"]');
			await expect(menu, `${where} should open a menu`).toBeVisible();

			const found = offending(await pressableLabels(guest));
			expect(found, `${where} offers a guest, in a menu: ${found.join(', ')}`).toEqual([]);
			await guest.keyboard.press('Escape');
		}
	} finally {
		await theirs.close();
	}
});

// The other direction: an absence check passes on an empty screen, so Hide's presence is asserted.
test('a guest IS offered Hide, and can set the PIN that makes it work', async ({
	page,
	browser
}) => {
	await ensureGuest(page);
	// A guest's sign-in is the admin's to look after, its PIN included, until the admin lets go.
	const guestsMayChange = async (value: boolean) => {
		const answer = await page.request.put('/api/settings', {
			headers: { 'x-csrf-token': await csrfOf(page) },
			data: { values: { 'guests.can_change_sign_in': value } }
		});
		expect(answer.ok(), await answer.text()).toBeTruthy();
	};
	await guestsMayChange(true);

	const theirs = await browser.newContext();
	const guest = await theirs.newPage();
	try {
		await signInAsGuest(guest);

		for (const where of WALLS) {
			await guest.goto(where);
			await expect(guest.locator('h1').first()).toBeVisible();

			const card = guest.locator('.card, .chip, li .cover').first();
			await expect(card, `${where} should have a row to right-click`).toBeVisible();
			await card.click({ button: 'right' });
			await expect(guest.locator('[role="menu"]')).toBeVisible();

			// A menu label is the icon's glyph and then the word.
			const labels = (await pressableLabels(guest)).map((label) =>
				label.replace(/\s+/gu, ' ').trim()
			);
			expect(
				labels.some((label) => /(?:^|\s)(?:Hide|Unhide)$/i.test(label)),
				`${where} offers a guest no way to hide anything: ${labels.join(', ')}`
			).toBe(true);
			await guest.keyboard.press('Escape');
		}

		// The PIN, on Profile beside the password.
		await guest.goto('/settings/profile');
		await expect(guest.getByRole('heading', { name: 'PIN', exact: true })).toBeVisible();
		await expect(guest.getByLabel('Your password').first()).toBeVisible();
	} finally {
		await guestsMayChange(false);
		await theirs.close();
	}
});

/* The admin's places for where files go and who reaches Sift: none is drawn for a guest, on the
 * screens a guest can open, and a folder's menu offers no new place for it. */
test('a guest sees no rule, no new place, no way in from outside, no guest rules', async ({
	page,
	browser
}) => {
	await ensureGuest(page);

	const theirs = await browser.newContext();
	const guest = await theirs.newPage();
	try {
		await signInAsGuest(guest);

		for (const where of ['/settings/library', '/settings/privacy', '/settings/users']) {
			await guest.goto(where);
			await expect(guest.locator('h1').first()).toBeVisible();
			for (const words of [
				'Move finished files to another storage location',
				'Reaching Sift',
				'What guests can do'
			]) {
				await expect(guest.getByText(words), `${where} shows a guest ${words}`).toHaveCount(0);
			}
		}
		// The other direction: Privacy is a guest's screen, so the check above read a real one.
		await guest.goto('/settings/privacy');
		await expect(guest.getByRole('heading', { name: 'Auto-lock' })).toBeVisible();

		/* A folder inside a library folder, as a guest is shown one: its menu opens, and has no
		   Change location in it. */
		const json = (body: unknown) => ({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify(body)
		});
		await guest.route('**/api/library/roots', (route) =>
			route.fulfill(json({ roots: [{ id: 'r1', name: 'Media' }] }))
		);
		await guest.route('**/api/library/folders', (route) =>
			route.fulfill(
				json({
					folders: [
						{
							id: 'f1',
							name: 'Outer',
							path: '/m/Outer',
							rel_path: 'Outer',
							parent_id: null,
							root_id: 'r1'
						},
						{
							id: 'f2',
							name: 'Holiday',
							path: '/m/Outer/Holiday',
							rel_path: 'Outer/Holiday',
							parent_id: 'f1',
							root_id: 'r1'
						}
					]
				})
			)
		);
		await guest.goto('/browse');
		await guest.getByRole('button', { name: 'Folders' }).click();
		await guest.getByRole('button', { name: 'Outer', exact: true }).click();
		const holiday = guest.getByRole('button', { name: 'Holiday', exact: true });
		await expect(holiday).toBeVisible();
		await holiday.click({ button: 'right' });
		const menu = guest.getByRole('menu');
		await expect(menu).toBeVisible();
		await expect(menu.getByRole('menuitem').first()).toBeVisible();
		await expect(menu.getByRole('menuitem', { name: /Change location/ })).toHaveCount(0);
	} finally {
		await theirs.close();
	}
});

/* A guest's own collection: made from Add to on a file they are shown, ticked, on their own
 * Collections page, and told to nobody else; the admin sees it only on asking. */
test("a guest's own collection is theirs alone", async ({ page, browser }) => {
	test.setTimeout(180_000);
	const stem = `e2e-shelf-${Date.now()}`;
	const shelf = `${stem}-mine`;
	const owners = [`${stem}-a`, `${stem}-b`];
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	const seeded = await seedPhotos(page, stem, 1);
	const ids: string[] = [];
	const asAdmin = async (method: 'post' | 'put' | 'delete', url: string, data?: object) => {
		const answer = await page.request[method](url, {
			headers: { 'x-csrf-token': await csrfOf(page) },
			...(data ? { data } : {})
		});
		expect(answer.ok(), `${url}: ${await answer.text()}`).toBeTruthy();
		return answer;
	};
	try {
		for (const username of owners) {
			const made = await asAdmin('post', '/api/auth/users', {
				username,
				password: GUEST_PASSWORD
			});
			const id = String((await made.json()).id);
			ids.push(id);
			await asAdmin('put', '/api/sharing', {
				object_type: 'item',
				object_id: seeded.assetIds[0],
				subject_user_id: id,
				effect: 'share'
			});
		}

		const guestPage = async (username: string): Promise<Page> => {
			const context = await browser.newContext({ viewport: { width: 1400, height: 900 } });
			const guest = await context.newPage();
			await guest.goto('/login');
			await signInByForm(guest, username, GUEST_PASSWORD);
			await expect(guest).toHaveURL(/\/browse/);
			return guest;
		};
		const collectionFlyout = async (guest: Page) => {
			await guest.goto('/browse');
			await guest.locator('.tile').first().click({ button: 'right' });
			await guest.getByRole('menuitem', { name: 'Add to' }).hover();
			await guest.getByRole('menuitem', { name: 'Collection', exact: true }).hover();
			const narrow = guest.getByLabel('Filter the Collections list');
			await expect(narrow).toBeVisible();
			return narrow;
		};

		// The first guest makes it from the picker, and the file is ticked on it.
		const first = await guestPage(owners[0]);
		await (await collectionFlyout(first)).fill(shelf);
		await first.getByRole('menuitem', { name: `Create ${shelf}` }).click();
		await expect(first.getByRole('menu')).toHaveCount(0);
		await collectionFlyout(first);
		await expect(first.getByRole('menuitemcheckbox', { name: shelf })).toBeChecked();
		await first.keyboard.press('Escape');
		await first.goto('/collections');
		await expect(first.getByText(shelf)).toBeVisible();

		// And from the Collections page's own Add, with no picture offered: that is an admin's.
		await first.getByRole('button', { name: 'Add Collection' }).click();
		await expect(first).toHaveURL(/\/collections\/new/);
		await expect(first.getByText('Choose a picture')).toHaveCount(0);
		await first.getByLabel('Name').fill(`${stem}-added`);
		await first.locator('form').getByRole('button', { name: 'Save' }).click();
		await expect(first).toHaveURL(/\/collections\/(?!new)[^/]+$/);
		await first.context().close();

		// The second guest, shown the same file, sees nothing of it.
		const second = await guestPage(owners[1]);
		await second.goto('/collections');
		await expect(second.locator('h1').first()).toBeVisible();
		await expect(second.getByText(shelf)).toHaveCount(0);
		await collectionFlyout(second);
		await expect(second.getByText(shelf)).toHaveCount(0);
		await second.context().close();

		// The admin: not by default; on asking, with the guest's Username, to delete but not rename.
		await page.goto('/collections');
		await expect(page.locator('h1').first()).toBeVisible();
		await expect(page.getByText(shelf)).toHaveCount(0);
		await page.getByRole('button', { name: 'Filter', exact: true }).click();
		await page.getByText("Guests' Collections").first().click();
		await page.keyboard.press('Escape');
		const card = page.locator('.card').filter({ hasText: shelf });
		await expect(card).toBeVisible();
		await expect(card).toContainText(owners[0]);
		await card.click({ button: 'right' });
		const menu = page.getByRole('menu');
		await expect(menu.getByRole('menuitem', { name: /Delete/ })).toBeVisible();
		await expect(menu.getByRole('menuitem', { name: /Rename/ })).toHaveCount(0);
		await page.keyboard.press('Escape');
	} finally {
		for (const id of ids) await asAdmin('delete', `/api/auth/users/${id}`);
		await removePhotos(page, seeded);
	}
});
