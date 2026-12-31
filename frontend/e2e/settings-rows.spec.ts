import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { rewrite } from './routes';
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

/* A row's short fact beside its name, where the row says more under its help. */
for (const width of [2286, 420]) {
	test(`the count of failed sign-ins stands on its name's line at ${width}`, async ({ page }) => {
		await page.setViewportSize({ width, height: 1000 });
		await page.route('**/api/auth/failed', (route) =>
			route.fulfill({
				json: { tries: 1, outside: 1, password_right: 1, last_at: 1_760_000_000, outside_hours: [] }
			})
		);
		await open(page, 'privacy');
		const row = page.locator('.ruled-row', { has: page.getByText('Failed sign-ins') });
		await expect(row.locator('.caution')).toBeVisible();
		const [name, fact, words] = await Promise.all(
			['.name', '.fact', '.named'].map((part) => row.locator(part).first().boundingBox())
		);
		expect(Math.abs(fact!.y - name!.y)).toBeLessThanOrEqual(8);
		expect(fact!.x).toBeGreaterThanOrEqual(words!.x + words!.width);
	});
}

for (const [width, pane, least] of [
	[2286, 'playback', 9],
	[420, 'playback', 9],
	[2286, 'maintenance', 3],
	[420, 'maintenance', 3]
] as const) {
	test(`a row's fold stands under its words and after its control on ${pane} at ${width}`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 1000 });
		const body = await open(page, pane);
		const rows = await body.evaluate((pane) =>
			[...pane.querySelectorAll('.ruled-row')]
				.filter((row) => row.querySelector('.fold'))
				.map((row) => {
					const box = (what: string) => row.querySelector(what)!.getBoundingClientRect();
					const [named, control, fold] = [box('.named'), box('.control'), box('.fold > *')];
					const stops = [...row.querySelectorAll('button, input, summary')];
					const switched = row.querySelector('.control .switch') !== null;
					return {
						name: row.querySelector('.name')!.textContent,
						last: stops.at(-1)!.closest('.fold') !== null,
						starts: Math.round(fold.left - named.left),
						under: Math.round(fold.top - named.bottom),
						control: Math.round(control.top - named.top),
						/* On a phone: a press on the name's line, before a switch and over any other control. */
						beside: fold.left >= named.right,
						clear: switched ? fold.right <= control.left : fold.top < control.top,
						press: Math.round(Math.min(fold.width, fold.height))
					};
				})
		);
		expect(rows.length).toBeGreaterThanOrEqual(least);
		for (const row of rows) {
			expect(row.last, `Tab reaches the fold of ${row.name} before its control`).toBe(true);
			if (width === 420) {
				expect(row.beside, `the press of ${row.name} is on its words`).toBe(true);
				expect(row.clear, `the press of ${row.name} is on its control`).toBe(true);
				expect(row.press, row.name!).toBeGreaterThanOrEqual(48);
			} else {
				expect(row.starts, row.name!).toBe(0);
				expect(row.under, `the fold of ${row.name} left its words`).toBe(8);
				expect(row.control, `the control of ${row.name} left its name's line`).toBe(0);
			}
		}
	});
}

