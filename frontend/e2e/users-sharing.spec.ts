import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signIn, signInAsAdmin, tipsSeen } from './admin';
import { rewrite } from './routes';
import { agreed, settled } from './settled';
import {
	csrfOf,
	MEDIA,
	removePhotos,
	seedPhotos,
	watchFolder,
	writeInterfaceState,
	type SeededFolder
} from './seed';

/* A guest from creation to being shown something: the screens wired to each other.
 * Serial, one guest: each account costs a deliberately slow, capped password hash. */

test.describe.configure({ mode: 'serial' });

const GUEST_PASSWORD = 'A-Guest-Passphrase-9';

// Per run, not fixed: a fixed name would carry state from an earlier run.
const GUEST = `e2e-guest-${Date.now()}`;

const PHOTO = readFileSync(
	fileURLToPath(
		new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.jpg', import.meta.url)
	)
);

let made = false;

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

function guestRows(page: Page) {
	return page.getByRole('list', { name: 'Guests' }).getByRole('listitem');
}

async function openUsers(page: Page) {
	await page.goto('/settings/users');
	await expect(page.getByRole('heading', { name: 'User Management', level: 1 })).toBeVisible();
}

/** Add this file's one guest through the screen, the first time it is asked for. */
async function theGuest(page: Page) {
	await openUsers(page);
	if (!made) {
		await page.getByLabel('Username').fill(GUEST);
		await page.getByLabel('First password', { exact: true }).fill(GUEST_PASSWORD);
		await page.getByLabel('First password again').fill(GUEST_PASSWORD);
		await page.getByRole('button', { name: 'Create guest' }).click();
		made = true;
	}
	await expect(guestRows(page).filter({ hasText: GUEST })).toHaveCount(1);
}

async function csrf(page: Page): Promise<string> {
	const me = await page.request.get('/api/auth/me');
	return String((await me.json()).csrf_token);
}

async function aPerson(page: Page, name = `e2e-person-${Date.now()}`): Promise<string> {
	const created = await page.request.post('/api/people', {
		data: { name },
		headers: { 'x-csrf-token': await csrf(page) }
	});
	expect(created.ok(), 'could not create a person to share').toBeTruthy();
	return String((await created.json()).id);
}

/** Enough groups that the sharing list is longer than its box, at a desk's size and a phone's. */
async function aLongList(page: Page): Promise<void> {
	for (let one = 0; one < 5; one += 1) {
		const made = await page.request.post('/api/sharing/groups', {
			data: { name: `e2e row ${one} ${Date.now()}` },
			headers: { 'x-csrf-token': await csrf(page) }
		});
		expect(made.ok(), 'could not create a group to share with').toBeTruthy();
	}
}

/** Opens the Sharing panel from an entity page's Options menu. */
async function openSharing(page: Page): Promise<void> {
	await page.getByRole('button', { name: 'Options', exact: true }).click();
	await page.getByRole('menuitem', { name: 'Edit sharing' }).click();
}

test('Users is a settings section, and adding a guest puts them in the list', async ({ page }) => {
	await theGuest(page);

	await expect(guestRows(page).filter({ hasText: GUEST }).getByText('Can sign in')).toBeVisible();
});

test('the screen says a guest sees nothing until something is shared', async ({ page }) => {
	// Default-deny: adding an account grants access to nothing.
	await openUsers(page);

	await expect(page.getByText(/see nothing until you use Share/i)).toBeVisible();
});

test('blocking a guest changes what the row says, and can be lifted from the same row', async ({
	page
}) => {
	await theGuest(page);
	const row = guestRows(page).filter({ hasText: GUEST });

	await row.getByRole('button', { name: `More for ${GUEST}` }).click();
	await page.getByRole('menuitem', { name: 'Turn off sign-in' }).click();
	await expect(row.getByText('Sign-in turned off')).toBeVisible();

	// And back: a block that cannot be lifted from the same row is a trap.
	await row.getByRole('button', { name: `More for ${GUEST}` }).click();
	await page.getByRole('menuitem', { name: 'Turn on sign-in' }).click();
	await expect(row.getByText('Can sign in')).toBeVisible();
});

