import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

const ASSETS = [
	{ id: 'a1', media_type: 'video', width: 1920, height: 1080, duration_ms: 95_000, rating: null },
	{ id: 'a2', media_type: 'image', width: 1000, height: 1000, duration_ms: null, rating: 6 }
].map((asset) => ({ ...asset, favorite: false, concealed: false }));

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

const written: number[] = [];

async function openGrid(page: Page) {
	written.length = 0;
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS, total: ASSETS.length, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.route('**/api/assets/*/preview', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/rating', async (route) => {
		const sent = route.request().postDataJSON() as { asset_ids: string[]; rating: number | null };
		written.push(sent.rating as number);
		await route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: sent.asset_ids.length, skipped: 0, vault_locked: false })
		});
	});
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
}

const menu = (page: Page) => page.getByRole('menu').first();

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
});

test('a rating picked in the menu is written, and the menu goes away', async ({ page }) => {
	await openGrid(page);

	await page.locator('.tile').first().click({ button: 'right' });
	await expect(menu(page)).toBeVisible();

	await page.getByRole('menuitem', { name: 'Rating' }).hover();
	const four = page.getByRole('menuitemradio', { name: '4 stars' });
	await expect(four).toBeVisible();

	await four.click();

	await expect.poll(() => written).toEqual([8]);
	await expect(page.getByRole('menu')).toHaveCount(0);
});

test('taking a rating away also closes the menu', async ({ page }) => {
	await openGrid(page);

	await page.locator('.tile').nth(1).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Rating' }).hover();

	await expect(page.getByRole('menuitemradio', { name: '3 stars' })).toHaveAttribute(
		'aria-checked',
		'true'
	);

	await page.getByRole('menuitem', { name: 'No rating' }).click();

	await expect.poll(() => written).toEqual([null]);
	await expect(page.getByRole('menu')).toHaveCount(0);
});

test('the places a file can be filed sit under one row that opens out', async ({ page }) => {
	await openGrid(page);

	await page.locator('.tile').first().click({ button: 'right' });
	await expect(menu(page)).toBeVisible();

	await expect(menu(page).getByRole('menuitem', { name: 'Person', exact: true })).toHaveCount(0);
	await expect(menu(page).getByRole('menuitem', { name: 'Favorites', exact: true })).toHaveCount(0);

	await page.getByRole('menuitem', { name: 'Add to' }).hover();
	for (const place of ['Person', 'Site', 'Collection', 'Photo Set', 'Tag', 'Favorites']) {
		await expect(page.getByRole('menuitem', { name: place, exact: true })).toBeVisible();
	}

	await page.getByRole('menuitem', { name: 'Collection', exact: true }).hover();
	await expect(page.getByLabel('Filter the Collections list')).toBeVisible();
	await expect(page.locator('.pick-sheet')).toHaveCount(0);
});

test('tagging is one of the places a file goes, not a row in front of them', async ({ page }) => {
	await openGrid(page);

	await page.locator('.tile').first().click({ button: 'right' });
	const words = (await menu(page).getByRole('menuitem').allInnerTexts()).map((line) => line.trim());

	expect(words.some((word) => word.includes('Add to'))).toBe(true);
	expect(words.some((word) => word === 'Tag')).toBe(false);
});

test('a right-click selects nothing, and the menu says how many files it acts on', async ({
	page
}) => {
	await openGrid(page);
	const picked = page.locator('.tile[aria-pressed="true"]');

	await page.locator('.tile').first().click({ button: 'right' });
	await expect(menu(page).locator('.menu-heading')).toHaveText('1 file');
	await expect(picked).toHaveCount(0);

	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toHaveCount(0);
	await expect(picked).toHaveCount(0);

	for (const nth of [0, 1]) {
		await page
			.locator('.tile')
			.nth(nth)
			.click({ modifiers: ['ControlOrMeta'] });
	}
	await expect(picked).toHaveCount(2);
	await page.locator('.tile').first().click({ button: 'right' });
	await expect(menu(page).locator('.menu-heading')).toHaveText('2 files');
	await expect(picked).toHaveCount(2);
});
