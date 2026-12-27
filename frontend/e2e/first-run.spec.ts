import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { reread } from './routes';
import { stillFor } from './settled';

/* What a new install shows first, where one thing on the screen could cover another. */

/** A library with no folder, the models suggested, and an account that has closed no tour. */
async function brandNew(page: Page): Promise<void> {
	await page.route('**/api/library/roots', (route) => route.fulfill({ json: { roots: [] } }));
	const piece = { key: 'faces', feature: 'Faces', purpose: 'Finds the faces in your library.' };
	const model = { ...piece, download_bytes: 416_000_000, installed: false, note: '' };
	await page.route('**/api/performance/models', (route) =>
		route.fulfill({
			json: { suggested: true, pieces: [{ ...model, runs_on: 'CPU' }], gpu: null, running: false }
		})
	);
	await page.route('**/api/settings/interface', async (route) => {
		if (route.request().method() !== 'GET') return route.fulfill({ status: 204 });
		const answer = await reread(route);
		const body = (await answer.json()) as { state: Record<string, string> };
		delete body.state['seen.tour.first_run'];
		await route.fulfill({ response: answer, json: body });
	});
	// Not now is kept from the server the other specs share.
	await page.route('**/api/settings', (route) =>
		route.request().method() === 'PUT' ? route.fulfill({ status: 204 }) : route.fallback()
	);
}

for (const width of [2286, 1280]) {
	test(`the first tour never covers the models offer at ${width}`, async ({ page }) => {
		await signInAsAdmin(page);
		await page.setViewportSize({ width, height: 1000 });
		await brandNew(page);
		await page.goto('/browse');
		const offer = page.getByRole('button', { name: 'Download the models' });
		await expect(offer).toBeVisible();
		// The tour asks the server first, so a step comes a moment after the page.
		await stillFor(offer, 800);

		const covered = await page.evaluate(() => {
			const step = document.querySelector('[data-guide-step]')?.getBoundingClientRect();
			const said = [...document.querySelectorAll('[aria-label="Models"] :is(p, li, button)')];
			if (said.length < 4) return `only ${said.length} parts of the offer found`;
			if (!step) return 0;
			return Math.max(
				0,
				...said.map((one) => {
					const box = one.getBoundingClientRect();
					const high = Math.min(step.bottom, box.bottom) - Math.max(step.top, box.top);
					return high > 0 ? Math.round(Math.min(step.right, box.right) - step.left) : 0;
				})
			);
		});
		expect(covered, 'the step covers this many px of the offer').toBe(0);

		await page.getByRole('button', { name: 'Not now' }).click();
		await expect(offer).toBeHidden();
		await expect(page.getByRole('dialog', { name: 'Add files here' })).toBeVisible();
	});
}

test('the warning on setup starts every line beside its icon', async ({ page }) => {
	await page.route('**/api/auth/status', (route) => route.fulfill({ json: { needs_setup: true } }));
	await page.goto('/setup');
	const note = page.locator('.note.caution');
	await expect(note).toBeVisible();
	const lines = await note.evaluate((one) => {
		const range = document.createRange();
		range.selectNodeContents(one.querySelector('span:last-child')!);
		return [...range.getClientRects()].map((box) => Math.round(box.left));
	});
	expect(lines.length).toBeGreaterThan(1);
	expect(new Set(lines).size, `the lines start at ${lines.join(', ')}`).toBe(1);
});