test('a guest joins a group from the menu on their row, and leaves it the same way', async ({
	page
}) => {
	await theGuest(page);
	const row = guestRows(page).filter({ hasText: GUEST });
	const name = `e2e group ${Date.now()}`;
	const group = page
		.getByRole('list', { name: 'Groups of guests' })
		.getByRole('listitem')
		.filter({ hasText: name });
	const sheet = page.getByRole('dialog', { name: `Add ${GUEST} to a group` });
	const choose = async () => {
		await row.getByRole('button', { name: `More for ${GUEST}` }).click();
		await page.getByRole('menuitem', { name: 'Add to group' }).click();
		await expect(sheet).toBeVisible();
	};

	// A name no group has creates the group with the guest in it.
	await choose();
	await sheet.getByRole('searchbox', { name: 'Type a group name' }).fill(name);
	await sheet.getByRole('button', { name: `Create "${name}"` }).click();
	await expect(sheet).toBeHidden();
	await expect(group).toContainText('1 guest');

	// Asked again, that group is ticked, and clearing the tick removes the guest from it.
	await choose();
	const choice = sheet.getByRole('listitem').filter({ hasText: name }).getByRole('button');
	await expect(choice).toHaveAttribute('aria-pressed', 'true');
	await choice.click();
	await sheet.getByRole('button', { name: 'Remove from group' }).click();
	await expect(sheet).toBeHidden();
	await expect(group).toContainText('0 guests');
});

test('the sharing panel stages a decision and writes it on Apply', async ({ page }) => {
	/* Nothing is written until Apply, and Shared and Restricted exclude each other: holding both
	 * would leave a share that does nothing until the restrict lifts. */
	await theGuest(page);
	const name = `e2e-person-${Date.now()}`;
	const person = await aPerson(page, name);

	await page.goto(`/people/${person}`);
	await openSharing(page);

	const panel = page.locator('.share-sheet');
	await expect(panel).toBeVisible();
	const row = panel.locator('li').filter({ hasText: GUEST });
	await expect(row.locator('.standing')).toHaveText('Not shared');

	await row.getByRole('button', { name: 'Share', exact: true }).click();
	await expect(row.locator('.standing')).toHaveText('Shared');
	await expect(panel.getByRole('button', { name: /^Apply \(1\)/ })).toBeVisible();

	await row.getByRole('button', { name: 'Restrict', exact: true }).click();
	await expect(row.locator('.standing')).toContainText('Restricted');

	await panel.getByRole('button', { name: /^Apply/ }).click();
	await expect(panel).toBeHidden();

	// And it is what the server now holds.
	await page.reload();
	await openSharing(page);
	await expect(panel.locator('li').filter({ hasText: GUEST }).locator('.standing')).toHaveText(
		'Restricted'
	);
});

test('the sharing panel sets groups and guests under headings of one weight', async ({ page }) => {
	await theGuest(page);
	const name = `e2e group ${Date.now()}`;
	const created = await page.request.post('/api/sharing/groups', {
		data: { name },
		headers: { 'x-csrf-token': await csrf(page) }
	});
	expect(created.ok(), 'could not create a group to share with').toBeTruthy();
	await page.goto(`/people/${await aPerson(page)}`);
	await openSharing(page);

	const panel = page.locator('.share-sheet');
	const groups = panel.getByRole('heading', { name: 'Groups', exact: true });
	const guests = panel.getByRole('heading', { name: 'Guests', exact: true });
	const drawn = (one: Locator) =>
		one.evaluate((node) => {
			const { fontSize, fontWeight, color } = getComputedStyle(node);
			return { size: parseFloat(fontSize), fontWeight, color };
		});
	await expect(panel.getByRole('list', { name: 'Groups' })).toContainText(name);
	await expect(panel.getByRole('list', { name: 'Guests' })).toContainText(GUEST);
	const heading = await drawn(groups);
	expect(await drawn(guests)).toEqual(heading);
	const row = await drawn(panel.locator('.row .name').first());
	expect(heading.size, 'a heading is larger than the names under it').toBeGreaterThan(row.size);
});

