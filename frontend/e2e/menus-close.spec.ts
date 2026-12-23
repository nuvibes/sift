import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

/* An act applied from the selection bar or from the right-click menu over a selection leaves
 * nothing behind: the whole menu chain closes and the selection lets go, so the bar goes with it.
 * A multi-pick (a right press in a list) keeps both until its menu closes; a refused write keeps
 * the selection for another try. */

const ASSETS = [
	{ id: 'a1', media_type: 'video', width: 1920, height: 1080, duration_ms: 95_000 },
	{ id: 'a2', media_type: 'video', width: 1080, height: 1920, duration_ms: 30_000 },
	{ id: 'a3', media_type: 'image', width: 1000, height: 1000, duration_ms: null },
	{ id: 'a4', media_type: 'video', width: 1920, height: 1080, duration_ms: 5000 }
].map((asset) => ({ ...asset, favorite: false, rating: null, concealed: false }));

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

const DONE = (count: number) => JSON.stringify({ changed: count, skipped: 0, vault_locked: false });

const COLLECTIONS = [
	{ id: 'c1', name: 'Summer', item_count: 0 },
	{ id: 'c2', name: 'Winter', item_count: 0 }
];

/** The wall and its writes; `refuse` answers the collection write with a server error. */
async function serve(page: Page, refuse = false): Promise<void> {
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS, total: ASSETS.length, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.route('**/api/assets/*/preview', (route) => route.fulfill({ status: 404 }));
	for (const write of ['rating', 'favorite', 'vault']) {
		await page.route(`**/api/assets/${write}`, (route) => {
			const sent = route.request().postDataJSON() as { asset_ids: string[] };
			return route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: DONE(sent.asset_ids.length)
			});
		});
	}
	await page.route('**/api/collections*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: COLLECTIONS, total: 2, limit: 50, offset: 0 })
		});
	});
	await page.route('**/api/collections/*/items', (route) =>
		refuse
			? route.fulfill({ status: 500, contentType: 'application/json', body: '{}' })
			: route.fulfill({ status: 200, contentType: 'application/json', body: DONE(3) })
	);
}

const bar = (page: Page) => page.getByRole('region', { name: 'Selection' });
const list = (page: Page) => page.locator('.pick');

/** Nothing of any menu left on screen: no menu, no flyout, no clear sheet taking the next press. */
async function noMenuLeft(page: Page): Promise<void> {
	await expect(page.getByRole('menu')).toHaveCount(0);
	await expect(page.getByRole('dialog', { name: 'Rating' })).toHaveCount(0);
	await expect(page.locator('.page-shield')).toHaveCount(0);
}

/** The act is over: no menu, and the selection and its bar gone with it. */
async function letGo(page: Page): Promise<void> {
	await noMenuLeft(page);
	await expect(bar(page)).toBeHidden();
	await expect(page.locator('.tile-frame .ring')).toHaveCount(0);
}

async function pickThree(page: Page, refuse = false): Promise<void> {
	await serve(page, refuse);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	for (let index = 0; index < 3; index += 1) {
		await page
			.locator('.tile')
			.nth(index)
			.click({ modifiers: ['ControlOrMeta'] });
	}
	await expect(bar(page)).toContainText('3 files selected');
}

async function barCollection(page: Page): Promise<void> {
	await bar(page).getByRole('button', { name: 'Add to', exact: true }).click();
	await page.getByRole('menuitem', { name: 'Collection' }).click();
	await expect(list(page).getByRole('menuitemcheckbox', { name: 'Summer' })).toBeVisible();
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	/* Another spec's first folder starts a benchmark on the shared server, and its toast can cover
	   a menu's row here. */
	await page.route('**/api/performance/benchmark', (route) =>
		route.request().method() === 'GET'
			? route.fulfill({
					json: { state: 'none', job_id: null, said: null, held: null, measured: false }
				})
			: route.fallback()
	);
});

test('the bar: Add to, then Favorites, leaves nothing behind', async ({ page }) => {
	await pickThree(page);
	await bar(page).getByRole('button', { name: 'Add to', exact: true }).click();
	await page.getByRole('menuitem', { name: 'Favorites' }).click();
	await letGo(page);
});

test('the bar: a pick from Add to, Collection closes the chain and lets go', async ({ page }) => {
	await pickThree(page);
	await barCollection(page);
	await list(page).getByRole('menuitemcheckbox', { name: 'Summer' }).click();
	await letGo(page);
});

test('the bar: a right press in the list stays for more, and lets go when closed', async ({
	page
}) => {
	await pickThree(page);
	await barCollection(page);
	await list(page).getByRole('menuitemcheckbox', { name: 'Summer' }).click({ button: 'right' });
	await list(page).getByRole('menuitemcheckbox', { name: 'Winter' }).click({ button: 'right' });
	/* A multi-pick being made: the list and the selection both stand. */
	await expect(list(page).getByRole('menuitemcheckbox', { name: 'Winter' })).toBeVisible();
	await expect(bar(page)).toContainText('3 files selected');
	await page.keyboard.press('Escape');
	await page.keyboard.press('Escape');
	await letGo(page);
});

