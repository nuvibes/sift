import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import {
	removeCollections,
	removePhotos,
	seedCollection,
	seedPhotos,
	type SeededFolder
} from './seed';

test.describe.configure({ mode: 'serial' });

const STAMP = Date.now();
const FIRST = `e2e-hist-${STAMP}-first`;
const SECOND = `e2e-hist-${STAMP}-second`;
let folder: SeededFolder;
let collections: string[] = [];

test.beforeAll(async ({ browser }) => {
	const page = await browser.newPage();
	await signInAsAdmin(page);
	folder = await seedPhotos(page, `hist-${STAMP}`, 1);
	collections = [await seedCollection(page, FIRST), await seedCollection(page, SECOND)];
	await page.close();
});

test.afterAll(async ({ browser }) => {
	const page = await browser.newPage();
	await signInAsAdmin(page);
	await removeCollections(page, collections);
	if (folder) await removePhotos(page, folder);
	await page.close();
});

const rows = (page: Page) => page.locator('.history-row');

async function addToCollection(page: Page, name: string): Promise<void> {
	await page.getByRole('button', { name: 'Add to', exact: true }).click();
	await page.getByRole('menuitem', { name: 'Collection', exact: true }).hover();
	await expect(page.getByLabel('Filter the Collections list')).toBeVisible();
	await page.locator('.pick .list .item').filter({ hasText: name }).first().click();
	await expect(page.getByRole('menu'), 'the pick did not close the flyout').toHaveCount(0);
	await expect(page.getByRole('dialog')).toBeVisible();
}

test('the History pane reads newest first and gains a line immediately after Add to', async ({
	page
}) => {
	await signInAsAdmin(page);
	const id = folder.assetIds[0];
	await page.goto('/browse');
	await page.locator('.tile').first().click();
	const sheet = page.getByRole('dialog');
	await expect(sheet).toBeVisible();
	await sheet
		.getByRole('tablist', { name: 'File details' })
		.getByRole('tab', { name: /^History/ })
		.click();
	await expect(
		sheet
			.getByRole('tabpanel')
			.locator('.history-row')
			.or(sheet.getByText(/^No history for/))
			.first()
	).toBeVisible();
	const line = (name: string) => rows(page).filter({ hasText: name });
	const placeOf = async (name: string) =>
		(await rows(page).allInnerTexts()).findIndex((text) => text.includes(name));

	await addToCollection(page, FIRST);
	await expect(line(FIRST), 'the pane did not gain a line for the first collection').toHaveCount(1);

	await addToCollection(page, SECOND);
	await expect(line(SECOND), 'the pane did not gain a line for the second collection').toHaveCount(
		1
	);
	expect(await placeOf(SECOND), 'the newer line is not above the older one').toBeLessThan(
		await placeOf(FIRST)
	);

	const events = (
		(await (await page.request.get(`/api/assets/${id}/history`)).json()) as {
			items: { at: string | number | null }[];
		}
	).items;
	const moments = events.map((event) => event.at).filter((at) => at !== null);
	expect(moments, 'the history route did not answer oldest first').toEqual(
		[...moments].sort((a, b) => (a! < b! ? -1 : a! > b! ? 1 : 0))
	);
});
