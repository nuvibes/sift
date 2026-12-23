import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

/* The Status column of Tasks and Activity holds its longest words: the state and its failed
 * chip stay inside the cell (the chip goes under the state where both do not fit), and the line
 * on what sets a pass's pace starts under Progress, never under the task's name. The longest words
 * are put into the server's own answer; everything else is the real screen. */

const LONG_STATE = '94 waiting, runs as files are imported';
const PAUSED = 'Paused while Sift runs the benchmark';
const PACE = 'Calculating: counting the files in your library';

async function longWords(page: Page): Promise<void> {
	await page.route(
		(url) => url.pathname === '/api/jobs',
		async (route) => {
			const answer = await route.fetch();
			const body = await answer.json();
			const families = body.families ?? {};
			// Two passes that can run on a new install: one long state with its pace line, one paused.
			const [first, second] = ['generate', 'scan'].filter((one) => families[one]);
			if (first) families[first] = { ...families[first], reason: LONG_STATE, pace: PACE };
			if (second) families[second] = { ...families[second], reason: PAUSED };
			await route.fulfill({ response: answer, json: body });
		}
	);
	await page.route(
		(url) => url.pathname === '/api/importing/build',
		async (route) => {
			const answer = await route.fetch();
			const sheet = await answer.json();
			sheet.rows = (sheet.rows ?? []).map((row: { key: string }) => ({ ...row, cannot: 5 }));
			await route.fulfill({ response: answer, json: sheet });
		}
	);
}

// The screen refetches on its own, so a late answer can still be in a handler when the test ends.
test.afterEach(async ({ page }) => {
	await page.unrouteAll({ behavior: 'ignoreErrors' });
});

type Box = { left: number; right: number };

/** The screen with every long word on it and the Settings sheet done arriving, since a sheet still
 *  scaling in measures every box short. */
async function drawn(page: Page): Promise<void> {
	await page.goto('/settings/tasks?show=now');
	await expect(page.locator('.now-cell', { hasText: LONG_STATE }).first()).toBeVisible();
	await expect(page.locator('.now-cell', { hasText: 'files failed' }).first()).toBeVisible();
	await page.waitForFunction(() => document.getAnimations().length === 0);
}

for (const width of [1100, 1600]) {
	test(`the Status column keeps its words inside it at ${width} px`, async ({ page }) => {
		await page.setViewportSize({ width, height: 900 });
		await signInAsAdmin(page);
		await longWords(page);
		await drawn(page);
		await expect(page.locator('.pass-pace', { hasText: PACE }).first()).toBeVisible();

		const measured = await page.evaluate(() => {
			const box = (el: Element): Box => {
				const r = el.getBoundingClientRect();
				return { left: Math.round(r.left), right: Math.round(r.right) };
			};
			return [...document.querySelectorAll('.now-cell')].map((cell) => {
				const row = cell.closest('.line') ?? cell.parentElement!;
				const pace = row.querySelector('.pass-pace');
				// The task's name, then its Progress.
				const progress = row.querySelectorAll('.cell')[1];
				return {
					cell: box(cell),
					parts: [...cell.children].map(box),
					pace: pace ? box(pace) : null,
					progress: progress ? box(progress) : null
				};
			});
		});
		expect(measured.length).toBeGreaterThan(0);
		for (const one of measured) {
			for (const part of one.parts) {
				expect(part.right, 'a chip runs past the Status cell').toBeLessThanOrEqual(
					one.cell.right + 1
				);
				expect(part.left).toBeGreaterThanOrEqual(one.cell.left - 1);
			}
			if (one.pace) {
				expect(one.pace.left, 'the pace line starts where Progress does').toBe(one.progress?.left);
			}
		}
	});
}

test('a phone draws the same words as cards, inside the screen', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await signInAsAdmin(page);
	await longWords(page);
	await drawn(page);

	const past = await page.evaluate(
		() =>
			[...document.querySelectorAll('.now-cell, .now-cell > *, .pass-pace')].filter(
				(el) => el.getBoundingClientRect().right > document.documentElement.clientWidth + 1
			).length
	);
	expect(past, 'something is drawn past the right edge').toBe(0);
});
