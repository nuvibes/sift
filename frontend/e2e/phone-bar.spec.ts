import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { stillFor } from './settled';

/*
 * The top bar and the wall headers at a phone's width, and the top bar at the desktop window's
 * narrowest.
 *
 * ## The two phones
 *
 * 393 and 412 wide are the two phones the layout is photographed on: an iPhone and a Pixel. At
 * that width the bar is a row of squares (the search, one control for Filter and Sort, Hidden,
 * Add), the search opens as a field the width of the screen, and Filter and Sort open as a sheet
 * from the bottom edge. Beside the squares the field would be squeezed to 72px, its words cut
 * at three letters.
 *
 * ## The snap width
 *
 * 960 is half of a 1920 screen, which is where the desktop window lands when it is snapped to one
 * side, and the narrowest the window will go. The bar can come apart there (a control dropping to
 * a second row) and Theater can leave the rail. So the claim is pinned at that width: every control on
 * the bar on one row inside it, and Theater still a row of the rail.
 *
 * Measured in a browser rather than in the unit suite, because the claims are about pixels and the
 * unit environment lays nothing out.
 */

const PHONES = [
	{ name: 'iPhone', width: 393, height: 659 },
	{ name: 'Pixel', width: 412, height: 839 }
] as const;

const SNAP = { width: 960, height: 900 };

/** A file on a wall, as the server lists it. */
const A_FILE = {
	id: 'm1',
	media_type: 'image',
	mime_type: 'image/jpeg',
	filename: 'reef.jpg',
	width: 1600,
	height: 900,
	added_at: 1
};

/** Every visible control on the top bar, as boxes. */
async function barControls(page: Page) {
	return page.locator('header.topbar button:visible').evaluateAll((buttons) =>
		buttons.map((one) => {
			const box = one.getBoundingClientRect();
			return {
				name: one.getAttribute('aria-label') ?? one.textContent?.trim() ?? '',
				left: box.left,
				right: box.right,
				top: box.top,
				bottom: box.bottom
			};
		})
	);
}

/** The bar's own box. */
async function barBox(page: Page) {
	const box = await page.locator('header.topbar').boundingBox();
	if (!box) throw new Error('no top bar on the page');
	return box;
}

/** Every control inside the bar's box and on one row: one centre line, within a pixel. */
async function expectOneRow(page: Page, where: string) {
	await page.evaluate(() => document.fonts.ready.then(() => undefined));
	const bar = await barBox(page);
	const controls = await barControls(page);
	expect(controls.length, `nothing on the bar at ${where}`).toBeGreaterThan(2);
	const middles = controls.map((one) => Math.round((one.top + one.bottom) / 2));
	for (const one of controls) {
		expect(one.left, `${one.name} starts off the bar at ${where}`).toBeGreaterThanOrEqual(
			bar.x - 1
		);
		expect(one.right, `${one.name} runs off the bar at ${where}`).toBeLessThanOrEqual(
			bar.x + bar.width + 1
		);
		expect(one.bottom, `${one.name} hangs below the bar at ${where}`).toBeLessThanOrEqual(
			bar.y + bar.height + 1
		);
	}
	expect(Math.max(...middles) - Math.min(...middles), `two rows at ${where}`).toBeLessThanOrEqual(
		1
	);
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
});

