import { expect, type Locator, type Page } from '@playwright/test';

export interface Point {
	x: number;
	y: number;
}

export async function carried(page: Page, from: Point, to: Point, steps = 10): Promise<void> {
	for (let step = 1; step <= steps; step += 1) {
		const part = step / steps;
		await page.mouse.move(from.x + (to.x - from.x) * part, from.y + (to.y - from.y) * part);
		await page.evaluate(() => new Promise((drawn) => requestAnimationFrame(drawn)));
	}
}

export async function middleOf(held: Locator): Promise<Point> {
	let box = await held.boundingBox();
	await expect
		.poll(async () => (box = await held.boundingBox()), 'what is to be picked up was never drawn')
		.not.toBeNull();
	return { x: box!.x + box!.width / 2, y: box!.y + box!.height / 2 };
}
