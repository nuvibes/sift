import { type Locator, type Page, type Response } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { stillFor, readAll } from './settled';
import { filterButton, pinTheBar } from './filters-bar';

test.describe.configure({ mode: 'serial' });

async function narrowedTo(page: Page, query: string) {
	await page.goto(`/browse?q=${encodeURIComponent(query)}`);
	await expect(page.getByRole('button', { name: 'Add to saved filters' })).toBeVisible();
}

function saveTaken(page: Page) {
	const answered = (method: string) => (answer: Response) =>
		answer.url().endsWith('/api/search/saved') && answer.request().method() === method;
	return page.waitForResponse(answered('POST')).then(() => page.waitForResponse(answered('GET')));
}

async function keepAs(page: Page, called: string) {
	await page.getByRole('button', { name: 'Add to saved filters' }).click();
	await page.getByRole('dialog').getByLabel('Name').fill(called);
	const taken = saveTaken(page);
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await taken;
}

async function keptList(page: Page) {
	const list = page.getByRole('region', { name: 'Saved filters' });
	if ((await list.count()) === 0) {
		await expect(page.getByRole('dialog')).toHaveCount(0);
		const filter = filterButton(page);
		await expect(filter).toBeEnabled();
		if ((await filter.getAttribute('aria-expanded')) !== 'true') await filter.click();
	}
	await expect(list).toBeVisible();
	return list;
}

async function menuFor(page: Page, name: string) {
	const list = await keptList(page);
	await list.getByRole('button', { name: `More for ${name}` }).click();
	return page.getByRole('menu');
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await pinTheBar(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.request.get('/api/search/saved').then(async (answer) => {
		const csrf = await page.request
			.get('/api/auth/me')
			.then(async (me) => (await me.json()).csrf_token as string);
		for (const item of (await answer.json()).items as { id: string }[]) {
			await page.request.delete(`/api/search/saved/${item.id}`, {
				headers: { 'x-csrf-token': csrf }
			});
		}
	});
});

test('a set of filters can be kept, applied, and deleted', async ({ page }) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'Beach clips');

	const kept = await keptList(page);
	const row = kept.getByRole('button', { name: 'Beach clips', exact: true });
	await expect(row).toBeVisible();

	await page.goto('/browse');
	await (await keptList(page)).getByRole('button', { name: 'Beach clips', exact: true }).click();
	await expect(page).toHaveURL(/[?&]tags=beach/);
	await expect(page, 'the filter was left inside the search box').not.toHaveURL(/[?&]q=/);

	await (await menuFor(page, 'Beach clips')).getByRole('menuitem', { name: 'Delete' }).click();
	await expect(
		page.getByText(
			'No saved filters yet. Select some filters, then click Add to saved filters on the filters bar.'
		)
	).toBeVisible();
});

test('keeping one under a name already used replaces it rather than adding a second', async ({
	page
}) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'My search');
	await expect(
		(await keptList(page)).getByRole('button', { name: 'My search', exact: true })
	).toHaveCount(1);

	await narrowedTo(page, 'tags:sunset');
	await keepAs(page, 'My search');

	await page.reload();

	const kept = await keptList(page);
	await expect(kept.getByRole('button', { name: 'My search', exact: true })).toHaveCount(1);
	await kept.getByRole('button', { name: 'My search', exact: true }).click();
	await expect(page).toHaveURL(/[?&]tags=sunset/);
});

async function renaming(page: Page, name: string): Promise<Locator> {
	await (await menuFor(page, name)).getByRole('menuitem', { name: 'Rename' }).click();
	const dialog = page.getByRole('alertdialog', { name: `Rename "${name}"?` });
	await expect(dialog).toBeVisible();
	return dialog;
}

test('a kept search is renamed in a dialog, which gives the keyboard back', async ({ page }) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'First name');

	const kept = await keptList(page);
	const dialog = await renaming(page, 'First name');
	const box = dialog.getByLabel('Name');
	await expect(box).toBeFocused();
	await expect(box).toHaveValue('First name');
	await box.press('Escape');
	await expect(dialog).toHaveCount(0);
	await expect(kept, 'Escape shut the panel with the dialog').toBeVisible();
	await expect(kept.getByRole('button', { name: 'More for First name' })).toBeFocused();

	await renaming(page, 'First name');
	await box.fill('Second name');
	await box.press('Enter');
	await expect(dialog).toHaveCount(0);
	await expect(kept.getByRole('button', { name: 'Second name', exact: true })).toBeVisible();
	await expect(kept.getByRole('button', { name: 'First name', exact: true })).toHaveCount(0);
	await expect(kept.getByRole('button', { name: 'More for Second name' })).toBeFocused();
});

