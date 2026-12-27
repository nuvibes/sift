import type { Locator, Page } from '@playwright/test';

/* The filters bar shows while the Filter panel is open or the bar is pinned, so a test that reads
 * its chips with the panel shut pins it first. */

/** Pinned from the first page on; a test that then presses the pin keeps what it pressed. */
export async function pinTheBar(page: Page): Promise<void> {
	await page.addInitScript(() => {
		const key = 'sift.filters.bar.pinned';
		if (localStorage.getItem(key) === null) localStorage.setItem(key, 'yes');
	});
}

/** The Filter control, whose name goes on to say what is on. */
export function filterButton(page: Page): Locator {
	return page.getByRole('button', { name: /^Filter(,|$)/ });
}
