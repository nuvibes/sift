import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { csrfOf, skipTheFirstFolderBenchmark } from './seed';

/*
 * Where files go after Sift: a folder's rule on Settings > Folders, set through its sheet, and a
 * folder inside a library folder given a new place from its menu on Browse. Both against the real
 * server, on folders this file makes in the media area and removes again.
 */

const MEDIA = fileURLToPath(new URL('./.media', import.meta.url));
const MEDIA_NAME = '.media';
const PHOTO = fileURLToPath(
	new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.jpg', import.meta.url)
);

// This file's own folders: the media area is shared with other spec files.
const SOURCE = 'rule-source';
const TARGET = 'rule-target';
const HOLDER = 'relocate-holder';
const INNER = 'inner';

/* Serial: the folders are made once and every test reads them. */
test.describe.configure({ mode: 'serial' });

const roots: string[] = [];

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

async function addRoot(page: Page, directory: string): Promise<void> {
	const added = await page.request.post('/api/library/roots', {
		data: { abs_path: directory },
		headers: { 'x-csrf-token': await csrfOf(page) }
	});
	expect(added.ok(), `could not add the folder: ${await added.text()}`).toBeTruthy();
	roots.push(String((await added.json()).id));
	await skipTheFirstFolderBenchmark(page);
}

function clearOwn(): void {
	for (const own of [SOURCE, TARGET, HOLDER]) {
		rmSync(join(MEDIA, own), { recursive: true, force: true, maxRetries: 40, retryDelay: 250 });
	}
}

test.beforeAll(async ({ browser }) => {
	clearOwn();
	mkdirSync(join(MEDIA, SOURCE), { recursive: true });
	mkdirSync(join(MEDIA, TARGET), { recursive: true });
	mkdirSync(join(MEDIA, HOLDER, INNER), { recursive: true });
	writeFileSync(
		join(MEDIA, HOLDER, INNER, 'photo.jpg'),
		Buffer.concat([readFileSync(PHOTO), Buffer.from('relocate-holder/inner')])
	);
	const page = await browser.newPage();
	try {
		await signInAsAdmin(page);
		await handOverTheMediaArea(page);
		for (const own of [SOURCE, TARGET, HOLDER]) await addRoot(page, join(MEDIA, own));
	} finally {
		await page.close();
	}
});

test.afterAll(async ({ browser }) => {
	const page = await browser.newPage();
	try {
		await signInAsAdmin(page);
		for (const id of roots) {
			await page.request.delete(`/api/library/roots/${id}`, {
				headers: { 'x-csrf-token': await csrfOf(page) }
			});
		}
	} finally {
		await page.close();
	}
	clearOwn();
});

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 1000 });
});

/** Point at a folder in the sheet's picker without going inside it, as a file dialog does. */
async function point(sheet: Locator, folder: string): Promise<void> {
	const row = sheet.locator('ul.entries').getByRole('button', { name: folder, exact: true });
	await row.click();
	await expect(row).toHaveAttribute('aria-pressed', 'true');
}

/** The folder the sheet's picker stands in. */
function standingIn(sheet: Locator): Locator {
	return sheet.getByRole('navigation', { name: 'Where you are' }).locator('[aria-current="true"]');
}

test('a rule is added through its sheet, says when copies go unchecked, and is removed', async ({
	page
}) => {
	await page.goto('/settings/library');
	await expect(page.getByRole('heading', { name: 'Move finished files' })).toBeVisible();

	await page.getByRole('button', { name: 'Add a rule' }).click();
	const sheet = page.getByRole('dialog', { name: 'Add a rule' });
	await expect(sheet).toBeVisible();

	// First the folder whose files move, then where they go.
	await expect(sheet.getByText('Folder whose files move')).toBeVisible();
	const next = sheet.getByRole('button', { name: 'Next' });
	// On the list of folders nothing is chosen yet, and the sheet says what Next waits for.
	await expect(next).toBeDisabled();
	await expect(sheet.getByText('Click a folder in the list to choose it.')).toBeVisible();
	await sheet
		.locator('ul.entries')
		.getByRole('button', { name: MEDIA_NAME, exact: true })
		.dblclick();
	await expect(standingIn(sheet)).toHaveText(MEDIA_NAME);
	await point(sheet, SOURCE);
	await next.click();
	await expect(sheet.getByText('Folder they go to')).toBeVisible();
	// The second step opens where the first stood.
	await expect(standingIn(sheet)).toHaveText(MEDIA_NAME);
	await point(sheet, TARGET);

	// The check is on unless turned off; off is said on the rule's own row.
	const check = sheet.getByRole('switch', {
		name: 'Check each copy before removing the original'
	});
	await expect(check).toBeChecked();
	await check.click();
	await expect(check).not.toBeChecked();
	await sheet.getByRole('button', { name: 'Save' }).click();
	await expect(sheet).toBeHidden();

	const rule = page
		.locator('.ruled-row')
		.filter({ hasText: join(MEDIA, SOURCE), has: page.getByRole('button', { name: 'Move now' }) });
	await expect(rule).toBeVisible();
	await expect(rule).toContainText(`To ${join(MEDIA, TARGET)}`);
	await expect(rule).toContainText('copies not checked');
	await expect(rule.getByRole('button', { name: 'Move now' })).toBeVisible();

	await rule.getByRole('button', { name: 'Remove' }).click();
	await expect(rule).toHaveCount(0);
});

test('a folder inside a library folder refuses a new place inside a library folder', async ({
	page
}) => {
	// The inner folder exists for Sift once the library folder holding it has been read.
	await expect
		.poll(
			async () => {
				const answer = await page.request.get('/api/library/folders');
				const { folders } = (await answer.json()) as { folders: { name: string }[] };
				return folders.some((one) => one.name === INNER);
			},
			{ timeout: 60_000, message: 'the inner folder was never read' }
		)
		.toBe(true);

	await page.goto('/browse');
	await page.getByRole('button', { name: 'Folders' }).click();
	await page.getByRole('button', { name: HOLDER, exact: true }).click();
	const inner = page.getByRole('button', { name: INNER, exact: true });
	await expect(inner).toBeVisible();
	await inner.click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Move folder\u2026' }).click();

	const sheet = page.getByRole('dialog', { name: 'Move folder' });
	await expect(sheet).toBeVisible();
	await expect(sheet).toContainText(`${INNER} becomes a library folder of its own`);

	// A location inside a library folder is refused in words, and the sheet stays to choose again.
	await sheet.getByRole('button', { name: 'New location' }).click();
	const chooser = page.getByRole('dialog', { name: 'New location' });
	await chooser.getByRole('button', { name: 'Back to the folders Sift has' }).click();
	await chooser.getByRole('button', { name: MEDIA_NAME, exact: true }).dblclick();
	await point(chooser, SOURCE);
	await chooser.getByRole('button', { name: 'Use this folder' }).click();
	await expect(chooser).toBeHidden();
	await sheet.getByRole('button', { name: 'Move folder' }).click();
	await expect(sheet).toContainText(
		`That location overlaps the library folder '${SOURCE}'. Choose a location outside every library folder.`
	);
	await expect(sheet).toBeVisible();
});