test('a name another kept filter has is refused, and both keep their own', async ({ page }) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'Beach one');
	await narrowedTo(page, 'tags:sunset');
	await keepAs(page, 'Sunset one');

	const box = (await renaming(page, 'Sunset one')).getByLabel('Name');
	await box.fill('Beach one');
	await box.press('Enter');

	await expect(page.locator('.toast.error')).toContainText(
		'You already have a saved filter called "Beach one"'
	);
	const kept = await keptList(page);
	await expect(kept.getByRole('button', { name: 'Sunset one', exact: true })).toBeVisible();
	await expect(kept.getByRole('button', { name: 'Beach one', exact: true })).toHaveCount(1);
});

test('there is nothing to keep on a screen nobody has narrowed', async ({ page }) => {
	await page.goto('/browse');

	await expect(page.getByRole('button', { name: 'Add to saved filters' })).toHaveCount(0);
});

test('what one account keeps is its own', async ({ page }) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'Admin only');
	const kept = await keptList(page);
	await expect(kept.getByRole('button', { name: 'Admin only', exact: true })).toBeVisible();

	await (await menuFor(page, 'Admin only')).getByRole('menuitem', { name: 'Delete' }).click();
	await expect(kept.getByRole('button', { name: 'Admin only', exact: true })).toHaveCount(0);
});

function narrowing(page: Page): string {
	const params = new URL(page.url()).searchParams;
	params.delete('from');
	params.delete('near');
	params.delete('offset');
	params.sort();
	return params.toString();
}

async function editorFor(page: Page, name: string) {
	await (await menuFor(page, name)).getByRole('menuitem', { name: 'Edit' }).click();
	const editing = page.getByRole('group', { name: 'Editing a saved filter' });
	await expect(editing).toBeVisible();
	return editing;
}

async function screenChips(page: Page, how_many: number): Promise<string[]> {
	const chips = page.locator('.filters .chip');
	await expect(chips).toHaveCount(how_many);
	return (await chips.allTextContents()).map((one) =>
		one
			.replace(/[^\x20-\x7E]/g, '')
			.replace(/\s+/g, ' ')
			.trim()
	);
}

test('editing a kept filter leaves the screen exactly where it was', async ({ page }) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'Runway clips');

	await page.goto('/browse?media=video');
	const narrowedBy = narrowing(page);
	expect(await screenChips(page, 1)).toEqual(['media: Videos']);

	const editing = await editorFor(page, 'Runway clips');

	expect(narrowing(page), 'opening the editor changed what the screen is narrowed by').toBe(
		narrowedBy
	);
	expect(await screenChips(page, 1), 'the row stopped describing the screen').toEqual([
		'media: Videos'
	]);
	await expect(editing.locator('.chip')).toHaveCount(1);
	await expect(editing.locator('.chip')).toContainText('beach');

	await pressCross(editing.locator('.chip').first());
	await expect(editing.locator('.chip')).toHaveText('Everything');
	await expect(editing.locator('.chip .remove')).toHaveCount(0);
	expect(narrowing(page), 'changing the draft changed the screen').toBe(narrowedBy);
	expect(await screenChips(page, 1)).toEqual(['media: Videos']);

	await editing.getByRole('button', { name: 'Cancel' }).click();
	await expect(editing).toHaveCount(0);
	expect(narrowing(page), 'cancelling changed the screen').toBe(narrowedBy);
	expect(await screenChips(page, 1)).toEqual(['media: Videos']);

	await page.reload();
	await (await keptList(page)).getByRole('button', { name: 'Runway clips', exact: true }).click();
	await expect(page, 'Cancel wrote the draft anyway').toHaveURL(/[?&]tags=beach/);
});

async function pressCross(chip: Locator): Promise<void> {
	for (let attempt = 0; attempt < 2; attempt += 1) {
		await stillFor(chip);
		await chip.hover();
		try {
			await chip.locator('.remove').click({ timeout: 5_000 });
			return;
		} catch {}
	}
	await stillFor(chip);
	await chip.hover();
	await chip.locator('.remove').click();
}

test('Save keeps the draft under the name, and still does not move the screen', async ({
	page
}) => {
	await page.goto('/browse?tags=beach&media=video');
	await keepAs(page, 'Two things');

	await page.goto('/browse?people=esmewrenfield');
	const narrowedBy = narrowing(page);

	const editing = await editorFor(page, 'Two things');
	await expect(editing.locator('.chip')).toHaveCount(2);

	await pressCross(editing.locator('.chip').first());
	await expect(editing.locator('.chip')).toHaveCount(1);
	const kept = saveTaken(page);
	await editing.getByRole('button', { name: 'Save', exact: true }).click();
	await kept;

	expect(narrowing(page), 'saving an edit changed the screen').toBe(narrowedBy);
	expect(await screenChips(page, 1)).toEqual(['people: esmewrenfield']);

	await page.reload();
	await (await keptList(page)).getByRole('button', { name: 'Two things', exact: true }).click();
	await expect(page).toHaveURL(/[?&]media=video/);
	await expect(page, 'Save kept the filter it started from').not.toHaveURL(/[?&]tags=beach/);
});

