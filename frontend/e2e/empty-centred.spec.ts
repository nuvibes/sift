import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

/*
 * A page's empty state stands in the middle of the box that scrolls it, at a desk and at a
 * phone's width. A layout fact, so the page is laid out and measured.
 */

/** Rounding, and half a pixel of sub-pixel layout on either side. */
const SLACK = 2;

const PAGES = ['/settings/no-such-pane', '/people/no-such-person', '/tags/no-such-tag', '/hidden'];

/** How far the empty state's glyph, words and act stand from the middle of their scrolling box. */
async function offCentre(page: Page): Promise<number> {
	const empty = page.locator('.empty:not(.block)').first();
	await expect(empty).toBeVisible();
	return empty.evaluate((node) => {
		let host = node.parentElement;
		while (host) {
			const scrolls = ['auto', 'scroll'].includes(getComputedStyle(host).overflowY);
			if (scrolls || host.hasAttribute('data-scroll-area-viewport')) break;
			host = host.parentElement;
		}
		const box = host?.getBoundingClientRect() ?? new DOMRect(0, 0, innerWidth, innerHeight);
		const parts = [...node.children].map((part) => part.getBoundingClientRect());
		const top = Math.min(...parts.map((part) => part.top));
		const bottom = Math.max(...parts.map((part) => part.bottom));
		return Math.abs((top + bottom) / 2 - (box.top + box.height / 2));
	});
}

for (const size of [
	{ width: 1600, height: 900 },
	{ width: 420, height: 860 }
]) {
	test(`an empty page stands in the middle at ${size.width} wide`, async ({ page }) => {
		await page.setViewportSize(size);
		await signInAsAdmin(page);
		for (const at of PAGES) {
			await page.goto(at);
			// A page may draw its empty state again as it settles, which a single look would measure gone.
			await expect.poll(() => offCentre(page), { message: at }).toBeLessThanOrEqual(SLACK);
		}
	});
}
