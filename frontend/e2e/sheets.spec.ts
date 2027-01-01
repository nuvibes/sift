import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { settled } from './settled';
import { trailWords } from './trail';

const ASSETS = [
	{ id: 'a1', media_type: 'video', width: 1920, height: 1080, duration_ms: 95_000 },
	{ id: 'a2', media_type: 'video', width: 1080, height: 1920, duration_ms: 30_000 },
	{ id: 'a3', media_type: 'image', width: 1000, height: 1000, duration_ms: null }
].map((asset) => ({ ...asset, favorite: false, rating: null, concealed: false, thumb: true }));

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

const FOLDERS = [
	{
		id: 'f1',
		name: 'Clips',
		path: '/media/Clips',
		rel_path: 'Clips',
		parent_id: null,
		root_id: 'r1',
		writable: true
	},
	{
		id: 'f2',
		name: 'Stills',
		path: '/media/Stills',
		rel_path: 'Stills',
		parent_id: null,
		root_id: 'r1',
		writable: true
	}
];

const ROOTS = [{ id: 'r1', name: 'Media', managed: true }];

async function serveLibrary(page: Page) {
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
	await page.route('**/api/library/roots', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ roots: ROOTS })
		})
	);
	await page.route(
		(url) => url.pathname === '/api/library/folders',
		(route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({ folders: FOLDERS })
			})
	);
}

async function openGrid(page: Page) {
	await serveLibrary(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
}

async function pickFirst(page: Page, count: number) {
	for (let index = 0; index < count; index += 1) {
		await page
			.locator('.tile')
			.nth(index)
			.click({ modifiers: ['ControlOrMeta'] });
	}
	await expect(page.getByRole('region', { name: 'Selection' })).toContainText(
		`${count} files selected`
	);
}

const bar = (page: Page) => page.getByRole('region', { name: 'Selection' });

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
});

test('ctrl-F opens the search overlay and puts the caret in it', async ({ page }) => {
	await openGrid(page);

	await page.keyboard.press('ControlOrMeta+f');

	const overlay = page.getByRole('dialog', { name: 'Search' });
	await expect(overlay).toBeVisible();
	await expect(overlay.locator('input').first()).toBeFocused();

	await settled(overlay);
	const view = page.viewportSize()!;
	const box = (await overlay.boundingBox())!;
	expect(box.x, 'the overlay starts off the left edge').toBeGreaterThanOrEqual(0);
	expect(box.x + box.width, 'the overlay runs past the right edge').toBeLessThanOrEqual(view.width);
	expect(box.y, 'the overlay starts above the top edge').toBeGreaterThanOrEqual(0);
	const rail = (await page.getByRole('navigation', { name: 'Main' }).boundingBox())!;
	const contentStart = rail.x + rail.width;
	const contentEnd = await page.evaluate(() => document.documentElement.clientWidth);
	const leftMargin = box.x - contentStart;
	const rightMargin = contentEnd - (box.x + box.width);
	expect(leftMargin, 'the overlay starts left of the content it belongs to').toBeGreaterThanOrEqual(
		0
	);
	expect(Math.abs(leftMargin - rightMargin)).toBeLessThan(12);
});

test('and escape puts it away again', async ({ page }) => {
	await openGrid(page);
	await page.keyboard.press('ControlOrMeta+f');
	const overlay = page.getByRole('dialog', { name: 'Search' });
	await expect(overlay).toBeVisible();

	await page.keyboard.press('Escape');

	await expect(overlay).toHaveCount(0);
});

test('and it stays out of the way of somebody already typing', async ({ page }) => {
	await openGrid(page);
	const field = page.locator('header input').first();
	await field.click();
	await field.type('bea');

	await page.keyboard.press('ControlOrMeta+f');

	await expect(page.getByRole('dialog', { name: 'Search' })).toHaveCount(0);
});

const explorer = (page: Page) => page.locator('.band');

test('the folder browser opens on the library and walks into a folder', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/assets?**in=f1**', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS.slice(0, 1), total: 1, limit: 50, offset: 0 })
		})
	);

	await page.getByRole('button', { name: 'Folders' }).click();

	const folders = explorer(page);
	await expect(folders).toBeVisible();
	await expect(folders.getByText('Clips')).toBeVisible();
	await expect(folders.getByText('Stills')).toBeVisible();

	await folders.getByRole('button', { name: 'Clips', exact: true }).click();

	await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).toBeVisible();
	await expect.poll(() => trailWords(page)).toContain('Clips');
});