for (const phone of PHONES) {
	test.describe(`at a phone's width (${phone.name}, ${phone.width})`, () => {
		test.beforeEach(async ({ page }) => {
			await page.setViewportSize({ width: phone.width, height: phone.height });
		});

		test('the bar is one row, the search a press as wide as a field', async ({ page }) => {
			await page.goto('/browse');
			const door = page.locator('header.topbar').getByRole('button', { name: /^Search/ });
			await expect(door).toBeVisible();
			/* A field to look at: most of the bar, which Filter and Add leave it. */
			expect((await door.boundingBox())!.width).toBeGreaterThan(phone.width / 2);
			await expect(page.locator('header.topbar .search')).toHaveCount(0);
			await expect(page.locator('header.topbar [aria-label="Filter"]')).toHaveCount(0);
			await expectOneRow(page, `${phone.width} on Browse`);
			const wide = await page.evaluate(() => document.documentElement.scrollWidth);
			expect(wide, 'the page scrolls sideways').toBeLessThanOrEqual(phone.width);
		});

		test('the bar holds what acts on the screen, and nothing over one with nothing to filter', async ({
			page
		}) => {
			await page.goto('/browse');
			await expect(page.getByRole('button', { name: 'Filter and sort' })).toBeVisible();
			const names = (await barControls(page)).map((one) => one.name);
			expect(names).toHaveLength(3);
			expect(names.join(' ')).not.toMatch(/Hidden|Messages/);

			for (const list of ['/library', '/more', '/remote']) {
				await page.goto(list);
				await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
				await expect(page.locator('header.topbar')).toHaveClass(/bare/);
				expect(await barControls(page), list).toEqual([]);
				expect((await barBox(page)).height, `an empty band over ${list}`).toBeLessThanOrEqual(1);
			}
		});

		test('Hidden and Messages are in Library and More, a finger wide', async ({ page }) => {
			await page.goto('/library');
			const eye = page.getByRole('main').getByRole('button', { name: 'Unlock Hidden' });
			await expect(eye).toBeVisible();
			/* A page's content rises into place, moved by script: mid-way a row's box reads a hair under
			   its height. */
			await stillFor(eye);
			expect((await eye.boundingBox())!.height).toBeGreaterThanOrEqual(48);
			await eye.click();
			await expect(page).toHaveURL(/\/library$/);

			await page.goto('/more');
			await expect(page.getByRole('main').getByRole('button', { name: /Hidden/ })).toBeVisible();
			const messages = page.getByRole('main').getByRole('button', { name: /^Messages/ });
			await expect(messages).toBeVisible();
			await stillFor(messages);
			const row = (await messages.boundingBox())!;
			expect(row.height).toBeGreaterThanOrEqual(48);
			expect(row.width).toBeGreaterThan(phone.width / 2);
			await messages.click();
			await expect(page.getByRole('dialog', { name: 'Messages' })).toBeVisible();
		});

		test('the search opens a field the width of the screen', async ({ page }) => {
			await page.goto('/browse');
			await page
				.locator('header.topbar')
				.getByRole('button', { name: /^Search/ })
				.click();
			const field = page.getByRole('dialog', { name: 'Search' }).locator('input').first();
			await expect(field).toBeFocused();
			/* The overlay arrives on a motion; measured mid-way it is 98% of its width. */
			await page
				.getByRole('dialog', { name: 'Search' })
				.evaluate((dialog) =>
					Promise.all(dialog.getAnimations({ subtree: true }).map((one) => one.finished))
				);
			const box = await page
				.getByRole('dialog', { name: 'Search' })
				.locator('.search')
				.boundingBox();
			expect(box!.width, 'the field is not the width of the screen').toBeGreaterThanOrEqual(
				phone.width - 2 * 16 - 1
			);
			/* 16px or larger, or the phone's browser zooms the page into the field when it is
			   pressed. */
			const size = await field.evaluate((one) => parseFloat(getComputedStyle(one).fontSize));
			expect(size).toBeGreaterThanOrEqual(16);
		});

		test('typing answers as it goes, a filter is a row to press, and the words stay on the bar', async ({
			page
		}) => {
			await page.goto('/browse');
			const door = page.locator('header.topbar').getByRole('button', { name: /^Search/ });
			await door.click();
			const field = page.getByRole('dialog', { name: 'Search' }).getByRole('combobox');
			const rows = page.getByRole('listbox', { name: 'Suggestions' }).getByRole('option');
			await expect(rows.filter({ hasText: 'A Person in the file' })).toBeVisible();
			await expect(rows.filter({ hasText: 'people:' })).toHaveCount(0);
			/* Once the overlay has arrived: mid-way it is drawn a little under its size. */
			await expect
				.poll(async () => (await rows.first().boundingBox())!.height)
				.toBeGreaterThanOrEqual(48);

			await field.pressSequentially('zq');
			await expect(rows.first()).toContainText('zq');
			await field.press('Enter');
			await expect(page.getByRole('dialog', { name: 'Search' })).toBeHidden();
			await expect(door).toHaveAccessibleName('Search: zq');

			await door.click();
			await expect(field).toHaveValue('zq');
			await field.fill('');
			await rows.filter({ hasText: 'A Person in the file' }).click();
			await expect(page.locator('.search .pending')).toContainText('people:');
		});

		test('Filter and Sort open one sheet holding both', async ({ page }) => {
			await page.goto('/browse');
			await page.getByRole('button', { name: 'Filter and sort' }).click();
			const sheet = page.locator('aside.drawer[aria-label="Filter and sort"]');
			await expect(sheet).toBeVisible();
			/* The one shared chooser (`Select`), the desktop's own Sort control: its trigger is a button. */
			await expect(sheet.getByRole('combobox', { name: 'Sort by' })).toBeVisible();
			await expect(sheet.locator('.facet-rows')).toBeVisible();
			const box = await sheet.boundingBox();
			expect(Math.round(box!.x)).toBe(0);
			expect(Math.round(box!.width)).toBe(phone.width);
			/* A row opens its values in the same sheet, in place of the rest, and Back returns to them. */
			await sheet.locator('[data-facet="tags"]').click();
			const back = sheet.getByRole('button', { name: 'Back to all filters' });
			await expect(back).toBeFocused();
			await expect(sheet.getByRole('heading', { name: 'Tags' })).toBeVisible();
			await expect(sheet.locator('.facet-row')).toHaveCount(0);
			await expect(sheet.getByRole('combobox', { name: 'Sort by' })).toHaveCount(0);
			await back.click();
			await expect(sheet.locator('[data-facet="tags"]')).toBeFocused();
			await expect(sheet.getByRole('combobox', { name: 'Sort by' })).toBeVisible();
			await page.keyboard.press('Escape');
			await expect(sheet).toBeHidden();
		});

		test('the files coming in leave the wall where it is under a recap that is ready', async ({
			page
		}) => {
			const week = {
				id: '01HQ00000000000000000000RC',
				period: 'week:2026-W39',
				title: 'Your week',
				span: '',
				made_at: 1,
				cards: 3
			};
			await page.route('**/api/insights/recaps', (route) =>
				route.fulfill({ json: { recaps: [week], announced: week } })
			);
			let letGo = () => {};
			const held = new Promise<void>((done) => (letGo = done));
			await page.route(/\/api\/assets\?/, async (route) => {
				await held;
				await route.fulfill({
					json: { items: [A_FILE], total: 2902, total_bytes: 1.5e9, limit: 50, offset: 0 }
				});
			});
			await page.goto('/browse');
			const header = page.locator('.page-header');
			await expect(header.getByRole('link', { name: 'Your week is ready' })).toBeVisible();
			await page.evaluate(() => document.fonts.ready.then(() => undefined));
			await expect(header.locator('.count')).toHaveCount(0);
			const before = await header.boundingBox();
			letGo();
			await expect(header.locator('.count')).toBeVisible();
			expect((await header.boundingBox())!.height).toBe(before!.height);
		});

		test("a wall's Add stays whole on the line under its title", async ({ page }) => {
			for (const wall of ['/people', '/sites', '/tags', '/collections']) {
				await page.goto(wall);
				const add = page.locator('.wall-controls button').last();
				await expect(add).toBeVisible();
				const box = await add.boundingBox();
				const find = await page.locator('.wall-controls .find').boundingBox();
				expect(box!.x + box!.width, `Add is cut on ${wall}`).toBeLessThanOrEqual(phone.width);
				expect(
					Math.abs(box!.y + box!.height / 2 - (find!.y + find!.height / 2)),
					`Add left the box's line on ${wall}`
				).toBeLessThanOrEqual(1);
			}
		});
	});
}

test.describe('at the snap width (960, half of a 1920 screen)', () => {
	test.beforeEach(async ({ page }) => {
		await page.setViewportSize(SNAP);
	});

	test('the bar stays one row on every screen, and Theater stays in the rail', async ({ page }) => {
		for (const screen of ['/browse', '/people', '/tags', '/theater', '/settings']) {
			await page.goto(screen);
			await expectOneRow(page, `960 on ${screen}`);
			await expect(
				page.locator('#main-rail a[href="/theater"]'),
				`Theater left the rail on ${screen}`
			).toBeVisible();
		}
	});
});
