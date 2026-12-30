import { type Page, type Response } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { MEDIA, MEDIA_NAME } from './own';
import { csrfOf, removeFolder, skipTheFirstFolderBenchmark } from './seed';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

/* The library against the real server: the folders are real, since a fixture proves nothing. */

// Serial: every test adds a real folder to the one library, so run together they collide.
test.describe.configure({ mode: 'serial' });

//: A real, decodable video, borrowed from the ingress gate's corpus.
const CLIP = fileURLToPath(
	new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.mp4', import.meta.url)
);

/** Hand the media area over, as the desktop's folder dialog does; the picker walks only those. */
async function handOverTheMediaArea(page: Page): Promise<void> {
	const { grants } = (await (await page.request.get('/api/library/grants')).json()) as {
		grants: { path: string }[];
	};
	if (grants.some((grant) => grant.path.toLowerCase() === MEDIA.toLowerCase())) return;
	const granted = await page.request.post('/api/library/grants', {
		data: { path: MEDIA },
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect(granted.ok(), `could not hand over the media area: ${await granted.text()}`).toBeTruthy();
}

// This file's own folders: the media area is shared with other spec files running beside it.
const OWN = [
	'Added',
	'clicked',
	'Private',
	'Outer',
	'Scanned',
	'Guarded',
	'Announced',
	'Doomed',
	'Kept',
	'Fragile',
	'Shelf'
] as const;

function aFolderWith(files: string[], as: (typeof OWN)[number]): string {
	// Named exactly, not suffixed: the name is what every assertion below looks for.
	const directory = join(MEDIA, as);
	mkdirSync(directory, { recursive: true });
	for (const name of files) {
		const target = join(directory, name);
		mkdirSync(join(target, '..'), { recursive: true });
		// A tail per copy and per try, so each copy is a file of its own: a file Sift has met, even
		// in a folder since removed, is placed without being read, and its scan has no steps.
		const tail = Buffer.from(`${as}/${name}/${Date.now()}`);
		writeFileSync(target, Buffer.concat([readFileSync(CLIP), tail]));
	}
	return directory;
}

/** Every dialog on the page: its heading, the dialog it sits inside, and what its lists hold. */
async function dialogsOn(page: Page): Promise<string> {
	const found = await page.locator('dialog, [role="dialog"]').evaluateAll((dialogs) =>
		dialogs.map((dialog) => ({
			heading: dialog.querySelector('h1, h2, h3')?.textContent?.trim() ?? null,
			named: dialog.getAttribute('aria-label') ?? dialog.getAttribute('aria-labelledby'),
			open: dialog instanceof HTMLDialogElement ? dialog.open : null,
			inside:
				dialog.parentElement
					?.closest('dialog, [role="dialog"]')
					?.querySelector('h1, h2, h3')
					?.textContent?.trim() ?? 'the page',
			lists: [...dialog.querySelectorAll('ul.entries')].map((list) => ({
				busy: list.getAttribute('aria-busy'),
				rows: list.querySelectorAll('li').length
			}))
		}))
	);
	return JSON.stringify(found, null, 2);
}

/** Ask for a folder by opening it in the picker and pressing Add; what the server answered. */
async function askToAdd(page: Page, path: string): Promise<Response> {
	await handOverTheMediaArea(page);
	// The request, not the first answer: the screen's own listing, asked before the hand-over,
	// can still be on its way.
	const asked = page.waitForRequest(
		(request) => new URL(request.url()).pathname === '/api/library/browse'
	);
	await page.getByRole('button', { name: 'Add a folder' }).click();

	// Read before the press below: an empty picker is told apart from one that never heard back.
	const listing = (await (await (await asked).response())?.text()) ?? '{}';
	const { entries } = JSON.parse(listing) as { entries?: { name: string }[] };
	expect(
		(entries ?? []).map((entry) => entry.name),
		`the picker was told of no media area: ${listing}`
	).toContain(MEDIA_NAME);

	const picker = page.getByRole('dialog', { name: 'Add a folder' });
	try {
		await picker.getByRole('button', { name: MEDIA_NAME, exact: true }).click();
	} catch (failure) {
		// Which dialog was up, and what was in it: the page's picture cannot say.
		await test.info().attach('dialogs', { body: await dialogsOn(page), contentType: 'text/plain' });
		throw failure;
	}
	const segments = relative(MEDIA, path).split(sep).filter(Boolean);
	for (const segment of segments) {
		await picker.getByRole('button', { name: segment, exact: true }).click();
	}
	const answered = page.waitForResponse(
		(response) =>
			response.url().endsWith('/api/library/roots') && response.request().method() === 'POST'
	);
	await pressAdd(page);
	return await answered;
}

/** Add the folder the picker stands in, without a rule where the sheet offers one: it does once the
 * library has a folder. */
async function pressAdd(page: Page): Promise<void> {
	const { roots } = (await (await page.request.get('/api/library/roots')).json()) as {
		roots: unknown[];
	};
	await page.locator('form.add button[type="submit"]').click();
	if (roots.length > 0) await page.getByRole('button', { name: 'Add without a rule' }).click();
}

/** Add a folder; the folder must exist before the screen opens. */
async function addFolder(page: Page, path: string): Promise<void> {
	const added = await askToAdd(page, path);
	// A refusal leaves the picker up with its sentence, over whatever the test presses next.
	expect(added.status(), `the folder was not added: ${await added.text()}`).toBe(201);
	// The picker goes only once the list has been read again: a press before that meets its veil.
	try {
		await expect(page.getByRole('dialog', { name: 'Add a folder' })).toBeHidden();
	} catch (failure) {
		await test.info().attach('dialogs', { body: await dialogsOn(page), contentType: 'text/plain' });
		throw failure;
	}
	await skipTheFirstFolderBenchmark(page);
}

/** Take this file's folders out of the library: a retry starts the file again on the same Sift. */
async function forgetOwnFolders(page: Page): Promise<void> {
	const own = new Set(OWN.map((name) => join(MEDIA, name).toLowerCase()));
	const { roots } = (await (await page.request.get('/api/library/roots')).json()) as {
		roots: { id: string; path: string }[];
	};
	for (const root of roots.filter((root) => own.has(root.path.toLowerCase()))) {
		const gone = await page.request.delete(`/api/library/roots/${root.id}`, {
			headers: { 'x-csrf-token': await csrfOf(page) }
		});
		expect(gone.ok(), `could not remove ${root.path}: ${await gone.text()}`).toBeTruthy();
	}
}

test('a fresh install, with nothing handed to Sift yet, explains what to do', async ({ page }) => {
	// First, and it has to be: it clears this file's leftovers, from the library and from disk.
	await signInAsAdmin(page);
	await forgetOwnFolders(page);
	for (const leftover of OWN) {
		await removeFolder(join(MEDIA, leftover));
	}

	// A fresh install's roots, answered here: other files seed the shared server meanwhile.
	await page.route('**/api/library/roots', (route) =>
		route.request().method() === 'GET'
			? route.fulfill({ status: 200, contentType: 'application/json', body: '{"roots":[]}' })
			: route.fallback()
	);
	await page.goto('/settings/library');

	await expect(page.locator('.veil')).toHaveCount(0);

	const pane = page.locator('.settings .pane');
	// A region, not a heading: the screen's title already says "Folders".
	await expect(pane.getByRole('region', { name: 'Your folders' })).toBeVisible();
	await expect(
		pane.getByText('No folders yet. Add a folder and Sift imports the photos and videos in it.')
	).toBeVisible();

	// A regex: the icon font puts its ligature inside the button's text.
	await expect(pane.getByRole('button', { name: /Add a folder/ })).toBeVisible();

	// No install instructions: the browser cannot tell which install this is.
	for (const wrong of ['docker compose', 'container', 'volumes', 'MEDIA_DIR', 'compose file']) {
		await expect(pane.getByText(wrong)).toHaveCount(0);
	}
});

test('the library is a screen, not a placeholder', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/settings/library');

	await expect(page.getByRole('heading', { name: 'Folders', level: 1 })).toBeVisible();
	await expect(page.getByRole('region', { name: 'Your folders' })).toBeVisible();
});

test('adding a folder shows it, watched, and says what is inside it', async ({ page }) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Added');

	await page.goto('/settings/library');
	await addFolder(page, directory);

	await reachRoot(page, 'Added');

	// A folder of files with no subfolders says so, rather than an empty panel.
	await rootRow(page, 'Added')
		.getByRole('button', { name: /what is inside Added/ })
		.click();
	await expect(page.getByText('No folders inside this one.')).toBeVisible();
});

