import { expect, test } from './test';
import { signInAsAdmin } from './admin';

test('Clear the search takes the words off the wall too, and keeps the caret', async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.goto('/browse?q=zzq&media=gif');
	const box = page.locator('input[type="search"]').first();
	await expect(box).toHaveValue('zzq');

	await page.getByRole('search').getByRole('button', { name: 'Clear the search' }).click();

	await expect(page).toHaveURL(/\/browse\?media=gif\b/);
	await expect(box).toHaveValue('');
	await expect(box).toBeFocused();
	await page.goBack();
	await expect(page).toHaveURL(/q=zzq/);
	await expect(box).toHaveValue('zzq');
});

test('the recent Clear control is not styled as a result row', async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/search/suggest*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				token: null,
				filters: [
					{ field: 'tags', label: 'Tags', hint: 'A Tag on the file', example: 'tags:beach' }
				],
				matches: [],
				recent: [{ kind: 'query', subject: 'tags:beach', label: 'tags:beach' }],
				replace_from: 0,
				for_query: ''
			})
		})
	);
	await page.goto('/browse');

	const box = page.locator('input[type="search"]');
	await box.click();
	await expect(page.locator('.popover')).toBeVisible();

	const clear = page.getByRole('button', { name: 'Clear' });
	await expect(clear).toBeVisible();
	await clear.hover();

	const bg = await clear.evaluate((el) => getComputedStyle(el).backgroundColor);
	expect(bg === 'rgba(0, 0, 0, 0)' || bg === 'transparent', `Clear lit up as a row: ${bg}`).toBe(
		true
	);

	const row = page.locator('.popover li:not(.head) > button').first();
	await row.hover();
	await expect
		.poll(() => row.evaluate((el) => getComputedStyle(el).backgroundColor), {
			message: 'a result row did not light up'
		})
		.not.toBe('rgba(0, 0, 0, 0)');
});

test('a filter typed into the box becomes a chip, exclusions and choices included', async ({
	page
}) => {
	await signInAsAdmin(page);
	await page.goto('/browse');

	const box = page.getByRole('combobox', { name: 'Search' });

	await box.click();
	await box.pressSequentially('-tags:');

	await box.pressSequentially('beach');
	await box.press(' ');

	await expect(box).toHaveValue('');

	const chip = page.locator('.search .chip').first();
	await expect(chip).toBeVisible();
	await expect(chip).toContainText('not beach');
	await expect(box).toHaveValue('');

	await box.fill('tags:beach OR tags:sunset');
	await box.press(' ');

	await expect(page.locator('.search .chip').filter({ hasText: 'or' })).toBeVisible();
});

test('an exclusion built from the dropdown keeps its minus', async ({ page }) => {
	await signInAsAdmin(page);

	await page.route('**/api/search/suggest*', (route) => {
		const asked = new URL(route.request().url()).searchParams.get('q');
		void route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				token: null,
				filters:
					asked === '- tag'
						? [
								{
									field: 'tags',
									label: 'Tags',
									hint: 'A Tag on the file',
									example: 'tags:beach'
								}
							]
						: [],
				matches: [],
				recent: [],
				replace_from: 2,
				for_query: asked
			})
		});
	});
	await page.goto('/browse');

	const box = page.getByRole('combobox', { name: 'Search' });

	const answered = page.waitForResponse(
		(one) =>
			one.request().method() === 'GET' &&
			one.url().includes('/api/search/suggest') &&
			new URL(one.url()).searchParams.get('q') === '- tag'
	);
	await box.fill('- tag');
	await expect(page.locator('.popover')).toBeVisible();
	await expect(box).toHaveValue('- tag');
	await answered;

	const tagsFilter = page.locator('.popover li:not(.head) > button').filter({ hasText: 'Tags' });
	await expect(tagsFilter.first()).toBeVisible();
	await tagsFilter.first().click();

	await expect(page.locator('.chip.pending')).toHaveCount(0);
	await expect(box).toHaveValue('-tags:');

	await box.pressSequentially('beach');
	await box.press(' ');

	await expect(page.locator('.chip').first()).toContainText('not beach');
	await expect(box).toHaveValue('');
});

test('picking somebody out of the dropdown is remembered, and remembered as what they are', async ({
	page
}) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/search/suggest*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				token: null,
				filters: [],
				matches: [
					{
						value: 'Orla Fennimore',
						detail: null,
						count: 3,
						field: 'people',
						opens: null,
						id: 'p9'
					}
				],
				recent: [],
				replace_from: 0,
				for_query: 'orla'
			})
		})
	);
	let kept: { kind: string; subject: string; label: string } | null = null;
	await page.route('**/api/search/history', (route) => {
		if (route.request().method() !== 'POST') return route.continue();
		kept = route.request().postDataJSON();
		return route.fulfill({ status: 204, body: '' });
	});
	await page.route('**/api/people/p9*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ id: 'p9', name: 'Orla Fennimore', aliases: [], links: [] })
		})
	);
	await page.goto('/browse');

	const box = page.getByRole('combobox', { name: 'Search' });
	await box.fill('orla');
	await page.getByRole('option', { name: /Orla Fennimore/ }).click();

	await expect.poll(() => kept).not.toBeNull();
	expect(kept).toEqual({ kind: 'people', subject: 'p9', label: 'Orla Fennimore' });
	await expect(page).toHaveURL(/\/people\/p9(?:[?#]|$)/);
});

test('a remembered person goes back to them, rather than searching for their name', async ({
	page
}) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/search/suggest*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				token: null,
				filters: [],
				matches: [],
				recent: [
					{ kind: 'people', subject: 'p9', label: 'Orla Fennimore' },
					{ kind: 'query', subject: 'sunset', label: 'sunset' }
				],
				replace_from: 0,
				for_query: ''
			})
		})
	);
	await page.route('**/api/people/p9*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ id: 'p9', name: 'Orla Fennimore', aliases: [], links: [] })
		})
	);
	await page.goto('/browse');

	await page.getByRole('combobox', { name: 'Search' }).click();
	await expect(page.locator('.popover')).toBeVisible();

	const person = page.getByRole('option', { name: /Orla Fennimore/ });
	const search = page.getByRole('option', { name: /sunset/ });
	expect(await person.locator('.goes').count(), 'a remembered person did not say it leaves').toBe(
		1
	);
	expect(await search.locator('.goes').count(), 'a remembered search claimed to leave').toBe(0);

	await person.click();

	await expect(page).toHaveURL(/\/people\/p9(?:[?#]|$)/);

	await page.goto('/browse');
	await page.getByRole('combobox', { name: 'Search' }).click();
	await page.getByRole('option', { name: /sunset/ }).click();
	await expect(page).toHaveURL(/\/browse\?q=sunset\b/);
});