test('a sharing list that scrolls stops short of the note under it, and its bar of the buttons', async ({
	page
}) => {
	await theGuest(page);
	await aLongList(page);
	const person = await aPerson(page);
	const panel = page.locator('.share-sheet');

	/* A phone's rows scroll with the whole sheet, over its buttons, and its help is folded away. */
	for (const { list, under, answers, ...size } of [
		{
			width: 1524,
			height: 860,
			list: '.rows-box .scroll-root',
			under: '.rows-box ~ .note',
			answers: '.choices button'
		},
		{
			width: 393,
			height: 480,
			list: '.sheet-scroll .scroll-root',
			under: '.sheet-foot',
			answers: '.segments button'
		}
	]) {
		await page.setViewportSize(size);
		await page.goto(`/people/${person}`);
		await openSharing(page);
		await expect(panel.locator('.scroll-bar.vertical[data-state="visible"]')).toBeVisible();
		await settled(panel);
		const room = await panel.evaluate(
			(node, at) => {
				const box = (one: Element) => one.getBoundingClientRect();
				const rows = node.querySelector(at.list)!;
				const presses = [...rows.querySelectorAll(at.answers)];
				return {
					under: box(node.querySelector(at.under)!).top - box(rows).bottom,
					beside:
						box(rows.querySelector('.scroll-bar')!).left -
						Math.max(...presses.map((one) => box(one).right))
				};
			},
			{ list, under, answers }
		);
		expect(
			room.under,
			`the list runs into what is under it at ${size.width}`
		).toBeGreaterThanOrEqual(12);
		expect(room.beside, `the bar covers a button at ${size.width}`).toBeGreaterThanOrEqual(0);
	}
});

test('a selection run on past the end of a list leaves the list where it stands', async ({
	page
}) => {
	/* The scrollbar's grab area is wider than the bar and reaches past the list's box, so bringing
	 * the end of a selection into view used to move the box itself. */
	await theGuest(page);
	await aLongList(page);
	await page.goto(`/people/${await aPerson(page)}`);
	await openSharing(page);
	const panel = page.locator('.share-sheet');
	await settled(panel);
	const list = panel.locator('.rows-box .scroll-root');
	const view = list.locator('[data-scroll-area-viewport]');
	const from = (await view.boundingBox())!;

	await page.mouse.move(from.x + 60, from.y + 60);
	await page.mouse.wheel(0, 100_000);
	await expect
		.poll(() => view.evaluate((one) => one.scrollHeight - one.clientHeight - one.scrollTop))
		.toBeLessThanOrEqual(1);
	const name = (await panel.locator('.row .name').last().boundingBox())!;
	const note = (await panel.locator('.note').first().boundingBox())!;
	await page.mouse.move(name.x + 4, name.y + 6);
	await page.mouse.down();
	await page.mouse.move(note.x + 80, note.y + 8, { steps: 8 });
	await page.mouse.up();
	await page.keyboard.press('Shift+End');

	expect(await page.evaluate(() => String(getSelection()))).toContain('A guest set to Restricted');
	expect(await agreed(page, () => view.boundingBox())).toEqual(from);
});

test('and Cancel throws the staged decision away', async ({ page }) => {
	await theGuest(page);
	const name = `e2e-person-${Date.now()}`;
	const person = await aPerson(page, name);

	await page.goto(`/people/${person}`);
	await openSharing(page);

	const panel = page.locator('.share-sheet');
	const row = panel.locator('li').filter({ hasText: GUEST });
	await row.getByRole('button', { name: 'Share', exact: true }).click();
	await panel.getByRole('button', { name: 'Cancel' }).click();
	await expect(panel).toBeHidden();

	await openSharing(page);
	await expect(panel.locator('li').filter({ hasText: GUEST }).locator('.standing')).toHaveText(
		'Not shared'
	);
});