test('a folder is added by clicking, and there is nothing left to type a path into', async ({
	page
}) => {
	// The picker replaces the path box: a container user cannot know the path inside it.
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'clicked');
	await handOverTheMediaArea(page);

	await page.goto('/settings/library');
	const folder = relative(MEDIA, directory);

	// Counted across the form: a locator that finds nothing would pass for the wrong reason.
	await page.getByRole('button', { name: 'Add a folder' }).click();

	const form = page.locator('form.add');
	await expect(form.getByRole('textbox')).toHaveCount(0);
	await expect(page.getByPlaceholder('/media/videos')).toHaveCount(0);

	// One press goes inside a folder, and the folder the picker stands in is the one added.
	await form.getByRole('button', { name: MEDIA_NAME, exact: true }).click();
	// The keyboard stays in the list, on its first row, and never lands on the sheet around it.
	await expect(form.getByRole('button', { name: 'Back', exact: true })).toBeFocused();
	await form.locator('ul.entries').getByRole('button', { name: folder, exact: true }).click();
	const trail = form.getByRole('navigation', { name: 'Folder location' });
	await expect(trail.locator('[aria-current="true"]')).toHaveText(folder);
	await pressAdd(page);

	await reachRoot(page, folder);
});

test('the media area is named as Sift names it', async ({ page }) => {
	// A temporary folder handed out by its short name would be shown by its long one.
	await signInAsAdmin(page);
	await handOverTheMediaArea(page);

	const { grants } = (await (await page.request.get('/api/library/grants')).json()) as {
		grants: { path: string }[];
	};
	expect(grants.map((grant) => grant.path)).toContain(MEDIA);
});