for (const width of [2286, 420]) {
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

for (const [section, key, said] of [
	['backup', 'backup.folder', 'Default folder'],
	['general', 'general.new_library_folder', 'In the libraries folder']
]) {
	test(`with no folder chosen, the ${section} row says where it is, whole`, async ({ page }) => {
		await page.setViewportSize({ width: 420, height: 1000 });
		const body = await open(page, section);
		const row = body.locator(`[id="${key}"]`);
		const words = row.getByText(said, { exact: true });
		await expect(words).toBeVisible();
		const { cut, past } = await words.evaluate((one) => {
			const range = document.createRange();
			range.selectNodeContents(one);
			const read = range.getBoundingClientRect();
			const room = one.closest('.control')!.getBoundingClientRect();
			const press = one.closest('.control')!.querySelector('button')!.getBoundingClientRect();
			// The room is the words' own box or any box about them that hides what leaves it.
			let hides = room;
			for (let at: Element | null = one; at && !at.matches('.control'); at = at.parentElement)
				if (getComputedStyle(at).overflowX !== 'visible') hides = at.getBoundingClientRect();
			return {
				cut: Math.round(Math.max(read.right - hides.right, hides.left - read.left)),
				past: Math.round(press.right - room.right)
			};
		});
		expect(cut, 'the sentence is cut').toBeLessThanOrEqual(0);
		expect(past, 'the press leaves its column').toBeLessThanOrEqual(0);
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
				const fold = row.querySelector('.fold button');
				const folded = fold?.getBoundingClientRect();
				return {
					name: row.querySelector('.name')!.textContent!.trim(),
					beside: turn.left >= named.right,
					level: turn.top < named.bottom && turn.bottom > named.top,
					end: Math.round(whole.right - turn.right),
					onName: at(words.left + 4, words.top + words.height / 2)?.closest('.switch') !== null,
					between: at(named.right - 2, named.top + 4)?.closest('.switch') !== null,
					onFold:
						!fold || !folded
							? true
							: fold.contains(at(folded.left + folded.width / 2, folded.top + folded.height / 2))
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
		await expect(said).toHaveText('Not set. Choose a folder for each download.');
		expect(await said.evaluate((one) => one.scrollWidth - one.clientWidth)).toBeLessThanOrEqual(0);
	});
}

for (const width of [2286, 420]) {
	test(`a long folder chosen is read whole at ${width}`, async ({ page }) => {
		const chosen =
			'D:\\Kept on the second drive\\copies-of-everything-sift-knows-made-every-night\\newest';
		await page.route('**/backup/schedule', (route) =>
			rewrite<{ folder: string }>(route, (view) => {
				view.folder = chosen;
			})
		);
		await page.setViewportSize({ width, height: 1000 });
		const body = await open(page, 'backup');
		const said = body.locator('[id="backup.folder"]').getByText(chosen, { exact: true });
		await expect(said).toBeVisible();
		const { cut, past } = await said.evaluate((one) => {
			const range = document.createRange();
			range.selectNodeContents(one);
			const read = range.getBoundingClientRect();
			const control = one.closest('.control')!;
			const room = control.getBoundingClientRect();
			// The room is the column, or any box about the words that hides what leaves it.
			let hides = room;
			for (let at: Element = one; at !== control; at = at.parentElement!)
				if (getComputedStyle(at).overflowX !== 'visible') hides = at.getBoundingClientRect();
			const presses = [...control.querySelectorAll('button')];
			return {
				cut: Math.round(Math.max(read.right - hides.right, hides.left - read.left)),
				past: Math.max(
					...presses.map((press) => Math.round(press.getBoundingClientRect().right - room.right))
				)
			};
		});
		expect(cut, 'the folder is cut').toBeLessThanOrEqual(0);
		expect(past, 'a press leaves its column').toBeLessThanOrEqual(0);
	});
}

for (const width of [2286, 420]) {
	test(`a ceiling is Automatic, then Manual, inside its column at ${width}`, async ({ page }) => {
		await page.setViewportSize({ width, height: 1000 });
		const body = await open(page, 'performance');
		await body.locator('[id="performance.concurrency"] .control button').click();
		const row = page.locator('[id="performance.worker_count"]');
		const number = row.locator('.control input');
		await expect(number).toBeDisabled();
		const inUse = await number.inputValue();
		expect(Number(inUse)).toBeGreaterThan(0);
		const inside = async () => {
			await stillFor(row, 400);
			return row.evaluate((one) => {
				const room = one.querySelector('.control')!.getBoundingClientRect();
				const parts = [...one.querySelectorAll('.control :is(input, .ui-select)')];
				return parts.every((part) => {
					const box = part.getBoundingClientRect();
					return box.width > 0 && box.left >= room.left - 1 && box.right <= room.right + 1;
				});
			});
		};
		expect(await inside()).toBe(true);
		await row.locator('.ui-select').click();
		await page.getByRole('option', { name: 'Manual' }).click();
		await expect(number).toBeEnabled();
		await expect(number).toHaveValue(inUse);
		expect(await inside()).toBe(true);
		await row.locator('.ui-select').click();
		await page.getByRole('option', { name: 'Automatic' }).click();
		await expect(number).toBeDisabled();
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
