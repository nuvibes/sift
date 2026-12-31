import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { reread } from './routes';
import { settled } from './settled';

/* Tasks and Activity is one table at every width: a state stands at one x in every group, no
 * words run under the next cell or past the row, and every press is reached by the keyboard and by
 * a finger. The longest words are put into the server's own answer; the rest is the real screen. */

const WIDTHS = [2286, 1100, 420];

/** What holds a task, as the server's record says it. */
const heldBy = (by: string, over: object = {}) => ({
	state: 'held',
	held: { by, opens: null, tasks: [], room: null, ...over },
	...{ later: null, ends: null }
});
const working = (quick: number | null, slow: number | null, unknown: string | null = null) => ({
	...{ state: 'working', held: null, later: null, running: 1 },
	left: { queued: 123_456, coming: 0, on_request: 9000 },
	...{ ends: { quick, slow, unknown }, done: 123_456, total: 255_912 }
});
const SETTLING = {
	at: 4_000_000_000,
	why: 'settling',
	said: 'Waiting for changes to the library to finish.',
	folders: []
};

/* The longest answer of each kind a row can give. */
const FAMILIES: Record<string, object> = {
	scan: working(45 * 60, 47 * 3600),
	generate: { ...heldBy('window', { opens: '23:00' }), refused: { thumbnails: 5 } },
	fingerprint: working(null, null, 'counting'),
	identify: {
		state: 'cannot_run',
		problem:
			'Sift needs the recognition models. Download them in Settings > Faces to run this task.'
	},
	semantic: heldBy('no_room', { room: '5.0 GB' })
};

const run = (id: string, over: object) => ({
	...{ id, type: 'dedup_scan', name: 'Suggest People from your folders', state: 'queued' },
	...{ attempts: 0, max_attempts: 3, created_at: 1_700_000_000, updated_at: 1_700_000_000 },
	...{ error: null, note: null, parent_id: null, position: null, progress: 0, run_after: null },
	...{ subject: null, subject_id: null, steps: null, names: null, waits_for_password: false },
	...{ reason: null, ending: null, later: null },
	...over
});
const RUNS = [
	run('waits', { later: SETTLING }),
	run('ended', { state: 'done', attempts: 2, subject: 'sunset_over_the_harbor_wall.mp4' }),
	// Names and notes with nowhere to break stay in their own room.
	run('long', { state: 'done', subject: `${'harbor'.repeat(20)}.mp4` }),
	run('failed', {
		state: 'failed',
		subject: 'a holiday by the sea at sunset.mp4',
		reason: 'The file could not be opened because another program on this computer holds it open.'
	}),
	run('steps', {
		...{ state: 'running', subject: 'made-a', progress: 0.2 },
		steps: {
			...{ count: 219_848, by_state: { done: 97, queued: 911 }, at_least: false, cap: 1000 },
			...{ state: 'running', subject: null, subject_id: null, failure: null }
		}
	})
];

async function longWords(page: Page): Promise<void> {
	await page.route(
		(url) => url.pathname === '/api/jobs',
		async (route) => {
			const answer = await reread(route);
			const body = await answer.json();
			for (const [key, facts] of Object.entries(FAMILIES)) {
				const one = body.families?.[key];
				if (one) one.record = { ...one.record, ...facts };
			}
			for (const one of body.housekeeping.slice(0, 2))
				one.record = { ...one.record, state: 'later', later: SETTLING, waiting: 1 };
			await route.fulfill({
				response: answer,
				json: {
					...{ ...body, jobs: RUNS, total: RUNS.length },
					tallies: { queued: 1, running: 1, failed: 1, done: 2, all: 5 },
					runs: { unfinished: 2, paused: 0, to_pause: 2 }
				}
			});
		}
	);
}

const TABLE = '[role="table"][aria-label="Tasks"]';

async function open(page: Page, width: number): Promise<void> {
	await page.setViewportSize({ width, height: 1000 });
	await signInAsAdmin(page);
	await longWords(page);
	await page.goto('/settings/tasks');
	await expect(
		page.locator(`${TABLE} [data-task-row="Scan"] .badge`, { hasText: 'In progress' })
	).toBeVisible();
	await expect(page.getByRole('table', { name: 'Task Queue' })).toBeVisible();
	await settled(page.locator('body'));
}