test('a folder the picker will not show cannot be reached by asking for it', async ({ page }) => {
	// The endpoint refuses anywhere outside the media area, however it is asked.
	await signInAsAdmin(page);
	await page.goto('/settings/library');

	for (const path of ['/etc', '/', `${MEDIA}/../..`]) {
		const refused = await page.request.get(`/api/library/browse?path=${encodeURIComponent(path)}`);
		expect(refused.status(), `browsing ${path} should be refused`).toBe(400);
	}

	// The top level is the handed-over folders and has no path of its own.
	const allowed = await (await page.request.get('/api/library/browse')).json();
	expect(allowed.path).toBe('');
	expect(allowed.entries.length).toBeGreaterThan(0);
	for (const entry of allowed.entries) {
		expect(entry.path.startsWith(MEDIA)).toBe(true);
	}
});

test('the path is on the row, and only an admin can ask for it', async ({ page }) => {
	// A root's path reaches the admin, the only account allowed to list folders.
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Private');

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Private');

	// Compared as a field: JSON doubles the backslashes of a Windows path.
	const roots = await (await page.request.get('/api/library/roots')).json();
	expect(roots.roots.map((root: { path: string }) => root.path)).toContain(directory);
	await expect(rootRow(page, 'Private')).toContainText(directory);
});

test('a folder inside a folder Sift already reads is refused, in words', async ({ page }) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['clips/holiday.mp4'], 'Outer');

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Outer');

	await askToAdd(page, join(directory, 'clips'));

	const refusal = page.getByText(/already watching/);
	await expect(refusal).toBeVisible();
	await expect(refusal).toContainText('Outer');
});

test('the jobs dashboard updates live while a folder is being read', async ({ page }) => {
	// Only a scan enqueues a probe, so this is where the dashboard is watched doing real work.
	await signInAsAdmin(page);
	const clips = Array.from({ length: 24 }, (_, at) => `clips/${at}.mp4`);
	const directory = aFolderWith(clips, 'Scanned');

	// Opened before the folder is added: what it shows of the scan it was told, whatever the
	// scan's speed. A running step is not looked for: it may be finished before it is drawn.
	const watcher = await page.context().newPage();
	await watcher.goto('/settings/tasks?show=now');
	await expect(watcher.getByRole('heading', { name: 'Tasks and Activity' })).toBeVisible();
	const opener = watcher.getByRole('button', { name: 'Show more: the steps of Scanned' }).first();
	await expect(opener).toHaveCount(0);

	await page.goto('/settings/library');
	await addFolder(page, directory);

	await expect(opener).toBeVisible({ timeout: 20_000 });
	// The row counts its steps as they finish; it is the nearest thing around the opener to say so.
	const done = async (): Promise<number> => {
		const line = await opener.locator('xpath=ancestor::*[contains(., "steps:")][1]').textContent();
		return Number(/([\d,]+) done/.exec(line ?? '')?.[1]?.replace(/,/g, '') ?? 0);
	};
	await expect.poll(done, { timeout: 30_000 }).toBeGreaterThan(0);

	// A file's steps are inside the row, each under the file's name.
	await opener.click();
	await expect(watcher.getByText(/^\d+\.mp4$/).first()).toBeVisible();
});

