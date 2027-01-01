import type { Locator, Page } from '@playwright/test';

export async function pinTheBar(page: Page): Promise<void> {
	await page.addInitScript(() => {
		const key = 'sift.filters.bar.pinned';
		if (localStorage.getItem(key) === null) localStorage.setItem(key, 'yes');
	});
}

export function filterButton(page: Page): Locator {
	return page.getByRole('button', { name: /^Filter(,|$)/ });
}
