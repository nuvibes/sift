import { expect, type Locator, type Page } from '@playwright/test';

// quirk: A browser runs a CSS animation off the main thread, so two reads a frame apart can agree midway
export async function settled(sheet: Locator): Promise<void> {
	await sheet.evaluate(async (element) => {
		await document.fonts.ready;
		for (let round = 0; round < 4; round += 1) {
			await new Promise((resolve) => requestAnimationFrame(() => resolve(undefined)));
			const running = element
				.getAnimations({ subtree: true })
				.filter((one) => one.effect?.getComputedTiming().endTime !== Infinity);
			if (running.length === 0) return;
			await Promise.all(running.map((one) => one.finished.catch(() => undefined)));
		}
	});
}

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

export async function resized(page: Page, size: { width: number; height: number }): Promise<void> {
	await page.setViewportSize(size);
	await page.evaluate(async ({ width, height }) => {
		const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
		while (innerWidth !== width || innerHeight !== height) await frame();
		await frame();
		await frame();
	}, size);
}

export async function stillFor(target: Locator, pause = 200): Promise<void> {
	await agreed(target.page(), () => target.boundingBox(), pause);
}

type Drawn = (HTMLElement | SVGElement)[];

export async function readAll<R, Given = undefined>(
	found: Locator,
	read: (all: Drawn, given: Given) => R,
	given?: Given
): Promise<R> {
	await found.first().waitFor({ state: 'attached' });
	return readAny(found, read, given);
}

export async function readAny<R, Given = undefined>(
	found: Locator,
	read: (all: Drawn, given: Given) => R,
	given?: Given
): Promise<R> {
	return (await found.evaluateAll(read as (all: Drawn, given: unknown) => R, given)) as R;
}
