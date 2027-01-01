import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

const CLIP = {
	id: 'm1',
	media_type: 'photo',
	width: 1600,
	height: 900,
	duration_ms: null,
	favorite: false,
	rating: null,
	concealed: false,
	original_filename: 'holiday.jpg'
};

async function serveLibrary(page: Page) {
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [CLIP], total: 1, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/m1', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(CLIP) })
	);
	await page.route('**/api/assets/*/thumb', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/*/preview', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/m1/view', (route) => route.fulfill({ status: 204, body: '' }));
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test('an asset address opened cold is the panel, not a page', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/asset/m1');

	await expect(page.getByRole('dialog')).toBeVisible();
	expect(new URL(page.url()).pathname).toBe('/asset/m1');
});

test('and refreshing on it brings the panel straight back', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await page.locator('.tile').first().click();
	await expect(page.getByRole('dialog')).toBeVisible();

	await page.reload();

	await expect(page.getByRole('dialog')).toBeVisible();
	expect(new URL(page.url()).pathname).toBe('/asset/m1');
});

test('closing an asset opened cold lands on the library, not on nothing', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/asset/m1');
	await expect(page.getByRole('dialog')).toBeVisible();

	await page.keyboard.press('Escape');

	await expect.poll(() => new URL(page.url()).pathname).toBe('/browse');
	await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('a settings address opened cold is the panel, not a page', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/settings/playback');

	await expect(page.getByRole('dialog')).toBeVisible();
	expect(new URL(page.url()).pathname).toBe('/settings/playback');
});

test('and refreshing with settings open brings the panel back', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/settings/playback');
	await expect(page.getByRole('dialog')).toBeVisible();

	await page.reload();

	await expect(page.getByRole('dialog')).toBeVisible();
	expect(new URL(page.url()).pathname).toBe('/settings/playback');
});

test('a section that does not exist still says so', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/settings/not-a-section');

	await expect(page.getByText("Sift couldn't find that settings page.")).toBeVisible();
	await expect(page.getByRole('dialog')).toHaveCount(0);
});
