import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { pinTheBar } from './filters-bar';

async function chipWithEveryControl(page: Page): Promise<Locator> {
	await pinTheBar(page);
	await page.goto('/browse?tags=beach%7Csunset');
	const chip = page.locator('.filters .chip').first();
	await expect(chip).toBeVisible();
	await expect(chip.locator('.pressable.in-chip')).toHaveCount(1);
	await expect(chip.locator('.remove')).toHaveCount(1);
	return chip;
}

async function paint(where: Locator, property: 'background-color' | 'color'): Promise<string> {
	return await where.evaluate(async (el, name) => {
		await Promise.all(
			el
				.getAnimations()
				.filter((one) => one.effect?.getTiming().iterations !== Infinity)
				.map((one) => one.finished.catch(() => undefined))
		);
		return getComputedStyle(el).getPropertyValue(name);
	}, property);
}

async function look(where: Locator): Promise<string> {
	return `${await paint(where, 'background-color')} / ${await paint(where, 'color')}`;
}

async function pointAt(page: Page, where: Locator): Promise<void> {
	await where.hover();
	await page.waitForTimeout(120);
}

async function pointAway(page: Page): Promise<void> {
	await page.mouse.move(0, 0);
	await page.waitForTimeout(120);
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test("the chip's hover answers its body and neither of its other two controls", async ({
	page
}) => {
	const chip = await chipWithEveryControl(page);
	const body = chip.locator('.body');
	const mark = chip.locator('.pressable.in-chip');
	const cross = chip.locator('.remove');

	await pointAway(page);
	const atRest = await look(chip);

	await pointAt(page, body);
	expect(await look(chip), "the chip's own hover does not reach it").not.toBe(atRest);

	await pointAway(page);
	await pointAt(page, mark);
	expect(await look(chip), 'pointing at the any-or-all mark lit the whole chip').toBe(atRest);

	await pointAway(page);
	await pointAt(page, body);
	await pointAt(page, cross);
	expect(
		await look(chip),
		'pointing at the cross (which DESTROYS the chip) lit it as though it were about to be pressed'
	).toBe(atRest);
});

test('the any-or-all mark carries its own ink and lights on its own', async ({ page }) => {
	const chip = await chipWithEveryControl(page);
	const body = chip.locator('.body');
	const mark = chip.locator('.pressable.in-chip');

	await pointAway(page);
	const atRest = await paint(mark, 'color');

	expect(atRest, "the mark wears the chip's ink rather than its own").not.toBe(
		await paint(body, 'color')
	);

	await pointAt(page, mark);
	expect(await paint(mark, 'color'), 'the mark does not light under the pointer').not.toBe(atRest);

	await pointAway(page);
	await pointAt(page, body);
	expect(
		await paint(mark, 'color'),
		'pointing at the words lit the mark, which is a different act'
	).toBe(atRest);
});