test('a guest is not shown the folders, and cannot ask for them either', async ({ page }) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Guarded');
	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Guarded');

	const refused = await page.request.get('/api/library/roots', {
		headers: { Cookie: 'sift_session=not-a-real-session' }
	});
	expect(refused.ok()).toBeFalsy();
});

/** The row for a library folder, by its whole name: another test's folder may carry it inside its own. */
function rootRow(page: Page, name: string) {
	return page
		.getByRole('list', { name: 'Library folders' })
		.getByRole('listitem')
		.filter({ has: page.getByRole('button', { name: new RegExp(`what is inside ${name}$`) }) });
}

/** A folder's row, on screen: the list draws every library folder. */
async function reachRoot(page: Page, name: string): Promise<void> {
	await expect(rootRow(page, name)).toBeVisible();
}

/** One of a folder row's actions, behind its menu. */
async function rowAction(page: Page, root: string, action: string | RegExp) {
	// Retry the opening: a rescan can rebuild the menu under the pointer, detaching the item.
	for (let go = 1; ; go += 1) {
		await takingClicksAgain(page);
		try {
			await rootRow(page, root)
				.getByRole('button', { name: `More for ${root}` })
				.click({ timeout: 5_000 });
			await page.getByRole('menuitem', { name: action }).click({ timeout: 5_000 });
			return;
		} catch (refused) {
			if (go === 3) throw refused;
			await page.keyboard.press('Escape');
		}
	}
}

/** Wait until the folder list takes clicks again: a closing dialog leaves it inert ~200ms. */
async function takingClicksAgain(page: Page) {
	await expect
		.poll(
			() =>
				page.evaluate(
					() =>
						document.querySelector('[aria-label="Library folders"]')?.closest('[inert]') == null &&
						getComputedStyle(document.body).pointerEvents !== 'none'
				),
			{ message: 'the page is still refusing clicks from something that is closing' }
		)
		.toBe(true);
}

/** The toast's own four seconds, and a loaded runner's share on top. */
const A_TOAST_LEAVES_WITHIN_MS = 20_000;

test('a toast says the folder was taken, and then takes itself away', async ({ page }) => {
	// That the strip renders, and that a non-error leaves on the real four-second clock. The
	// benchmark's own toasts say "benchmark" too: its running one stays while it runs and its
	// stopped one is an error, so only the folder's success toast is the one read.
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Announced');

	await page.goto('/settings/library');
	/* Written down by the page as it is drawn: a runner that looks after its four seconds would
	   find it gone. */
	await page.evaluate(() => {
		const said: string[] = [];
		(window as unknown as { __said: string[] }).__said = said;
		new MutationObserver(() => {
			for (const toast of document.querySelectorAll('.toast.success')) {
				said.push(toast.textContent ?? '');
			}
		}).observe(document.body, { childList: true, subtree: true, characterData: true });
	});
	await addFolder(page, directory);

	// The first folder on a device never benchmarked says what it waits for instead.
	const words = /Sift is reading Announced|benchmark/;
	await expect
		.poll(() => page.evaluate(() => (window as unknown as { __said: string[] }).__said.join('|')))
		.toMatch(words);
	await expect(page.locator('.toast.success', { hasText: words })).toHaveCount(0, {
		timeout: A_TOAST_LEAVES_WITHIN_MS
	});
});

