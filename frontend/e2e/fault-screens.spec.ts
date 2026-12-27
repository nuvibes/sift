import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

/* One failure is said once, with its reference, wherever a screen says it. The failing request is
 * answered here: the server these tests run has no such fault. */

const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;

async function fail(page: Page, path: string): Promise<void> {
	await page.route(path, (route) =>
		route.fulfill({
			status: 500,
			headers: { 'x-correlation-id': REFERENCE },
			contentType: 'application/json',
			body: JSON.stringify({ detail: 'Something went wrong in Sift.' })
		})
	);
}

test('a list that cannot be read is said in one line, with one reference', async ({ page }) => {
	await signInAsAdmin(page);
	await fail(page, '**/api/library/quarantine');
	await page.goto('/organize/quarantine');

	const lines = page.locator('main').getByRole('alert');
	await expect(lines).toHaveText([`${SAID} Open the log`]);
	await expect(page.getByText(REFERENCE)).toHaveCount(1);
});