test('"Update from current filters" keeps what is on screen under an existing name', async ({
	page
}) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'Moving target');

	await page.goto('/browse?media=video');
	const kept = saveTaken(page);
	await (
		await menuFor(page, 'Moving target')
	)
		.getByRole('menuitem', { name: 'Update from current filters' })
		.click();
	await kept;

	await page.goto('/browse');
	await (await keptList(page)).getByRole('button', { name: 'Moving target', exact: true }).click();
	await expect(page).toHaveURL(/[?&]media=video/);
	await expect(page).not.toHaveURL(/[?&]tags=beach/);
});

const OPENS_AFTER_MS = 400;
const SHUTS_AFTER_MS = 600;

async function hoverOpen(page: Page) {
	await filterButton(page).hover();
	await page.waitForTimeout(OPENS_AFTER_MS);
	const list = page.getByRole('region', { name: 'Saved filters' });
	await expect(list).toBeVisible();
	return list;
}

test('a hover-opened panel shuts when you point away, and not while a name is half typed', async ({
	page
}) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'Half typed');

	const list = page.getByRole('region', { name: 'Saved filters' });

	await hoverOpen(page);
	await page.mouse.move(0, 0);
	await page.waitForTimeout(SHUTS_AFTER_MS);
	await expect(list, 'a hover-opened panel did not fall shut when the pointer left').toHaveCount(0);

	await hoverOpen(page);
	await page.getByRole('button', { name: 'More for Half typed' }).click();
	await page.getByRole('menuitem', { name: 'Rename' }).click();
	const box = page.getByRole('alertdialog').getByLabel('Name');
	await expect(box).toBeVisible();
	await box.fill('Half typed and not fin');

	await page.mouse.move(0, 0);
	await page.waitForTimeout(SHUTS_AFTER_MS);

	await expect(list, 'the panel shut on a half-typed name and destroyed it').toBeVisible();
	await expect(box).toHaveValue('Half typed and not fin');
});

test('an edit reorders the columns and does not overwrite the arrangement somebody set', async ({
	page
}) => {
	await page.goto('/browse?tags=beach');
	await keepAs(page, 'Leads with people');
	await page.goto('/browse?people=esmewrenfield');
	await (
		await menuFor(page, 'Leads with people')
	)
		.getByRole('menuitem', { name: 'Update from current filters' })
		.click();

	const arrangement = () => page.evaluate(() => localStorage.getItem('sift.filters.columns.asset'));
	const headings = () =>
		readAll(page.locator('.column'), (columns) =>
			columns.map((one) =>
				(one.querySelector('button')?.textContent ?? '').replace(/[^\x20-\x7E]/g, '').trim()
			)
		);

	await keptList(page);
	const chooser = page
		.getByRole('group', { name: 'Filter by' })
		.getByLabel('What this column shows')
		.first();
	await chooser.click();
	await page.getByRole('option', { name: 'Rating', exact: true }).click();
	await expect.poll(arrangement).toContain('rating');
	const byHand = await arrangement();
	expect(byHand, 'nothing was written down, so this test cannot see it being kept').toBeTruthy();

	const editing = await editorFor(page, 'Leads with people');
	await expect.poll(async () => (await headings())[0]).toBe('People');
	expect(
		await arrangement(),
		'the app-chosen columns were written down as the arrangement somebody set'
	).toBe(byHand);

	await editing.getByRole('button', { name: 'Cancel' }).click();
	await filterButton(page).click();
	await expect(page.getByRole('region', { name: 'Saved filters' })).toHaveCount(0);
	await keptList(page);

	expect(await arrangement(), 'the hand-set arrangement did not survive an edit').toBe(byHand);
	await expect.poll(async () => (await headings())[0]).toBe('Rating');
});

test('a wall opens with the saved filter chosen for it, and no other wall does', async ({
	page
}) => {
	await narrowedTo(page, 'tags:beach');
	await keepAs(page, 'Beach clips');

	const chosen = () =>
		page.waitForResponse(
			(answer) => answer.url().endsWith('/opens-with') && answer.request().method() === 'PUT'
		);
	await page.goto('/browse');
	let taken = chosen();
	await (
		await menuFor(page, 'Beach clips')
	)
		.getByRole('menuitem', { name: 'Open this page with this filter' })
		.click();
	await taken;

	await page.goto('/favorites');
	await keptList(page);
	await expect(page).not.toHaveURL(/[?&]tags=beach/);

	await page.getByRole('button', { name: 'Unpin the filters bar' }).click();
	await page.goto('/browse');
	await expect(page).toHaveURL(/[?&]tags=beach/);
	await expect(filterButton(page)).toHaveAccessibleName('Filter, saved filter "Beach clips" on');
	const kept = await keptList(page);
	await expect(kept.getByRole('button', { name: 'Beach clips', exact: true })).toHaveAttribute(
		'aria-current',
		'true'
	);

	taken = chosen();
	await (
		await menuFor(page, 'Beach clips')
	)
		.getByRole('menuitem', { name: "Don't open this page with this filter" })
		.click();
	await taken;
	await page.goto('/browse');
	await keptList(page);
	await expect(page).not.toHaveURL(/[?&]tags=beach/);
});