// The screen refetches on its own, so a late answer can still be in a handler when the test ends.
test.afterEach(async ({ page }) => {
	await page.unrouteAll({ behavior: 'ignoreErrors' });
});

for (const width of WIDTHS) {
	test(`a state stands at one x in every group, and no words on another, at ${width} px`, async ({
		page
	}) => {
		await open(page, width);
		// Every row open, so its sentences and its parts are measured too.
		const folded = page.locator('.caret [aria-expanded="false"]');
		while ((await folded.count()) > 0) await folded.first().click();
		await settled(page.locator('body'));

		const { chips, faults, rows } = await page.evaluate(() => {
			const drawn = (el: Element) => {
				// Its words, not its box: a name that wraps leaves its box as wide as the whole line.
				const range = document.createRange();
				const boxes: DOMRect[] = [];
				const words = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
				while (words.nextNode()) {
					range.selectNodeContents(words.currentNode);
					boxes.push(...[...range.getClientRects()].filter((box) => box.width > 0));
				}
				if (boxes.length === 0) return el.getBoundingClientRect();
				const left = Math.min(...boxes.map((box) => box.left));
				const top = Math.min(...boxes.map((box) => box.top));
				const right = Math.max(...boxes.map((box) => box.right));
				const bottom = Math.max(...boxes.map((box) => box.bottom));
				return new DOMRect(left, top, right - left, bottom - top);
			};
			const said = (el: Element) => el.textContent!.replace(/\s+/g, ' ').trim();
			const found: string[] = [];
			const all = [...document.querySelectorAll('.task-row')];
			for (const row of all) {
				const edge = row.getBoundingClientRect().right;
				const cells = [...row.children]
					.filter((cell) => said(cell) && getComputedStyle(cell).display !== 'none')
					// The bar has a line of its own on a phone: what is measured is the words.
					.map((cell) => cell.querySelector('.figure') ?? cell)
					.map((cell) => ({ said: said(cell), box: drawn(cell) }));
				for (const [at, one] of cells.entries()) {
					if (one.box.right > edge + 1) found.push(`past the row: ${one.said}`);
					for (const other of cells.slice(at + 1)) {
						const across =
							Math.min(one.box.right, other.box.right) - Math.max(one.box.left, other.box.left);
						const down =
							Math.min(one.box.bottom, other.box.bottom) - Math.max(one.box.top, other.box.top);
						if (across > 1 && down > 1) found.push(`${one.said} is on ${other.said}`);
					}
				}
			}
			for (const word of document.querySelectorAll('.task-row .word'))
				if (word.scrollWidth > word.clientWidth) found.push(`cut: ${said(word)}`);
			for (const detail of document.querySelectorAll('.detail'))
				if (drawn(detail).right > detail.getBoundingClientRect().right + 1)
					found.push(`past the table: ${said(detail)}`);
			return {
				rows: all.length,
				faults: found,
				chips: [
					...new Set(
						all
							.filter((row) => !row.classList.contains('part'))
							.flatMap((row) => row.querySelector('.state .badge') ?? [])
							.map((chip) => Math.round(chip.getBoundingClientRect().left))
					)
				]
			};
		});
		expect(rows).toBeGreaterThan(15);
		expect(faults).toEqual([]);
		expect(chips, 'the states start at several x').toHaveLength(1);
	});
}

test('a row is one line whatever its state, and its figures end at one x', async ({ page }) => {
	await open(page, 2286);
	const { heights, ends, bars, lines } = await page.evaluate(() => {
		const rows = [
			...document.querySelectorAll('[role="table"][aria-label="Tasks"] .task-row:not(.part)')
		];
		const boxes = (part: string) =>
			rows
				.flatMap((row) => row.querySelector(part) ?? [])
				.map((one) => one.getBoundingClientRect());
		return {
			heights: [...new Set(rows.map((row) => Math.round(row.getBoundingClientRect().height)))],
			ends: [...new Set(boxes('.figure').map((box) => Math.round(box.right)))],
			bars: [...new Set(boxes('.bar').map((box) => Math.round(box.width)))],
			lines: [...new Set(boxes('.figure').map((box) => Math.round(box.height)))]
		};
	});
	expect(heights).toHaveLength(1);
	expect(ends).toHaveLength(1);
	expect(bars, 'a full bar is as long on every row').toHaveLength(1);
	expect(lines, 'a count wraps').toHaveLength(1);
});