test('and walking into a folder points the WALL at it, without leaving', async ({ page }) => {
	await openGrid(page);
	const asked: string[] = [];
	await page.route('**/api/assets?**', (route) => {
		asked.push(route.request().url());
		return route.fallback();
	});

	await page.getByRole('button', { name: 'Folders' }).click();
	const folders = explorer(page);
	await expect(folders).toBeVisible();

	await folders.getByRole('button', { name: 'Clips', exact: true }).click();

	await expect(page.getByRole('button', { name: 'Back to tiles' })).toBeVisible();
	await expect(page).toHaveURL(new RegExp(`[?&]folders=${FOLDERS[0].id}`));
	await expect.poll(() => asked.some((one) => one.includes(`in=${FOLDERS[0].id}`))).toBe(true);
});

test('and the same button turns it off again without going anywhere', async ({ page }) => {
	await openGrid(page);
	const before = page.url();

	await page.getByRole('button', { name: 'Folders' }).click();
	await expect(explorer(page)).toBeVisible();

	await page.getByRole('button', { name: 'Back to tiles' }).click();

	await expect(explorer(page)).toHaveCount(0);
	await expect.poll(() => page.url()).toBe(before);
});

test('Tag opens the pick flyout and tags every picked file', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/tags*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				items: [{ id: 't1', name: 'beach', asset_count: 0 }],
				total: 1,
				limit: 50,
				offset: 0
			})
		});
	});
	let written: { asset_ids: string[]; tag_ids: string[] } | null = null;
	await page.route('**/api/assets/tags', (route) => {
		written = route.request().postDataJSON();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 3 })
		});
	});

	await pickFirst(page, 3);
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Tag' }).click();

	const flyout = page.locator('.pick');
	await expect(flyout).toBeVisible();
	expect(written).toBeNull();
	await flyout.getByRole('menuitemcheckbox', { name: 'beach' }).click();

	await expect.poll(() => written).not.toBeNull();
	expect(written!.asset_ids.slice().sort()).toEqual(['a1', 'a2', 'a3']);
	expect(written!.tag_ids).toEqual(['t1']);
});

test('and closing the pick flyout writes nothing at all', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/tags*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				items: [{ id: 't1', name: 'beach', asset_count: 0 }],
				total: 1,
				limit: 50,
				offset: 0
			})
		});
	});
	const written: unknown[] = [];
	await page.route('**/api/assets/tags', (route) => {
		written.push(route.request().postDataJSON());
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 0 })
		});
	});

	await pickFirst(page, 3);
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Tag' }).click();
	const flyout = page.locator('.pick');
	await expect(flyout).toBeVisible();

	await page.keyboard.press('Escape');
	await page.keyboard.press('Escape');

	await expect(flyout).toHaveCount(0);
	await expect(page.getByRole('menu')).toHaveCount(0);
	expect(written).toEqual([]);
	await expect(bar(page)).toContainText('3 files selected');
});

test('a person nobody has heard of can be made from the flyout and filed under', async ({
	page
}) => {
	await openGrid(page);
	await page.route('**/api/people*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0 })
		});
	});
	let written: { asset_ids: string[]; new_name?: string } | null = null;
	await page.route('**/api/assets/people', (route) => {
		written = route.request().postDataJSON();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				changed: 2,
				decision_ids: [],
				faces: 0,
				person: { id: 'p9', name: 'Orla Fennimore', made: true }
			})
		});
	});

	await pickFirst(page, 2);
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Person' }).click();

	const flyout = page.locator('.pick');
	await expect(flyout).toBeVisible();
	await page.getByLabel('Filter the people list').fill('Orla Fennimore');
	await flyout.getByRole('menuitem', { name: 'Create Orla Fennimore' }).click();

	await expect.poll(() => written).not.toBeNull();
	expect(written!.new_name).toBe('Orla Fennimore');
	expect(written!.asset_ids.slice().sort()).toEqual(['a1', 'a2']);

	await expect(flyout).toBeHidden();
});

