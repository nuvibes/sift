import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

/* One failure is said once, with its reference, wherever a screen says it. The failing request is
 * answered here: the server these tests run has no such fault. */

const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;

const FAULT = {
	status: 500,
	headers: { 'x-correlation-id': REFERENCE },
	contentType: 'application/json',
	body: JSON.stringify({ detail: 'Something went wrong in Sift.' })
};

async function fail(page: Page, path: string): Promise<void> {
	await page.route(path, (route) => route.fulfill(FAULT));
}

test('a list that cannot be read is said in one line, with one reference', async ({ page }) => {
	await signInAsAdmin(page);
	await fail(page, '**/api/library/quarantine');
	await page.goto('/organize/quarantine');

	const lines = page.locator('main').getByRole('alert');
	await expect(lines).toHaveText([`${SAID} Open the log`]);
	await expect(page.getByText(REFERENCE)).toHaveCount(1);
});

test('a toast of a failed press carries the reference, and opens the log', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/settings/playback');
	const toggle = page.getByRole('switch').first();
	await expect(toggle).toBeVisible();
	await page.route('**/api/settings', (route) =>
		route.request().method() === 'PUT' ? route.fulfill(FAULT) : route.fallback()
	);
	await toggle.click();

	const toast = page.locator('.toast').filter({ hasText: REFERENCE });
	await expect(toast).toHaveCount(1);
	await expect(toast).toContainText(SAID);
	await expect(toast).not.toContainText("couldn't be saved");
	await toast.getByRole('button', { name: 'Open the log' }).click();
	await expect(page.getByRole('searchbox', { name: 'Filter the log' })).toHaveValue(REFERENCE);
});
