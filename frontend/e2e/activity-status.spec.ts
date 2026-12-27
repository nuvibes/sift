import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { reread } from './routes';
import { settled } from './settled';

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
			const answer = await reread(route);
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
			const answer = await reread(route);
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
	await settled(page.locator('body'));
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

/* The longest answer of each kind Time left can give, and the longest state. */
const LONGEST: Record<string, object> = {
	scan: { quick_seconds: 20 * 60, slow_seconds: 1000 * 86_400 },
	generate: { quick_seconds: 45 * 60, slow_seconds: 47 * 3600, for_task: PACE },
	fingerprint: { quick_seconds: null, slow_seconds: null, time_unknown: PACE },
	semantic: { reason: 'Blocked: less than 5.0 GB free on the disk Sift works on.' }
};

for (const width of [1920, 2286]) {
	test(`every Time left stands on one line and no state is cut at ${width} px`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 1000 });
		await signInAsAdmin(page);
		await page.route(
			(url) => url.pathname === '/api/jobs',
			async (route) => {
				const answer = await reread(route);
				const body = await answer.json();
				for (const [family, words] of Object.entries(LONGEST)) {
					if (!body.families[family]) continue;
					const still = { on: true, ready: true, outstanding: 5, running: 1, time_unknown: null };
					body.families[family] = { ...body.families[family], ...still, reason: null, ...words };
				}
				await route.fulfill({
					response: answer,
					json: { ...body, stepping_back: true, turbo_mode: false }
				});
			}
		);
		await page.goto('/settings/tasks?show=now');
		await expect(page.locator('.pass-eta', { hasText: '1,000 days, slower' })).toBeVisible();
		// The sheet done arriving; an In progress mark turns for good.
		await page.waitForFunction(() =>
			document
				.getAnimations()
				.every((one) => one.effect?.getComputedTiming().iterations === Infinity)
		);

		const { wrapped, cut } = await page.evaluate(() => {
			const lines = (el: Element) => {
				const range = document.createRange();
				range.selectNodeContents(el);
				return new Set([...range.getClientRects()].map((box) => Math.round(box.top))).size;
			};
			const said = (el: Element) => el.textContent!.trim();
			return {
				wrapped: [...document.querySelectorAll('.pass-eta')]
					.filter((el) => lines(el) > 1)
					.map(said),
				cut: [...document.querySelectorAll('.now-cell .word')]
					.filter((el) => el.scrollWidth > el.clientWidth)
					.map(said)
			};
		});
		expect(wrapped).toEqual([]);
		expect(cut).toEqual([]);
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

for (const width of [2286, 1100]) {
	test(`a row's presses stand clear of its status at ${width} px`, async ({ page }) => {
		await page.setViewportSize({ width, height: 1200 });
		await signInAsAdmin(page);
		await page.route(
			(url) => url.pathname === '/api/jobs',
			async (route) => {
				const answer = await reread(route);
				const body = await answer.json();
				const still = { on: true, ready: true, outstanding: 5, paused: false, reason: null };
				const { generate, semantic } = body.families;
				body.families.generate = { ...generate, ...still, paused: true, left_out: 14 };
				body.families.semantic = {
					...semantic,
					...still,
					reason: 'Blocked: less than 5.0 GB free on the disk Sift works on.'
				};
				await route.fulfill({ response: answer, json: body });
			}
		);
		await page.route(
			(url) => url.pathname === '/api/importing/build',
			async (route) => {
				const answer = await reread(route);
				const sheet = await answer.json();
				sheet.rows = (sheet.rows ?? []).map((row: { key: string }) => ({ ...row, cannot: 14 }));
				await route.fulfill({ response: answer, json: sheet });
			}
		);
		await page.goto('/settings/tasks?show=now');
		await expect(page.locator('.now-cell', { hasText: 'files failed' }).first()).toBeVisible();
		await expect(page.locator('.now-cell', { hasText: 'Blocked: less' }).first()).toBeVisible();
		await page.waitForFunction(() =>
			document
				.getAnimations()
				.every((one) => one.effect?.getComputedTiming().iterations === Infinity)
		);

		const rows = await page.evaluate(() =>
			[...document.querySelectorAll('.row.columned')]
				.filter((row) => row.querySelector('.now-cell') && row.querySelector('.actions button'))
				.map((row) => {
					const chips = [...row.querySelectorAll('.now-cell > *')];
					const ends = chips.map((one) => one.getBoundingClientRect().right);
					const name = row.querySelector('.pass-title')!;
					return {
						name: name.textContent!.trim(),
						spill: Math.round(
							(name.closest('.pass-named') ?? name).getBoundingClientRect().right -
								name.closest('.cell')!.getBoundingClientRect().right
						),
						status: Math.round(Math.max(...ends)),
						actions: Math.round(row.querySelector('.actions')!.getBoundingClientRect().left)
					};
				})
		);
		expect(rows.length).toBeGreaterThan(2);
		for (const row of rows) {
			expect(row.actions, `${row.name}: the presses stand over the status`).toBeGreaterThanOrEqual(
				row.status
			);
			expect(row.spill, `${row.name}: the name runs past its cell`).toBeLessThanOrEqual(0);
		}
	});
}

test('a task card on a narrow window keeps its presses off its words', async ({ page }) => {
	await page.setViewportSize({ width: 420, height: 900 });
	await signInAsAdmin(page);
	await page.route(
		(url) => url.pathname === '/api/jobs',
		async (route) => {
			const answer = await reread(route);
			const body = await answer.json();
			const failed = {
				id: 'failed-one',
				type: 'thumbnail',
				name: 'Create previews',
				state: 'failed',
				attempts: 3,
				max_attempts: 3,
				created_at: Date.now(),
				updated_at: Date.now(),
				error: 'held open',
				note: null,
				parent_id: null,
				position: null,
				progress: null,
				run_after: null,
				subject: 'a holiday by the sea at sunset.mp4',
				subject_id: null,
				steps: null,
				names: null,
				waits_for_password: false,
				reason:
					'The file could not be opened because another program on this computer is holding it open.'
			};
			await route.fulfill({ response: answer, json: { ...body, jobs: [failed] } });
		}
	);
	await page.goto('/settings/tasks?show=now');
	const queue = page.getByRole('list', { name: 'Activity' });
	const row = queue.locator('.row', { has: page.locator('.card') }).first();
	await row.hover();
	const press = row.getByRole('button', { name: /^Try again/ });
	await expect(press).toBeVisible();
	const [card, button] = [await row.locator('.card').boundingBox(), await press.boundingBox()];
	expect(card!.x + card!.width).toBeLessThanOrEqual(button!.x + 1);
});