test('the account is a settings section, and signing out is on the page it goes to', async ({
	page
}) => {
	// Profile is a Settings section, reached through the rail; Sign out is on that page.
	await page.goto('/browse');

	await expect(page.locator('.session-trigger')).toHaveCount(0);

	await page.getByRole('link', { name: 'Settings' }).click();
	await page.getByRole('button', { name: 'Profile' }).click();
	await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
	await expect(page.getByText('e2e-admin', { exact: true })).toBeVisible();
});

test('Ctrl+H shuts the vault from wherever somebody is standing, and says so', async ({ page }) => {
	/* Ctrl+H hides; Ctrl+L locks Sift. Watched as the request, since the Hidden control reads the
	 * same while shut. */
	const locks: string[] = [];
	page.on('request', (request) => {
		if (request.method() === 'POST' && request.url().includes('/api/vault/lock')) {
			locks.push(request.url());
		}
	});

	await page.goto('/browse');
	// Either name: the control says what pressing it does.
	await expect(page.getByRole('button', { name: /^(Lock|Unlock) Hidden$/ })).toBeVisible();
	const before = locks.length;

	await page.keyboard.press('Control+h');

	await expect.poll(() => locks.length).toBeGreaterThan(before);
	await expect(page.getByText(/Hidden (is|was already) locked/)).toBeVisible();
});

test('and Ctrl+L locks Sift itself, which is the bigger of the two', async ({ page }) => {
	// Locking keeps the session and asks for the password again.
	await page.goto('/browse');
	await expect(page.getByRole('heading', { name: 'Browse' })).toBeVisible();

	await page.keyboard.press('Control+l');

	await expect(page).toHaveURL(/\/locked/);
	await expect(page.getByLabel('Password', { exact: true })).toBeVisible();
});

test('a guest is shown no Add menu, and Playback is theirs to set', async ({ page, browser }) => {
	// A guest gets no Add, whose every route refuses them, but does get Playback.
	await theGuest(page);

	const theirs = await browser.newContext();
	const guestPage = await theirs.newPage();
	try {
		await guestPage.goto('/login');
		await guestPage.getByLabel('Username').fill(GUEST);
		await guestPage.getByLabel('Password', { exact: true }).fill(GUEST_PASSWORD);
		await guestPage.getByRole('button', { name: 'Sign in' }).click();
		await expect(guestPage).toHaveURL(/\/browse/);

		// Exact: `/^Add/` also matches the "Added this week" preset.
		await expect(guestPage.getByRole('button', { name: 'Add', exact: true })).toHaveCount(0);

		await guestPage.goto('/settings/playback');
		await expect(guestPage.getByText('Remember where you left off')).toBeVisible();
		await expect(guestPage.getByText('Largest size for converted videos')).toHaveCount(0);
	} finally {
		await theirs.close();
	}
});

test('a mark on an entity wall opens the sharing panel it says it will', async ({ page }) => {
	// Every mark is a button that opens the sharing panel; a person's card stands for all four.
	await theGuest(page);
	const name = `e2e-person-${Date.now()}`;
	const person = await aPerson(page, name);

	await page.goto(`/people/${person}`);
	await openSharing(page);
	const panel = page.locator('.share-sheet');
	await panel
		.locator('li')
		.filter({ hasText: GUEST })
		.getByRole('button', { name: 'Share', exact: true })
		.click();
	await panel.getByRole('button', { name: /^Apply/ }).click();
	await expect(panel).toBeHidden();

	// Narrowed to this person: the wall is paged and ordered by use.
	await page.goto('/people');
	await page.getByRole('searchbox', { name: 'Search people' }).fill(name);
	const card = page.locator('.card').filter({ hasText: name }).first();
	const mark = card.getByRole('button', { name: /Open sharing/ });
	await expect(mark, 'the wall draws no mark for a person who has just been shared').toHaveCount(1);

	await mark.click();

	await expect(panel, 'the mark says click to see the sharing menu and does nothing').toBeVisible();
	await expect(panel.locator('.consequence')).toContainText(name);
});