for (const width of [1100, 800]) {
	test(`a count keeps its line, and a name its room, at ${width} px`, async ({ page }) => {
		await open(page, width);
		const found = await page.evaluate(() =>
			[...document.querySelectorAll('[role="table"][aria-label="Tasks"] .task-row:not(.part)')].map(
				(row) => ({
					tall: Math.round(row.getBoundingClientRect().height),
					lines: [...row.querySelectorAll('.figure')].map(
						(one) => one.getClientRects().length * Math.round(one.getBoundingClientRect().height)
					)
				})
			)
		);
		expect(Math.max(...found.map((one) => one.tall))).toBeLessThan(90);
		expect(Math.max(...found.flatMap((one) => one.lines))).toBeLessThan(24);
	});
}

test('the four presses over the page are two equal columns on a phone', async ({ page }) => {
	await open(page, 420);
	const boxes = await page.locator('.four button').evaluateAll((all) =>
		all.map((one) => {
			const { x, width } = one.getBoundingClientRect();
			return { x: Math.round(x), width: Math.round(width) };
		})
	);
	expect(boxes).toHaveLength(4);
	expect(new Set(boxes.map((one) => one.width)).size).toBe(1);
	expect(new Set(boxes.map((one) => one.x)).size).toBe(2);
});

for (const width of [2286, 1100]) {
	test(`the keyboard reaches a row's every press at ${width} px`, async ({ page }) => {
		await open(page, width);
		const row = page.locator(`${TABLE} [data-task-row="Scan"]`);
		await row.locator('.caret button').focus();
		const reached: string[] = [];
		for (let at = 0; at < 4; at += 1) {
			await page.keyboard.press('Tab');
			const focused = page.locator(':focus');
			await expect(focused, 'a press reached is one that is seen').toBeInViewport();
			reached.push((await focused.getAttribute('aria-label')) ?? '');
		}
		expect(reached).toEqual(['About Scan', 'Pause: Scan', 'Cancel: Scan', 'More for Scan']);
		await page.keyboard.press('Enter');
		await expect(page.getByRole('menuitem', { name: 'Run now' })).toBeVisible();
	});
}

test("the mark after a task's name says what it does, to a pointer", async ({ page }) => {
	await open(page, 2286);
	await page.getByRole('button', { name: 'About Scan' }).hover();
	await expect(page.getByText('Finds new, changed and deleted files')).toBeVisible();
});

test.describe('on a phone', () => {
	test.use({ hasTouch: true, isMobile: true });

	test('a finger reaches every press, and what a task does', async ({ page }) => {
		await open(page, 420);
		await page.getByRole('button', { name: 'About Scan' }).tap();
		await expect(page.getByText('Finds new, changed and deleted files')).toBeVisible();

		await page.getByRole('button', { name: 'More for Scan', exact: true }).tap();
		for (const name of ['Run now', 'Pause', 'Cancel', 'When to run']) {
			const item = page.getByRole('menuitem', { name, exact: true });
			await expect(item).toBeVisible();
			expect((await item.boundingBox())!.height, `${name} is too small`).toBeGreaterThanOrEqual(44);
		}
		await page.keyboard.press('Escape');

		for (const name of [/^Run all/, /^Pause all/, /^Resume all/, /^Cancel all/]) {
			const press = page.getByRole('button', { name });
			expect((await press.boundingBox())!.height).toBeGreaterThanOrEqual(44);
		}
	});
});

for (const width of WIDTHS) {
	test(`Cancel all asks over the runs it ends at ${width} px`, async ({ page }) => {
		await open(page, width);
		await page.getByRole('button', { name: /^Cancel all/ }).click();
		const asked = page.getByRole('alertdialog');
		await expect(asked.getByText('Cancel all 2 runs?')).toBeVisible();
		await expect(asked.getByRole('list', { name: 'The runs this cancels' })).toContainText(
			'made-a'
		);
		await settled(asked);
		const box = (await asked.boundingBox())!;
		expect(box.x).toBeGreaterThanOrEqual(0);
		expect(box.x + box.width).toBeLessThanOrEqual(width);
		await asked.getByRole('button', { name: 'Keep running' }).click();
		await expect(asked).toBeHidden();
	});
}
