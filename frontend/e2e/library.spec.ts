import { type Page, type Response } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { MEDIA, MEDIA_NAME } from './own';
import { csrfOf, removeFolder, skipTheFirstFolderBenchmark } from './seed';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

test.describe.configure({ mode: 'serial' });

const CLIP = fileURLToPath(
	new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.mp4', import.meta.url)
);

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
	const directory = join(MEDIA, as);
	mkdirSync(directory, { recursive: true });
	for (const name of files) {
		const target = join(directory, name);
		mkdirSync(join(target, '..'), { recursive: true });
		const tail = Buffer.from(`${as}/${name}/${Date.now()}`);
		writeFileSync(target, Buffer.concat([readFileSync(CLIP), tail]));
	}
	return directory;
}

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

async function askToAdd(page: Page, path: string): Promise<Response> {
	await handOverTheMediaArea(page);
	const asked = page.waitForRequest(
		(request) => new URL(request.url()).pathname === '/api/library/browse'
	);
	await page.getByRole('button', { name: 'Add a folder' }).click();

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

async function pressAdd(page: Page): Promise<void> {
	const { roots } = (await (await page.request.get('/api/library/roots')).json()) as {
		roots: unknown[];
	};
	await page.locator('form.add button[type="submit"]').click();
	if (roots.length > 0) await page.getByRole('button', { name: 'Add without a rule' }).click();
}

async function addFolder(page: Page, path: string): Promise<void> {
	const added = await askToAdd(page, path);
	expect(added.status(), `the folder was not added: ${await added.text()}`).toBe(201);
	try {
		await expect(page.getByRole('dialog', { name: 'Add a folder' })).toBeHidden();
	} catch (failure) {
		await test.info().attach('dialogs', { body: await dialogsOn(page), contentType: 'text/plain' });
		throw failure;
	}
	await skipTheFirstFolderBenchmark(page);
}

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
	await signInAsAdmin(page);
	await forgetOwnFolders(page);
	for (const leftover of OWN) {
		await removeFolder(join(MEDIA, leftover));
	}

	await page.route('**/api/library/roots', (route) =>
		route.request().method() === 'GET'
			? route.fulfill({ status: 200, contentType: 'application/json', body: '{"roots":[]}' })
			: route.fallback()
	);
	await page.goto('/settings/library');

	await expect(page.locator('.veil')).toHaveCount(0);

	const pane = page.locator('.settings .pane');
	await expect(pane.getByRole('region', { name: 'Your folders' })).toBeVisible();
	await expect(pane.getByText('Add a folder to import its photos and videos.')).toBeVisible();

	await expect(pane.getByRole('button', { name: /Add a folder/ })).toBeVisible();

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

	await rootRow(page, 'Added')
		.getByRole('button', { name: /what is inside Added/ })
		.click();
	await expect(page.getByText("This folder doesn't have any subfolders.")).toBeVisible();
});

test('a folder is added by clicking, and there is nothing left to type a path into', async ({
	page
}) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'clicked');
	await handOverTheMediaArea(page);

	await page.goto('/settings/library');
	const folder = relative(MEDIA, directory);

	await page.getByRole('button', { name: 'Add a folder' }).click();

	const form = page.locator('form.add');
	await expect(form.getByRole('textbox')).toHaveCount(0);
	await expect(page.getByPlaceholder('/media/videos')).toHaveCount(0);

	await form.getByRole('button', { name: MEDIA_NAME, exact: true }).click();
	await expect(form.getByRole('button', { name: 'Back', exact: true })).toBeFocused();
	await form.locator('ul.entries').getByRole('button', { name: folder, exact: true }).click();
	const trail = form.getByRole('navigation', { name: 'Folder location' });
	await expect(trail.locator('[aria-current="true"]')).toHaveText(folder);
	await pressAdd(page);

	await reachRoot(page, folder);
});

