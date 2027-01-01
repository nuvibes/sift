import { expect, test } from './test';
import { signInAsAdmin } from './admin';

const box = () => '.search-slot input';
const results = () => '[aria-label="Search results"]';

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1600, height: 1000 });
	await page.goto('/settings/appearance');
	await expect(page.locator(box())).toBeVisible();
});

test('a word nothing is called still finds the setting it belongs to', async ({ page }) => {
	await page.locator(box()).fill('vpn');

	await expect(page.locator(results())).toContainText('Tunnels');
});

test('a section can be found by its own name', async ({ page }) => {
	await page.locator(box()).fill('playback');

	await expect(page.locator(`${results()} button`).first()).toHaveText(/Playback/);
});

test('the letters that were typed are marked, so a row explains itself', async ({ page }) => {
	await page.locator(box()).fill('theat');

	await expect(page.locator(`${results()} b`).first()).toHaveText('Theat');
});

test('a row found only by its sentence says so, and one found by its name does not', async ({
	page
}) => {
	await page.locator(box()).fill('default layout');
	const named = page
		.locator(`${results()} .under button`)
		.filter({ hasText: 'Default layout when Theater opens' });
	await expect(named, 'the row this is about never arrived').toHaveCount(1);
	await expect(named.locator('.why'), 'a name match was explained anyway').toHaveCount(0);

	await page.locator(box()).fill('differ');
	const why = page.locator(`${results()} .why`).first();
	await expect(why).toBeVisible();
	await expect(why).toContainText(/differ/i);
	await expect(
		why.locator('b').first(),
		'the sentence is shown with nothing marked in it'
	).toHaveText(/differ/i);
});

test('the results stand where the section list stands, not above it', async ({ page }) => {
	const sections = page.locator('nav[aria-label="Settings sections"]');
	await expect(sections).toBeVisible();

	const offset = () =>
		page.evaluate(() => {
			const panel = document.querySelector('.settings')!.getBoundingClientRect();
			const pane = document.querySelector('.pane-slot')!.getBoundingClientRect();
			return { down: pane.y - panel.y, tall: pane.height };
		});
	const before = await offset();

	await page.locator(box()).fill('let');
	await expect(sections).toBeHidden();
	await expect(page.locator(results())).toBeVisible();

	const during = await offset();
	expect(during.down, 'the results pushed the pane down the panel').toBeCloseTo(before.down, 0);
	expect(during.tall, 'the results squeezed the pane').toBeCloseTo(before.tall, 0);

	await page.locator(box()).fill('');
	await expect(sections).toBeVisible();
});

test('the pane follows the first thing found, as it is typed', async ({ page }) => {
	await expect(page).toHaveURL(/\/settings\/appearance/);

	await page.locator(box()).fill('theater');

	await expect(page).toHaveURL(/\/settings\/playback/);
	await expect(page.getByRole('heading', { name: 'Playback' }).first()).toBeVisible();
});

test('a result opens the section it names, by its ID and not by its name', async ({ page }) => {
	await page.locator(box()).fill('run smart search on');
	const setting = page.locator(`${results()} .under button`).first();
	await expect(setting).toBeVisible();
	await setting.click();

	await expect(page).toHaveURL(/\/settings\/semantic/);
	await expect(page.getByRole('heading', { name: 'Smart Search' }).first()).toBeVisible();
});

test('opening a result leaves ONE thing to close, not two', async ({ page }) => {
	await page.locator(box()).fill('run smart search on');
	await page.locator(`${results()} .under button`).first().click();
	await expect(page).toHaveURL(/\/settings\/semantic/);

	await page.mouse.click(6, 500);

	await expect(page).not.toHaveURL(/\/settings\//);
});

test('Ctrl-F means THIS box while Settings is open, not the library sheet', async ({ page }) => {
	await page.locator('.pane').click({ position: { x: 10, y: 10 } });
	await page.keyboard.press('Control+f');

	await expect(page.locator(box())).toBeFocused();
	await expect(page.getByRole('dialog', { name: /search/i })).toHaveCount(0);
});

test('the arrows walk the results and Enter opens the one they are on', async ({ page }) => {
	await page.locator(box()).fill('let');
	await expect(page.locator(`${results()} .item`).first()).toBeVisible();

	await page.locator(box()).press('ArrowDown');
	await expect(page.locator(`${results()} .item.on`)).toHaveCount(1);
	const first = await page.locator(`${results()} .item.on`).innerText();

	await page.locator(box()).press('ArrowDown');
	const second = await page.locator(`${results()} .item.on`).innerText();
	expect(second, 'the second press did not move').not.toBe(first);

	await page.locator(box()).press('ArrowUp');
	expect(await page.locator(`${results()} .item.on`).innerText()).toBe(first);

	await expect(page.locator(box())).toHaveAttribute('aria-activedescendant', /.+/);

	await page.locator(box()).press('Enter');
	await expect(page.locator(results())).toHaveCount(0);
});

test('opening a result puts the section list back', async ({ page }) => {
	await page.locator(box()).fill('theater');
	await page.locator(`${results()} .item`).first().click();

	await expect(page.locator(box())).toHaveValue('');
	await expect(page.locator('nav[aria-label="Settings sections"]')).toBeVisible();
});

test('the cross is the app cross, not the browser one', async ({ page }) => {
	await expect(page.locator(`.search-slot .field-clear`)).toHaveCount(0);

	await page.locator(box()).fill('vpn');
	await expect(page.locator(`.search-slot .field-clear`)).toBeVisible();

	await page.locator(`.search-slot .field-clear`).click();
	await expect(page.locator(box())).toHaveValue('');
	await expect(page.locator('nav[aria-label="Settings sections"]')).toBeVisible();
});

test('Escape puts the list back', async ({ page }) => {
	await page.locator(box()).fill('vpn');
	await expect(page.locator(results())).toBeVisible();

	await page.locator(box()).press('Escape');

	await expect(page.locator(results())).toHaveCount(0);
	await expect(page.locator('nav[aria-label="Settings sections"]')).toBeVisible();
	await expect(page).toHaveURL(/\/settings\//);
});

test('a result for a hand-built control points at the block it names', async ({ page }) => {
	await page.locator(box()).fill('cookies');
	await page.locator(`${results()} .under button`).first().click();

	const block = page.locator('#sites\\.cookies');
	await expect(block).toBeVisible();
	await expect(block).toHaveAttribute('data-sift-found', '', { timeout: 5000 });
});
