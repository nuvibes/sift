import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

const SLACK = 2;

const PAGES = ['/settings/no-such-pane', '/people/no-such-person', '/tags/no-such-tag', '/hidden'];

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
			await expect.poll(() => offCentre(page), { message: at }).toBeLessThanOrEqual(SLACK);
		}
	});
}