test('the media area is named as Sift names it', async ({ page }) => {
	await signInAsAdmin(page);
	await handOverTheMediaArea(page);

	const { grants } = (await (await page.request.get('/api/library/grants')).json()) as {
		grants: { path: string }[];
	};
	expect(grants.map((grant) => grant.path)).toContain(MEDIA);
});

test('a folder the picker will not show cannot be reached by asking for it', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/settings/library');

	for (const path of ['/etc', '/', `${MEDIA}/../..`]) {
		const refused = await page.request.get(`/api/library/browse?path=${encodeURIComponent(path)}`);
		expect(refused.status(), `browsing ${path} should be refused`).toBe(400);
	}

	const allowed = await (await page.request.get('/api/library/browse')).json();
	expect(allowed.path).toBe('');
	expect(allowed.entries.length).toBeGreaterThan(0);
	for (const entry of allowed.entries) {
		expect(entry.path.startsWith(MEDIA)).toBe(true);
	}
});

test('the path is on the row, and only an admin can ask for it', async ({ page }) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Private');

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Private');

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

	const refusal = page.getByText(/already in your library/);
	await expect(refusal).toBeVisible();
	await expect(refusal).toContainText('Outer');
});

test('the jobs dashboard updates live while a folder is being read', async ({ page }) => {
	await signInAsAdmin(page);
	const clips = Array.from({ length: 24 }, (_, at) => `clips/${at}.mp4`);
	const directory = aFolderWith(clips, 'Scanned');

	const watcher = await page.context().newPage();
	await watcher.goto('/settings/tasks?show=now');
	await expect(watcher.getByRole('heading', { name: 'Tasks and Activity' })).toBeVisible();
	const opener = watcher.getByRole('button', { name: 'Show more: the details of Scanned' }).first();
	await expect(opener).toHaveCount(0);

	await page.goto('/settings/library');
	await addFolder(page, directory);

	await expect(opener).toBeVisible({ timeout: 20_000 });
	const done = async (): Promise<number> => {
		const line = await opener.locator('xpath=ancestor::*[@role="row"][1]').textContent();
		return Number(/([\d,]+)(?: of [\d,]+)? steps/.exec(line ?? '')?.[1]?.replace(/,/g, '') ?? 0);
	};
	await expect.poll(done, { timeout: 30_000 }).toBeGreaterThan(0);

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

function rootRow(page: Page, name: string) {
	return page
		.getByRole('list', { name: 'Library folders' })
		.getByRole('listitem')
		.filter({ has: page.getByRole('button', { name: new RegExp(`what is inside ${name}$`) }) });
}

async function reachRoot(page: Page, name: string): Promise<void> {
	await expect(rootRow(page, name)).toBeVisible();
}

async function rowAction(page: Page, root: string, action: string | RegExp) {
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

const A_TOAST_LEAVES_WITHIN_MS = 20_000;

test('a toast says the folder was taken, and then takes itself away', async ({ page }) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Announced');

	await page.goto('/settings/library');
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

	const words = /Sift is reading Announced|benchmark/;
	await expect
		.poll(() => page.evaluate(() => (window as unknown as { __said: string[] }).__said.join('|')))
		.toMatch(words);
	await expect(page.locator('.toast.success', { hasText: words })).toHaveCount(0, {
		timeout: A_TOAST_LEAVES_WITHIN_MS
	});
});

test('a toast about a failure stays until it is dismissed', async ({ page }) => {
	await signInAsAdmin(page);
	const directory = aFolderWith(['holiday.mp4'], 'Doomed');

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

	await page.waitForTimeout(5000);
	await expect(failed).toBeVisible();

	await failed.getByRole('button', { name: /^Dismiss:/ }).click();
	await expect(failed).toBeHidden();
});

test('a destructive confirm keeps focus, and both ways out decline', async ({ page }) => {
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
	await signInAsAdmin(page);
	const directory = aFolderWith(['left/a.mp4', 'right/b.mp4'], 'Shelf');

	await page.goto('/settings/library');
	await addFolder(page, directory);
	await reachRoot(page, 'Shelf');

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