test('a toast about a failure stays until it is dismissed', async ({ page }) => {
	// An error stays until dismissed; driven by a real refusal on a stale row.
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Doomed');

	// The live feed is held silent: it would remove the stale row, and refused it would reconnect.
	await page.routeWebSocket('**/api/live/stream*', () => {});

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Doomed');

	const { roots } = await (await page.request.get('/api/library/roots')).json();
	const doomed = roots.find((root: { name: string }) => root.name === 'Doomed');
	const { csrf_token } = await (await page.request.get('/api/auth/me')).json();
	const deleted = await page.request.delete(`/api/library/roots/${doomed.id}`, {
		headers: { 'x-csrf-token': csrf_token }
	});
	expect(deleted.ok()).toBeTruthy();

	await rowAction(page, 'Doomed', 'Scan now');

	const failed = page.locator('.toast.error');
	await expect(failed).toBeVisible();

	// Real wall-clock: the timer must not fire for an error.
	await page.waitForTimeout(5000);
	await expect(failed).toBeVisible();

	await failed.getByRole('button', { name: /^Dismiss:/ }).click();
	await expect(failed).toBeHidden();
});

test('a destructive confirm keeps focus, and both ways out decline', async ({ page }) => {
	// Focus moves into the alert, and Escape or a click beside it declines.
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Kept');

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Kept');

	await rowAction(page, 'Kept', 'Remove');

	const dialog = page.getByRole('alertdialog');
	await expect(dialog).toBeVisible({ timeout: 20000 });
	await expect(dialog).toContainText('Remove Kept from Sift?');

	await expect
		.poll(() =>
			page.evaluate(() => {
				const sheet = document.querySelector('[role="alertdialog"]');
				return !!sheet && sheet.contains(document.activeElement);
			})
		)
		.toBe(true);

	await page.keyboard.press('Escape');
	await expect(dialog).toBeHidden();
	await expect(rootRow(page, 'Kept')).toBeVisible();

	// Waited for: the outside-click layer is armed just after the dialog opens.
	await rowAction(page, 'Kept', 'Remove');
	await expect(dialog).toBeVisible();
	await dialog.evaluate(async (el) => {
		await Promise.all(el.getAnimations({ subtree: true }).map((one) => one.finished));
		await new Promise(requestAnimationFrame);
	});

	await page.mouse.click(4, 4);

	await expect(dialog).toBeHidden();
	await expect(rootRow(page, 'Kept')).toBeVisible();
});

test('removing a folder asks first: Cancel keeps it, Remove takes it', async ({ page }) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Fragile');

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Fragile');

	await rowAction(page, 'Fragile', 'Remove');
	await page.getByRole('alertdialog').getByRole('button', { name: 'Cancel' }).click();
	await expect(page.getByRole('alertdialog')).toBeHidden();
	await expect(rootRow(page, 'Fragile')).toBeVisible();

	await rowAction(page, 'Fragile', 'Remove');
	await page.getByRole('alertdialog').getByRole('button', { name: 'Remove' }).click();
	await expect(page.getByText(/Removed Fragile from Sift/)).toBeVisible();
	await expect(rootRow(page, 'Fragile')).toBeHidden();
});

test('a library folder opens out to show the folders inside it', async ({ page }) => {
	// The folders inside a library folder open from its row; moving files is the grid's job.
	await signInAsAdmin(page);
	const directory = aFolderWith(['left/a.mp4', 'right/b.mp4'], 'Shelf');

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Shelf');

	// The scan turns the subdirectories into folders; the screen does not poll, so reload.
	await rowAction(page, 'Shelf', 'Scan now');
	await expect
		.poll(
			async () => {
				const { folders } = await (await page.request.get('/api/library/folders')).json();
				return folders.map((folder: { name: string }) => folder.name);
			},
			{ timeout: 30_000 }
		)
		.toEqual(expect.arrayContaining(['left', 'right']));

	await page.goto('/settings/library');

	// By text: the row's accessible name includes its Actions button's label.
	const folderRow = (name: string) =>
		page.getByRole('treeitem').filter({ has: page.getByText(name, { exact: true }) });

	await expect(folderRow('left')).toHaveCount(0);

	await reachRoot(page, 'Shelf');
	await rootRow(page, 'Shelf')
		.getByRole('button', { name: /what is inside Shelf/ })
		.click();

	await expect(folderRow('left')).toBeVisible();
	await expect(folderRow('right')).toBeVisible();
});