test('the bar: a refused pick keeps the selection for another try', async ({ page }) => {
	await pickThree(page, true);
	await barCollection(page);
	const answered = page.waitForResponse('**/api/collections/*/items');
	await list(page).getByRole('menuitemcheckbox', { name: 'Summer' }).click();
	await answered;
	await noMenuLeft(page);
	/* The refusal is said as a toast, and the picks stand to be tried again. */
	await expect(page.locator('.toast.error')).toBeVisible();
	await expect(bar(page)).toContainText('3 files selected');
});

test('the bar: More, then Hide, leaves nothing behind', async ({ page }) => {
	await pickThree(page);
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: 'Hide' }).click();
	await letGo(page);
});

test('the bar: a star picked from the rating behind the dots closes the chain and lets go', async ({
	page
}) => {
	await pickThree(page);
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: 'Rating' }).hover();
	await page.getByRole('menuitemradio', { name: '3 stars' }).click();
	await letGo(page);
});

test('right-click on the selection: Add to, Collection closes the chain and lets go', async ({
	page
}) => {
	await pickThree(page);
	await page.locator('.tile').first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Add to', exact: true }).hover();
	await page.getByRole('menuitem', { name: 'Collection' }).hover();
	await list(page).getByRole('menuitemcheckbox', { name: 'Summer' }).click();
	await letGo(page);
});

test('right-click on the selection: a rating closes the chain and lets go', async ({ page }) => {
	await pickThree(page);
	await page.locator('.tile').first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Rating' }).hover();
	await page.getByRole('menuitemradio', { name: '3 stars' }).click();
	await letGo(page);
});

/* The same over a wall of entities, against the real server. */

async function made(page: Page, path: string, data: object): Promise<string> {
	const me = await page.request.get('/api/auth/me');
	const token = (await me.json()).csrf_token as string;
	const answer = await page.request.post(path, { data, headers: { 'x-csrf-token': token } });
	expect(answer.ok(), await answer.text()).toBeTruthy();
	return (await answer.json()).id as string;
}

async function pickTwoPeople(page: Page): Promise<string[]> {
	const stamp = Date.now();
	const names = [`Aaa menu ${stamp} one`, `Aaa menu ${stamp} two`];
	for (const name of names) await made(page, '/api/people', { name, vault: false });
	await page.goto('/people');
	// Narrowed to the two: other runs' People can fill the wall's first page.
	await page.getByRole('searchbox', { name: 'Search people' }).fill(`Aaa menu ${stamp}`);
	await expect(page.locator('.card')).toHaveCount(names.length);
	for (const name of names) {
		await page.locator('.card', { hasText: name }).click({ modifiers: ['ControlOrMeta'] });
	}
	await expect(bar(page)).toContainText('2 people selected');
	return names;
}

test('the People bar: a tag picked from Add to, Tag closes the chain and lets go', async ({
	page
}) => {
	const tag = `Aaa menu tag ${Date.now()}`;
	await made(page, '/api/tags', { name: tag });
	await pickTwoPeople(page);
	await bar(page).getByRole('button', { name: 'Add to', exact: true }).click();
	await page.getByRole('menuitem', { name: 'Tag' }).click();
	await list(page).getByRole('menuitem', { name: tag }).click();
	await noMenuLeft(page);
	await expect(bar(page)).toBeHidden();
});

test('right-click on picked People: a rating closes the chain and lets go', async ({ page }) => {
	const names = await pickTwoPeople(page);
	await page.locator('.card', { hasText: names[0] }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Rating' }).hover();
	await page.getByRole('menuitemradio', { name: '3 stars' }).click();
	await noMenuLeft(page);
	await expect(bar(page)).toBeHidden();
});

/* An act that answers lets go only once it worked: Run task, then Don't enrich. */

test('the bar: Run task on a selection closes the chain and lets go once started', async ({
	page
}) => {
	await page.route('**/api/importing/run-now', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				groups: [
					{
						family: 'scan',
						label: 'Scan',
						every: { key: 'scan', label: 'Every pass' },
						passes: [{ key: 'hash', label: 'Fingerprint' }]
					}
				]
			})
		})
	);
	let ran: string[] = [];
	await page.route('**/api/assets/run', (route) => {
		ran = (route.request().postDataJSON() as { asset_ids: string[] }).asset_ids;
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ said: 'Started for 3 files' })
		});
	});
	await pickThree(page);
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: 'Run task' }).hover();
	await page.getByRole('menuitem', { name: 'Scan' }).hover();
	await page.getByRole('menuitem', { name: 'Every pass' }).click();
	await letGo(page);
	expect([...ran].sort()).toEqual(['a1', 'a2', 'a3']);
});

test("the People bar: Don't enrich closes the chain and lets go", async ({ page }) => {
	await pickTwoPeople(page);
	await bar(page).getByRole('button', { name: 'More for 2 people' }).click();
	await page.getByRole('menuitem', { name: "Don't enrich" }).click();
	await noMenuLeft(page);
	await expect(bar(page)).toBeHidden();
});
