import { type Locator, type Page } from '@playwright/test';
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

/** The boxes some words are drawn in: one for each line they are broken over. */
async function boxesOf(line: Locator, words: string) {
	return line.evaluate((node, wanted) => {
		const texts = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
		while (texts.nextNode()) {
			const text = texts.currentNode as Text;
			const from = text.data.indexOf(wanted);
			if (from < 0) continue;
			const range = document.createRange();
			range.setStart(text, from);
			range.setEnd(text, from + wanted.length);
			return [...range.getClientRects()].map(({ left, right }) => ({ left, right }));
		}
		return [];
	}, words);
}

for (const width of [1524, 375, 320]) {
	test(`the reference is never broken inside itself at ${width} wide`, async ({ page }) => {
		await page.setViewportSize({ width, height: 812 });
		await signInAsAdmin(page);
		await fail(page, '**/api/library/quarantine');
		await page.goto('/organize/quarantine');
		const line = page.locator('main').getByRole('alert');
		await expect(line).toContainText(REFERENCE);
		expect(await boxesOf(line, REFERENCE)).toHaveLength(1);

		await page.goto('/settings/playback');
		const toggle = page.getByRole('switch').first();
		await expect(toggle).toBeVisible();
		await page.route('**/api/settings', (route) =>
			route.request().method() === 'PUT' ? route.fulfill(FAULT) : route.fallback()
		);
		await toggle.click();
		const toast = page.locator('.toast').filter({ hasText: REFERENCE });
		await expect(toast).toBeInViewport({ ratio: 1 });
		// Pointed at, it stays up while it is measured.
		await toast.hover();
		const boxes = await boxesOf(toast.locator('.message'), REFERENCE);
		expect(boxes).toHaveLength(1);

		const edge = (await toast.boundingBox())!;
		for (const name of ['Open the log', 'Dismiss']) {
			const press = toast.getByRole('button', { name });
			await expect(press).toBeInViewport({ ratio: 1 });
			const box = (await press.boundingBox())!;
			boxes.push({ left: box.x, right: box.x + box.width });
		}
		for (const { left, right } of boxes) {
			expect(left).toBeGreaterThanOrEqual(edge.x);
			expect(right).toBeLessThanOrEqual(edge.x + edge.width);
		}
	});
}
