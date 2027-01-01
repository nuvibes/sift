import { type Page, type Route } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { agreed } from './settled';

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

const ASSETS = Array.from({ length: 60 }, (_, index) => ({
	id: `a${index}`,
	media_type: index % 3 === 2 ? 'image' : 'video',
	width: index % 2 ? 1080 : 1920,
	height: index % 2 ? 1920 : 1080,
	duration_ms: index % 3 === 2 ? null : 30_000,
	favorite: false,
	rating: null,
	concealed: false
}));

const NO_OFFER = (route: Route) =>
	route.fulfill({ json: { pieces: [], gpu: null, suggested: false, running: false } });

async function openGrid(page: Page, offer: (route: Route) => Promise<void> = NO_OFFER) {
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS, total: 600, limit: 100, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.route('**/api/assets/*/preview', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/performance/models', offer);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
}

const scrollTop = (page: Page) =>
	page.locator('.frame-body').evaluate((element) => element.scrollTop);

async function notch(page: Page): Promise<number> {
	const before = await scrollTop(page);
	await page.mouse.wheel(0, 100);
	await expect.poll(() => scrollTop(page), 'the wheel moved nothing').toBeGreaterThan(before);
	return agreed(page, () => scrollTop(page), 600);
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1600, height: 900 });
});

test('one wheel notch moves the wall by one wheel notch', async ({ page }) => {
	await openGrid(page);
	await page.mouse.move(800, 500);

	for (const step of [1, 2, 3]) {
		const before = await scrollTop(page);
		const moved = (await notch(page)) - before;
		expect(moved, `notch ${step} moved ${moved}px`).toBeGreaterThan(80);
		expect(moved, `notch ${step} moved ${moved}px`).toBeLessThan(120);
	}
});

test('the wall does not come to rest anywhere it was not pushed', async ({ page }) => {
	await openGrid(page);
	await page.mouse.move(800, 500);

	const settled = await notch(page);

	await page.waitForTimeout(700);
	expect(await scrollTop(page)).toBe(settled);
});

test('a models offer arriving late leaves the wall where it was wheeled to', async ({ page }) => {
	let answer = () => {};
	const asked = new Promise<void>((resolve) => (answer = resolve));
	await page.route('**/api/library/roots', (route) => route.fulfill({ json: { roots: [] } }));
	await openGrid(page, async (route) => {
		await asked;
		await route.continue();
	});
	await page.mouse.move(800, 500);
	const rested = await notch(page);

	answer();
	await expect(page.getByRole('button', { name: 'Download the models' })).toBeVisible();
	expect(await agreed(page, () => scrollTop(page), 600)).toBe(rested);
});
