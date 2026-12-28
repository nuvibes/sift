import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { filterButton } from './filters-bar';
import { csrfOf } from './seed';
import { settled, stillFor } from './settled';

/* What is opened from a sheet stands over that sheet: on a phone the Filter panel is a drawer from
 * the foot, and a dialog or a chooser opened from it takes the press. Pressed by position, since the
 * fault this guards is a layer in between taking a press meant for a button in plain sight. */

const PHONES = [
	{ width: 420, height: 900 },
	{ width: 375, height: 812 }
] as const;

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	const kept = (await (await page.request.get('/api/search/saved')).json()) as {
		items: { id: string }[];
	};
	const headers = { 'x-csrf-token': await csrfOf(page) };
	for (const { id } of kept.items)
		await page.request.delete(`/api/search/saved/${id}`, { headers });
});

/** Press the middle of it with the mouse, after asking what is drawn there. */
async function pressWhereItIs(page: Page, target: Locator): Promise<void> {
	await target.scrollIntoViewIfNeeded();
	const box = (await target.boundingBox())!;
	const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
	const reached = await target.evaluate(
		(one, at) => {
			const top = document.elementFromPoint(at.x, at.y);
			return top !== null && one.contains(top) ? 'itself' : (top?.className ?? 'nothing');
		},
		{ x, y }
	);
	expect.soft(reached, 'what a press there lands on').toBe('itself');
	await page.mouse.click(x, y);
}

for (const size of PHONES) {
	test(`a dialog opened from the Filter panel is over it at ${size.width} by ${size.height}`, async ({
		page
	}) => {
		await page.setViewportSize(size);
		await page.goto('/browse?tags=beach');
		await page.getByRole('button', { name: 'Filter and sort, 1 filter on' }).click();
		const panel = page.locator('aside.drawer[aria-label="Filter and sort"]');
		await stillFor(panel, 400);

		await pressWhereItIs(page, panel.getByLabel('Sort by'));
		const orders = page.getByRole('listbox');
		await settled(orders);
		await pressWhereItIs(page, orders.getByRole('option').last());
		await expect(orders).toHaveCount(0);
		await expect(panel).toBeInViewport();

		await pressWhereItIs(page, panel.getByRole('button', { name: /^Saved filters/ }));
		await pressWhereItIs(page, panel.getByRole('button', { name: 'Add to saved filters' }));
		const naming = page.getByRole('dialog', { name: 'Add to saved filters' });
		await settled(naming);
		await naming.getByLabel('Name').fill('Beach clips');
		await pressWhereItIs(page, naming.getByRole('button', { name: 'Save', exact: true }));
		await expect(naming).toHaveCount(0);
		await expect(panel, 'the panel is still there once the dialog is answered').toBeInViewport();
		const kept = panel.getByRole('region', { name: 'Saved filters' });
		await expect(kept.getByRole('button', { name: 'Beach clips', exact: true })).toBeVisible();

		/* The toast is over every menu until it goes, at the foot where this one opens. */
		await page.getByRole('button', { name: 'Dismiss: Saved as "Beach clips"' }).click();
		await pressWhereItIs(page, kept.getByRole('button', { name: 'More for Beach clips' }));
		const menu = page.getByRole('menu');
		await settled(menu);
		await pressWhereItIs(page, menu.getByRole('menuitem', { name: 'Rename' }));
		const rename = page.getByRole('alertdialog', { name: 'Rename "Beach clips"?' });
		await settled(rename);
		await rename.getByLabel('Name').fill('Shore clips');
		await pressWhereItIs(page, rename.getByRole('button', { name: 'Save', exact: true }));
		await expect(kept.getByRole('button', { name: 'Shore clips', exact: true })).toBeVisible();
	});
}

test('a dialog opened with the Filter panel open is over it on a wide window', async ({ page }) => {
	await page.setViewportSize({ width: 2286, height: 1200 });
	await page.goto('/browse?tags=beach');
	await filterButton(page).click();
	const panel = page.locator('.drawer.down');
	await stillFor(panel, 400);
	await pressWhereItIs(page, page.getByRole('button', { name: 'Add to saved filters' }));
	const naming = page.getByRole('dialog', { name: 'Add to saved filters' });
	await settled(naming);
	await naming.getByLabel('Name').fill('Beach clips');
	await pressWhereItIs(page, naming.getByRole('button', { name: 'Save', exact: true }));
	await expect(naming).toHaveCount(0);
	await expect(
		page.getByRole('region', { name: 'Saved filters' }).getByRole('button', {
			name: 'Beach clips',
			exact: true
		})
	).toBeVisible();
});
