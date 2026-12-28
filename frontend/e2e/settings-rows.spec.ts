import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { stillFor } from './settled';

/* Where the parts of a settings row stand, measured from the drawn boxes. */

async function open(page: Page, section: string) {
	await page.goto(`/settings/${section}`);
	const body = page.locator('.section-body').first();
	await expect(body.locator('.ruled-row').first()).toBeVisible();
	await expect(body.locator('.bone, [aria-busy="true"]')).toHaveCount(0);
	await stillFor(body, 400);
	return body;
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1600, height: 1000 });
});

for (const width of [2286, 420]) {
	test(`a row's fold stands under its words and after its control at ${width}`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 1000 });
		const body = await open(page, 'playback');
		const rows = await body.evaluate((pane) =>
			[...pane.querySelectorAll('.ruled-row')]
				.filter((row) => row.querySelector('summary'))
				.map((row) => {
					const box = (what: string) => row.querySelector(what)!.getBoundingClientRect();
					const [named, control, fold] = [box('.named'), box('.control'), box('details')];
					const stops = [...row.querySelectorAll('button, input, summary')];
					return {
						name: row.querySelector('.name')!.textContent,
						last: stops.at(-1)!.tagName,
						starts: Math.round(fold.left - named.left),
						under: Math.round(fold.top - named.bottom),
						control: Math.round(control.top - named.top),
						after: Math.round(fold.top - control.bottom)
					};
				})
		);
		expect(rows.length).toBeGreaterThanOrEqual(9);
		for (const row of rows) {
			expect(row.last, `Tab reaches the fold of ${row.name} before its control`).toBe('SUMMARY');
			expect(row.starts, row.name!).toBe(0);
			if (width === 420) {
				expect(row.after, `the fold of ${row.name} is over its control`).toBeGreaterThan(0);
			} else {
				expect(row.under, `the fold of ${row.name} left its words`).toBe(8);
				expect(row.control, `the control of ${row.name} left its name's line`).toBe(0);
			}
		}
	});

	test(`the four numbers of backups kept are one width at ${width}`, async ({ page }) => {
		await page.setViewportSize({ width, height: 1000 });
		const body = await open(page, 'backup');
		const boxes = body.locator('.number');
		await expect(boxes).toHaveCount(4);
		const widths = await boxes.evaluateAll((all) =>
			all.map((one) => Math.round(one.getBoundingClientRect().width * 10) / 10)
		);
		expect(new Set(widths).size, widths.join(', ')).toBe(1);
	});
}

test('a row whose one control is a switch is all of it that press on a phone', async ({ page }) => {
	await page.setViewportSize({ width: 420, height: 1000 });
	const body = await open(page, 'playback');
	const rows = await body.evaluate((pane) =>
		[...pane.querySelectorAll('.ruled-row')]
			.filter((row) => {
				const presses = [...row.querySelectorAll('.control button')];
				return presses.length === 1 && presses[0].matches('.switch');
			})
			.map((row) => {
				row.scrollIntoView({ block: 'center' });
				const [whole, named, turn] = [
					row,
					row.querySelector('.named')!,
					row.querySelector('.switch')!
				].map((one) => one.getBoundingClientRect());
				const words = row.querySelector('.name')!.getBoundingClientRect();
				const at = (x: number, y: number) => document.elementFromPoint(x, y);
				const fold = row.querySelector('summary');
				const folded = fold?.getBoundingClientRect();
				return {
					name: row.querySelector('.name')!.textContent!.trim(),
					beside: turn.left >= named.right,
					level: turn.top < named.bottom && turn.bottom > named.top,
					end: Math.round(whole.right - turn.right),
					onName: at(words.left + 4, words.top + words.height / 2)?.closest('.switch') !== null,
					between: at((named.right + turn.left) / 2, named.top + 4)?.closest('.switch') !== null,
					onFold:
						!fold || !folded
							? true
							: fold.contains(at(folded.left + 8, folded.top + folded.height / 2))
				};
			})
	);
	expect(rows.length).toBeGreaterThanOrEqual(3);
	expect(new Set(rows.map((row) => row.end)).size, 'the switches stand at different edges').toBe(1);
	for (const { name, end, ...row } of rows) {
		expect(end, `${name}: the switch is off the row's end`).toBeLessThanOrEqual(16);
		expect(row, name).toEqual({
			beside: true,
			level: true,
			onName: true,
			between: true,
			onFold: true
		});
	}
});

for (const width of [1600, 900, 420]) {
	test(`the download folder not set is said whole at ${width}`, async ({ page }) => {
		await page.setViewportSize({ width, height: 1000 });
		const body = await open(page, 'downloads');
		const said = body.locator('.folder.unset .ui-select-value');
		await expect(said).toHaveText('Not set, so each download asks');
		expect(await said.evaluate((one) => one.scrollWidth - one.clientWidth)).toBeLessThanOrEqual(0);
	});
}

test('a slider with no help stands level with its name', async ({ page }) => {
	const body = await open(page, 'performance');
	await body.locator('[id="performance.concurrency"] .control button').click();
	const row = page.locator('[id="faces.core_share"]');
	await expect(row).toBeVisible();
	await stillFor(row, 400);
	const apart = await row.evaluate((one) => {
		const middle = (what: string) => {
			const box = one.querySelector(what)!.getBoundingClientRect();
			return box.top + box.height / 2;
		};
		return Math.abs(middle('input[type="range"]') - middle('.name'));
	});
	expect(apart, 'the slider is off its name by this many px').toBeLessThanOrEqual(2);
});

for (const [section, note] of [
	['users', 'New guest'],
	['sites', 'Tunnels']
] as const) {
	test(`the note after the fold on ${section} stands clear of it`, async ({ page }) => {
		const body = await open(page, section);
		const gaps = await body.evaluate((pane) =>
			[...pane.querySelectorAll('details.more + .note')].map((one) =>
				Math.round(
					one.getBoundingClientRect().top -
						one.previousElementSibling!.getBoundingClientRect().bottom
				)
			)
		);
		expect(gaps.length, `no note after the fold under ${note}`).toBeGreaterThan(0);
		for (const gap of gaps) expect(gap).toBeGreaterThanOrEqual(8);
	});
}
