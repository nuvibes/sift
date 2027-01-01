import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { settled } from './settled';

const CLIP = {
	id: 'm1',
	media_type: 'photo',
	width: 1600,
	height: 900,
	duration_ms: null,
	favorite: false,
	rating: null,
	concealed: false,
	enriched_by: [],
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

test('the popup is a quarter bigger than the 900px base', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await page.locator('.tile').first().click();

	const sheet = page.getByRole('dialog');
	await expect(sheet).toBeVisible();
	await settled(sheet);
	const box = (await sheet.boundingBox())!;
	expect(box.width, `the dialog was ${box.width}px wide`).toBeGreaterThan(1100);
	expect(box.width).toBeLessThan(1150);
});

test('the marks inside a value edited in place sit on the middle of its field', async ({
	page
}) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await page.locator('.tile').first().click();
	await page.getByRole('dialog').getByRole('button', { name: 'Add Title' }).click();
	const editing = page.locator('.edit-marks');
	await expect(editing.locator('input')).toBeVisible();

	const off = await editing.evaluate((box) => {
		const middle = (one: Element) => {
			const at = one.getBoundingClientRect();
			return (at.top + at.bottom) / 2;
		};
		const wanted = middle(box.querySelector('input')!);
		return [...box.querySelectorAll('.marks .icon')].map((one) => Math.abs(middle(one) - wanted));
	});
	expect(off).toHaveLength(2);
	for (const drift of off) expect(drift).toBeLessThanOrEqual(1);
});

test('the popup lines up with the line under the search bar, not the card above it', async ({
	page
}) => {
	await serveLibrary(page);
	await page.goto('/browse');

	const topbarBottom = await page
		.locator('.topbar')
		.evaluate((el) => el.getBoundingClientRect().bottom);

	await page.locator('.tile').first().click();
	const sheet = page.getByRole('dialog');
	await expect(sheet).toBeVisible();

	await settled(sheet);

	const sheetTop = (await sheet.boundingBox())!.y;

	expect(
		Math.abs(sheetTop - topbarBottom),
		`the topbar ends at ${topbarBottom} and the dialog starts at ${sheetTop}`
	).toBeLessThan(2);
});

test('the grid behind the popup is softened, not just darkened', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await page.locator('.tile').first().click();

	await expect(page.getByRole('dialog')).toBeVisible();
	const veil = page.locator('.veil');
	const blur = await veil.evaluate((el) => getComputedStyle(el).backdropFilter);
	expect(blur, 'the veil has no backdrop-filter at all').not.toBe('none');
	expect(blur).toContain('blur');
});

test('a tile clicked and clicked away from is not left outlined', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');

	const tile = page.locator('.tile').first();
	await tile.click();
	await expect(page.getByRole('dialog')).toBeVisible();

	await page.locator('.veil').click({ position: { x: 8, y: 450 } });
	await expect(page.getByRole('dialog')).toHaveCount(0);

	expect(
		await tile.evaluate((el) => el === document.activeElement),
		'focus was pushed back onto the tile after a mouse-only session'
	).toBe(false);
	expect(
		await tile.evaluate((el) => el.matches(':focus-visible')),
		'the clicked tile kept its blue outline after the modal closed'
	).toBe(false);
});

test('a keyboard user is put back on the tile they opened', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');

	const tile = page.locator('.tile').first();
	await tile.focus();
	await page.keyboard.press('Enter');
	await expect(page.getByRole('dialog')).toBeVisible();

	await page.keyboard.press('Escape');
	await expect(page.getByRole('dialog')).toHaveCount(0);

	expect(
		await tile.evaluate((el) => el === document.activeElement),
		'a keyboard user was dropped off their tile'
	).toBe(true);
});

test('and a mouse user pressing Escape is not given a focus ring', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');

	const tile = page.locator('.tile').first();
	await tile.click();
	await expect(page.getByRole('dialog')).toBeVisible();

	await page.keyboard.press('Escape');
	await expect(page.getByRole('dialog')).toHaveCount(0);

	expect(
		await tile.evaluate((el) => el.matches(':focus-visible')),
		'Escape after a click left the tile outlined'
	).toBe(false);
});

test('the record is three panes and each draws its own half', async ({ page }) => {
	await serveLibrary(page);
	await page.route('**/api/assets/m1/history*', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: '{"items":[],"total":0}' })
	);
	await page.goto('/browse');
	await page.locator('.tile').first().click();

	const sheet = page.getByRole('dialog');
	await expect(sheet).toBeVisible();

	const strip = sheet.getByRole('tablist', { name: 'File details' });
	await expect(strip.getByRole('tab')).toHaveCount(3);

	await expect(sheet.getByRole('tabpanel')).toContainText('Title');
	await expect(
		sheet.getByRole('tabpanel').getByRole('button', { name: 'Add Title' })
	).toBeVisible();

	await strip.getByRole('tab', { name: /^Media/ }).click();
	await expect(sheet.getByRole('tabpanel')).toContainText('Dimensions');
	await expect(sheet.getByRole('tabpanel')).not.toContainText('Title');

	await strip.getByRole('tab', { name: /^History/ }).click();
	await expect(sheet.getByRole('tabpanel')).toContainText('No history for holiday.jpg yet.');
});