// FAULT: ShareDialog clears its choices whenever the page behind it reads its record again.
test.fixme('a sharing choice not yet applied outlives a change made elsewhere', async ({
	page
}) => {
	await theGuest(page);
	const person = await aPerson(page);
	await page.goto(`/people/${person}`);
	await openSharing(page);
	const panel = page.locator('.share-sheet');
	await panel
		.locator('li')
		.filter({ hasText: GUEST })
		.getByRole('button', { name: 'Share', exact: true })
		.click();
	const apply = panel.getByRole('button', { name: /^Apply/ });
	await expect(apply).toHaveText('Apply (1)');

	// Another person made anywhere has this page read its own again, under the open panel.
	const again = page.waitForResponse(
		(answer) =>
			new URL(answer.url()).pathname === `/api/people/${person}` &&
			answer.request().method() === 'GET'
	);
	await aPerson(page, `e2e-elsewhere-${Date.now()}`);
	await (await again).finished();
	await agreed(page, () => apply.innerText());
	await expect(apply).toHaveText('Apply (1)');
});

for (const size of [
	{ width: 2286, height: 1200 },
	{ width: 420, height: 900 }
]) {
	test(`a Site shared through its network says so, and each source opens, at ${size.width}`, async ({
		page
	}) => {
		await theGuest(page);
		await page.setViewportSize(size);
		const headers = { 'x-csrf-token': await csrf(page) };
		const post = async (path: string, data: object) => {
			const answer = await page.request.post(path, { data, headers });
			expect(answer.ok(), await answer.text()).toBeTruthy();
			return answer.json();
		};
		const network = `e2e network ${size.width} ${Date.now()}`;
		const over = await post('/api/sites', { name: network });
		const under = await post('/api/sites', { name: `${network} label`, parent: network });
		const users: { id: string; username: string }[] = await (
			await page.request.get('/api/auth/users')
		).json();
		const subject = users.find((one) => one.username === GUEST)!.id;
		const shared = await page.request.put('/api/sharing', {
			data: { object_type: 'site', object_id: over.id, subject_user_id: subject, effect: 'share' },
			headers
		});
		expect(shared.ok(), await shared.text()).toBeTruthy();

		const seeded = await seedPhotos(page, `sharing-${size.width}-${Date.now()}`, 1);
		const tree = await page.request.get(`/api/library/folders?root=${seeded.rootId}`);
		const folder = (await tree.json()).folders[0];
		await page.route('**/api/sharing/sources*', (route) =>
			rewrite<object[]>(route, (sources) => {
				sources.push({
					...sources[0],
					source_type: 'folder',
					source_id: folder.id,
					source_name: folder.name
				});
			})
		);

		await page.goto(`/sites/${under.id}`);
		await openSharing(page);
		const panel = page.locator('.share-sheet');
		const row = panel.locator('li').filter({ hasText: GUEST });
		await expect(row).toContainText('Shared');
		await expect(row).not.toContainText('Has no effect');
		await expect(row.getByRole('link', { name: network })).toBeVisible();

		await row.getByRole('link', { name: folder.name, exact: true }).click();
		await expect(panel).toBeHidden();
		await expect(page).toHaveURL(new RegExp(`/browse\\?folders=${folder.id}`));
		await removePhotos(page, seeded);
	});
}

