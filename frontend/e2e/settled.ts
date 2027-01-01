import { expect, type Locator, type Page } from '@playwright/test';

/**
 * Wait for a sheet to finish arriving before measuring or pressing anything on it.
 *
 * It grows on a CSS animation the browser runs off the main thread, so two box reads a frame
 * apart can agree in the middle of it. The animation's own `finished` promise is waited on: a
 * frame first (the transition registers a tick late), repeated for one that starts behind
 * another, leaving out what never ends (a spinner).
 */
export async function settled(sheet: Locator): Promise<void> {
	await sheet.evaluate(async (element) => {
		await document.fonts.ready;
		for (let round = 0; round < 4; round += 1) {
			await new Promise((resolve) => requestAnimationFrame(() => resolve(undefined)));
			const running = element
				.getAnimations({ subtree: true })
				.filter((one) => one.effect?.getComputedTiming().endTime !== Infinity);
			if (running.length === 0) return;
			// A cancelled animation rejects; that is the element having settled, not a failure.
			await Promise.all(running.map((one) => one.finished.catch(() => undefined)));
		}
	});
}

/** Read until two readings a pause apart agree, and give back the one that held. */
export async function agreed<T>(page: Page, read: () => Promise<T>, pause = 200): Promise<T> {
	let held!: T;
	await expect
		.poll(async () => {
			const before = JSON.stringify(await read());
			await page.waitForTimeout(pause);
			held = await read();
			return before === JSON.stringify(held);
		}, 'two readings never agreed')
		.toBe(true);
	return held;
}

/** Size the window and wait until the page has drawn at that size. */
export async function resized(page: Page, size: { width: number; height: number }): Promise<void> {
	await page.setViewportSize(size);
	await page.evaluate(async ({ width, height }) => {
		const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
		while (innerWidth !== width || innerHeight !== height) await frame();
		await frame();
		await frame();
	}, size);
}

/** Wait until an element's box has stopped moving: growth that is no animation. */
export async function stillFor(target: Locator, pause = 200): Promise<void> {
	await agreed(target.page(), () => target.boundingBox(), pause);
}