test('Add to Person goes through the same flyout to the people endpoint', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/people*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [{ id: 'p1', name: 'Ada Lovelace' }], total: 1 })
		});
	});
	let written: { asset_ids: string[]; person_ids: string[] } | null = null;
	await page.route('**/api/assets/people', (route) => {
		written = route.request().postDataJSON();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 2, decision_ids: [], faces: 0 })
		});
	});

	await pickFirst(page, 2);
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Person' }).click();

	const flyout = page.locator('.pick');
	await expect(flyout).toBeVisible();
	expect(written).toBeNull();
	await flyout.getByRole('menuitemcheckbox', { name: 'Ada Lovelace' }).click();

	await expect.poll(() => written).not.toBeNull();
	expect(written!.asset_ids.slice().sort()).toEqual(['a1', 'a2']);
	expect(written!.person_ids).toEqual(['p1']);
});

test('Add to Site says where a selection came from', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/sites*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				items: [{ id: 't1', name: 'Northlight', asset_count: 0 }],
				total: 1,
				limit: 50,
				offset: 0
			})
		});
	});
	let written: { asset_ids: string[]; site_ids: string[] } | null = null;
	await page.route('**/api/assets/sites', (route) => {
		written = route.request().postDataJSON();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 2 })
		});
	});

	await pickFirst(page, 2);
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Site' }).click();

	const flyout = page.locator('.pick');
	await expect(flyout).toBeVisible();
	expect(written).toBeNull();
	await flyout.getByRole('menuitemcheckbox', { name: 'Northlight' }).click();

	await expect.poll(() => written).not.toBeNull();
	expect(written!.asset_ids.slice().sort()).toEqual(['a1', 'a2']);
	expect(written!.site_ids).toEqual(['t1']);
});

test('Add to Photo Set puts every picked file into the one chosen', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/photo-sets*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				items: [{ id: 's1', name: 'Beach shoot', origin: 'by_hand' }],
				total: 1,
				limit: 200,
				offset: 0
			})
		});
	});
	let written: { asset_ids: string[] } | null = null;
	await page.route('**/api/photo-sets/s1/items', (route) => {
		written = route.request().postDataJSON();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 2 })
		});
	});

	await pickFirst(page, 2);
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Photo Set' }).click();

	const flyout = page.locator('.pick');
	await expect(flyout).toBeVisible();
	expect(written).toBeNull();
	await flyout.getByRole('menuitemcheckbox', { name: 'Beach shoot' }).click();

	await expect.poll(() => written).not.toBeNull();
	expect(written!.asset_ids.slice().sort()).toEqual(['a1', 'a2']);
});

test('Move refuses to go until a folder has been chosen', async ({ page }) => {
	await openGrid(page);

	await pickFirst(page, 2);
	await bar(page).getByRole('button', { name: 'More for 2 files' }).click();
	await page.getByRole('menuitem', { name: 'Move' }).click();

	const confirm = page.getByRole('alertdialog').getByRole('button', { name: 'Move', exact: true });
	await expect(confirm).toBeDisabled();

	await understand(page);
	await expect(confirm).toBeDisabled();
});

async function understand(page: Page): Promise<boolean> {
	const box = page.getByRole('checkbox', { name: /moves files on my disk/i });
	if ((await box.count()) === 0) return false;
	await box.check();
	return true;
}

test('and choosing one moves every picked file into it', async ({ page }) => {
	await openGrid(page);
	const acknowledged: unknown[] = [];
	await page.route('**/api/settings', (route) => {
		if (route.request().method() !== 'PUT') return route.fallback();
		acknowledged.push(route.request().postDataJSON());
		return route.fulfill({ status: 204, body: '' });
	});
	const moved: { id: string; folder: string }[] = [];
	await page.route('**/api/assets/move', (route) => {
		const body = route.request().postDataJSON() as { asset_ids: string[]; folder_id: string };
		for (const id of body.asset_ids) moved.push({ id, folder: String(body.folder_id) });
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: body.asset_ids.length, skipped: 0, reason: null })
		});
	});

	await pickFirst(page, 2);
	await bar(page).getByRole('button', { name: 'More for 2 files' }).click();
	await page.getByRole('menuitem', { name: 'Move' }).click();

	await page.getByLabel('Move to').click();
	await page.getByRole('option', { name: /Stills/ }).click();
	const wasAsked = await understand(page);
	await page.getByRole('alertdialog').getByRole('button', { name: 'Move', exact: true }).click();

	await expect.poll(() => moved.length).toBe(2);
	expect(moved.map((one) => one.id).sort()).toEqual(['a1', 'a2']);
	expect(new Set(moved.map((one) => one.folder))).toEqual(new Set(['f2']));

	if (wasAsked) {
		await expect
			.poll(() => acknowledged)
			.toEqual([{ values: { 'library.confirm_file_moves': false } }]);
	}
});
