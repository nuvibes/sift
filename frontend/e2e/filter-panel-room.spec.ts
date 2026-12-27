import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { stillFor } from './settled';

/* The Filter panel and the bar's chips at small sizes, and what the panel says over the wall it
 * covers, measured from the drawn boxes. Every count is a made-up one. */

type Problem = { field: string; value: string; reason: string; kind: string };

const DOWN = Array.from({ length: 12 }, (_, at) => ({ value: `word ${at + 1}`, count: 20 - at }));
const CAP = 'A search holds up to 32 filters, so remove one to add another.';

async function counts(page: Page, problems: (asked: URL) => Problem[] = () => []): Promise<void> {
	await page.route('**/api/assets/facets/columns*', (route) => {
		const asked = new URL(route.request().url());
		const found = problems(asked);
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				columns: asked.searchParams
					.getAll('facet')
					.map((facet) => ({ facet, values: DOWN, problems: found }))
			})
		});
	});
}

async function openPanel(page: Page): Promise<void> {
	const press = page.getByRole('button', { name: 'Filter', exact: true });
	await expect(press).toBeVisible();
	// A second page of one test finds the panel as the first left it: a press would shut it.
	await page.waitForTimeout(500);
	if ((await page.locator('.panel-slot .column').count()) === 0) await press.click();
	await expect(page.locator('.panel-slot .column').first()).toBeVisible();
	await stillFor(page.locator('.panel-slot'), 400);
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
});

for (const [width, height] of [
	[1280, 460],
	[820, 900]
]) {
	test(`the panel ends inside a window of ${width} by ${height}, and its end scrolls into reach`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height });
		await counts(page);
		await page.goto('/browse');
		await openPanel(page);
		const drawer = page.locator('.drawer', { has: page.locator('.panel-slot') });
		const box = (await drawer.boundingBox())!;
		expect(box.y + box.height).toBeLessThanOrEqual(height);
		await page.getByText('Saved filters', { exact: true }).scrollIntoViewIfNeeded();
		await expect(page.getByText('Saved filters', { exact: true })).toBeInViewport();
	});
}

test('how many are chosen is centred over the rows, and saying it moves none of them', async ({
	page
}) => {
	await page.setViewportSize({ width: 1400, height: 900 });
	await counts(page);
	await page.goto('/browse');
	await openPanel(page);
	const columns = page.locator('.panel-slot .column');
	const tops = () =>
		columns.evaluateAll((all) =>
			all.map((one) => one.querySelector('.value')!.getBoundingClientRect().top)
		);
	const before = await tops();
	expect(before).toHaveLength(5);

	const first = columns.first();
	await first.locator('.value').first().click();
	const said = first.locator('.picked');
	await expect(said).toHaveText('1 chosen');
	expect(await tops()).toEqual(before);

	/* The words, not their box: a box as wide as the column is centred whatever its text does. */
	const [words, column] = await first.evaluate((one) => {
		const range = document.createRange();
		range.selectNodeContents(one.querySelector('.picked')!);
		const middle = (box: DOMRect) => box.left + box.width / 2;
		return [middle(range.getBoundingClientRect()), middle(one.getBoundingClientRect())];
	});
	expect(Math.abs(words - column)).toBeLessThanOrEqual(1);
	expect((await said.boundingBox())!.y).toBeLessThan(before[0]);
});

test('every column starts its rows on one line, with a box over them or without', async ({
	page
}) => {
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/assets/facets/columns*', (route) => {
		const asked = new URL(route.request().url()).searchParams.getAll('facet');
		const columns = asked.map((facet) => ({
			facet,
			// Too short a list to be given a box, beside the long ones that are.
			values: facet === 'media' ? [{ value: 'video', count: 4 }] : DOWN,
			problems: []
		}));
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ columns })
		});
	});
	await page.goto('/browse?media=video');
	await openPanel(page);
	const columns = page.locator('.panel-slot .column');
	const drawn = () =>
		columns.evaluateAll((all) =>
			all.map((one) => ({
				top: Math.round(one.querySelector('li')!.getBoundingClientRect().top),
				box:
					one.querySelector('input[type="search"], input[type="text"], input:not([type])') !== null
			}))
		);
	const further = page.getByRole('button', { name: 'Show further filters' });
	const boxes: boolean[] = [];
	for (;;) {
		await stillFor(page.locator('.panel-slot'), 400);
		const now = await drawn();
		expect(new Set(now.map((one) => one.top)).size, JSON.stringify(now)).toBe(1);
		boxes.push(...now.map((one) => one.box));
		if (await further.isDisabled()) break;
		await further.click();
	}
	expect(boxes, 'no column without a box was measured').toContain(false);
	expect(boxes).toContain(true);
});

test('many chips on a phone leave the wall most of the screen', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await counts(page);
	const many = Array.from({ length: 30 }, (_, at) => `summer evening ${at + 1}`);
	await page.goto(`/browse?tags=${encodeURIComponent(many.join('|'))}`);
	await expect(page.locator('.filters .chip')).toHaveCount(30);
	const wall = (await page.locator('main').boundingBox())!;
	expect(Math.min(844, wall.y + wall.height) - wall.y).toBeGreaterThan(844 / 3);
	await page.locator('.filters .chip').last().scrollIntoViewIfNeeded();
	await expect(page.locator('.filters .chip').last()).toBeInViewport();
});

test('the open panel says that nothing matches, and which value could not be read', async ({
	page
}) => {
	await page.setViewportSize({ width: 1400, height: 900 });
	await counts(page);
	await page.goto('/browse?tags=no-file-has-this-tag');
	await openPanel(page);
	await expect(page.locator('.says')).toContainText('No files match these filters.');

	await page.unroute('**/api/assets/facets/columns*');
	await counts(page, () => [
		{ field: 'rating', value: '9', reason: 'a rating is one to five', kind: 'value' }
	]);
	await page.goto('/browse?rating=9');
	await openPanel(page);
	await expect(page.locator('.says')).toContainText(
		"rating:9 couldn't be read: a rating is one to five."
	);
});

test('the sentence about too many filters moves no row of the phone sheet', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	const full = (asked: URL) =>
		asked.searchParams.has('tags') ? [{ field: '', value: '', reason: CAP, kind: 'too_many' }] : [];
	const top = async (at: string) => {
		await page.goto(at);
		await page.getByRole('button', { name: 'Filter and sort' }).click();
		const sheet = page.locator('aside.drawer[aria-label="Filter and sort"]');
		await expect(sheet.locator('.column').first()).toBeVisible();
		await stillFor(sheet, 400);
		return (await sheet.locator('.column').first().boundingBox())!.y;
	};
	await counts(page, full);
	const before = await top('/browse');
	const after = await top('/browse?tags=beach');
	await expect(page.locator('.says')).toContainText(CAP);
	expect(after).toBeCloseTo(before, 0);
});