test('and both shortcuts mean the same two sizes of thing to a guest', async ({
	page,
	browser
}) => {
	// A guest has their own Hidden and can shut it, and lock Sift, by key.
	await theGuest(page);

	const guest = await browser.newContext();
	const asGuest = await guest.newPage();
	try {
		await asGuest.goto('/login');
		await asGuest.getByLabel('Username').fill(GUEST);
		await asGuest.getByLabel('Password', { exact: true }).fill(GUEST_PASSWORD);
		await asGuest.getByRole('button', { name: 'Sign in' }).click();
		await expect(asGuest).toHaveURL(/\/browse/);

		const locks: string[] = [];
		asGuest.on('request', (request) => {
			if (request.method() === 'POST' && request.url().includes('/api/vault/lock')) {
				locks.push(request.url());
			}
		});

		await asGuest.keyboard.press('Control+h');
		await expect.poll(() => locks.length).toBeGreaterThan(0);
		await expect(asGuest.getByText(/Hidden (is|was already) locked/)).toBeVisible();
		await expect(asGuest).toHaveURL(/\/browse/);

		await asGuest.keyboard.press('Control+l');
		await expect(asGuest).toHaveURL(/\/login|\/locked|\/$/);
	} finally {
		await guest.close();
	}
});

for (const width of [2286, 420]) {
	test(`folders shared together reach a guest as one message that opens to each at ${width}`, async ({
		page,
		browser
	}) => {
		const stamp = Date.now();
		const directory = join(MEDIA, `together-${width}-${stamp}`);
		const names = ['Dunes', 'Harbor', 'Orchard'];
		for (const name of names) {
			mkdirSync(join(directory, name), { recursive: true });
			writeFileSync(
				join(directory, name, 'photo.jpg'),
				Buffer.concat([PHOTO, Buffer.from(`${name}-${width}-${stamp}`)])
			);
		}
		const headers = { 'x-csrf-token': await csrfOf(page) };
		const username = `e2e-together-${width}-${stamp}`;
		const password = 'A-Guest-Passphrase-9';
		const guests = await browser.newContext({ viewport: { width, height: 1000 } });
		let seeded: SeededFolder | undefined;
		let guestId: string | undefined;
		try {
			seeded = await watchFolder(page, directory, 0);
			let folders: { id: string; name: string }[] = [];
			await expect
				.poll(
					async () => {
						const tree = await page.request.get(`/api/library/folders?root=${seeded!.rootId}`);
						folders = ((await tree.json()).folders as typeof folders).filter((one) =>
							names.includes(one.name)
						);
						return folders.length;
					},
					{ timeout: 60_000 }
				)
				.toBe(3);
			const made = await page.request.post('/api/auth/users', {
				data: { username, password },
				headers
			});
			expect(made.ok(), await made.text()).toBeTruthy();
			guestId = String((await made.json()).id);
			for (const folder of folders) {
				const shared = await page.request.put('/api/sharing', {
					data: {
						object_type: 'folder',
						object_id: folder.id,
						subject_user_id: guestId,
						effect: 'share'
					},
					headers
				});
				expect(shared.ok(), await shared.text()).toBeTruthy();
			}

			const guest = await guests.newPage();
			expect((await signIn(guest.request, username, password)).ok()).toBeTruthy();
			await writeInterfaceState(guest, await tipsSeen(page));
			await guest.goto(width < 768 ? '/more' : '/browse');
			// One unread message, whatever the number of folders.
			await guest.getByRole('button', { name: 'Messages, 1 unread' }).click();
			const message = guest.locator('li.message');
			await expect(message).toHaveCount(1);
			await expect(message.locator('.sentence')).toHaveText('You were given access to 3 folders');
			await message.getByText('Show each', { exact: true }).click();
			const each = message.locator('.each li');
			await expect(each).toHaveCount(3);
			expect((await each.allTextContents()).map((one) => one.trim()).sort()).toEqual(names);
			await expect(guest.getByRole('button', { name: 'Messages, 1 unread' })).toHaveCount(0);
			await each.getByRole('link', { name: 'Harbor' }).click();
			await expect(guest).toHaveURL(/\/browse\?in=/);
		} finally {
			await guests.close();
			if (guestId !== undefined)
				await page.request.delete(`/api/auth/users/${guestId}`, { headers });
			if (seeded) await removePhotos(page, seeded);
		}
	});
}
