import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

/* Picking things out of the grid with a real pointer: the model is covered as arithmetic, the
 * gestures only here. A press that wanders becomes a native drag, which cancels a long press. */

const ASSETS = [
	{ id: 'a1', media_type: 'video', width: 1920, height: 1080, duration_ms: 95_000 },
	{ id: 'a2', media_type: 'video', width: 1080, height: 1920, duration_ms: 30_000 },
	{ id: 'a3', media_type: 'image', width: 1000, height: 1000, duration_ms: null },
	{ id: 'a4', media_type: 'video', width: 1920, height: 1080, duration_ms: 5000 },
	{ id: 'a5', media_type: 'video', width: 1600, height: 900, duration_ms: 12_000 },
	{ id: 'a6', media_type: 'image', width: 800, height: 1200, duration_ms: null }
].map((asset) => ({ ...asset, favorite: false, rating: null, concealed: false }));

/* A real picture: an <img> is what a browser starts a native drag from. */
const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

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
	// The suggestion of models arrives after the wall and moves it down from under the pointer.
	await page.route('**/api/performance/models', (route) => route.fulfill({ status: 404 }));
}

/** How many tiles are drawn as chosen. The ring is the only thing that says so on screen. */
const picked = (page: Page) => page.locator('.tile-frame .ring');

/** What the selection bar says: the other half of "the selection is real". */
const bar = (page: Page) => page.getByRole('region', { name: 'Selection' });

async function openGrid(page: Page) {
	await serveLibrary(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	// A tile stands from the first paint, before the files are here: wait for its skeleton's twin
	// to have gone, or its box is read as the wall redraws it.
	await expect(page.locator('.tiles .bone')).toHaveCount(0);
}

/** The middle of one tile, in page coordinates. */
async function centreOf(page: Page, index: number) {
	const box = (await page.locator('.tile').nth(index).boundingBox())!;
	return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test('holding a tile picks it', async ({ page }) => {
	await openGrid(page);

	const spot = await centreOf(page, 0);
	await page.mouse.move(spot.x, spot.y);
	await page.mouse.down();
	// Past the threshold and perfectly still: the easiest case.
	await page.waitForTimeout(700);
	await page.mouse.up();

	await expect(picked(page)).toHaveCount(1);
	await expect(bar(page)).toContainText('1 file selected');
});

test('and the press that picked it does not also open it', async ({ page }) => {
	// A pointerup on a button is a click, so without the guard it selects and then opens.
	await openGrid(page);

	const spot = await centreOf(page, 0);
	await page.mouse.move(spot.x, spot.y);
	await page.mouse.down();
	await page.waitForTimeout(700);
	await page.mouse.up();

	await expect(picked(page)).toHaveCount(1);
	expect(new URL(page.url()).pathname, 'the press opened the asset as well').toBe('/browse');
});

test('a press that turns into a drag does not pick anything', async ({ page }) => {
	/* A press that becomes a drag must leave nothing picked. */
	await openGrid(page);

	const from = await centreOf(page, 0);
	await page.mouse.move(from.x, from.y);
	await page.mouse.down();
	await page.mouse.move(from.x + 120, from.y + 40, { steps: 10 });
	await page.waitForTimeout(700);
	await page.mouse.up();

	await expect(picked(page)).toHaveCount(0);
});

test('ctrl-click picks one, and picks a second without losing the first', async ({ page }) => {
	await openGrid(page);

	await page
		.locator('.tile')
		.nth(0)
		.click({ modifiers: ['Control'] });
	await expect(picked(page)).toHaveCount(1);

	await page
		.locator('.tile')
		.nth(2)
		.click({ modifiers: ['Control'] });
	await expect(picked(page)).toHaveCount(2);
	await expect(bar(page)).toContainText('2 files selected');

	// And it takes one back out, unlike a plain click.
	await page
		.locator('.tile')
		.nth(2)
		.click({ modifiers: ['Control'] });
	await expect(picked(page)).toHaveCount(1);
});

test('shift-click picks the run between two tiles', async ({ page }) => {
	await openGrid(page);

	await page
		.locator('.tile')
		.nth(0)
		.click({ modifiers: ['Control'] });
	await page
		.locator('.tile')
		.nth(3)
		.click({ modifiers: ['Shift'] });

	await expect(picked(page)).toHaveCount(4);
	await expect(bar(page)).toContainText('4 files selected');

	// Dragged back, the run shrinks.
	await page
		.locator('.tile')
		.nth(1)
		.click({ modifiers: ['Shift'] });
	await expect(picked(page)).toHaveCount(2);
});

test('once something is picked a plain click adds instead of opening', async ({ page }) => {
	// Something selected IS the mode: no button to enter it, no modifier to hold.
	await openGrid(page);

	await page
		.locator('.tile')
		.nth(0)
		.click({ modifiers: ['Control'] });
	await page.locator('.tile').nth(1).click();

	await expect(picked(page)).toHaveCount(2);
	expect(new URL(page.url()).pathname, 'a click in a selection opened an asset').toBe('/browse');
});

test('clearing the bar puts every ring away', async ({ page }) => {
	await openGrid(page);

	await page
		.locator('.tile')
		.nth(0)
		.click({ modifiers: ['Control'] });
	await page
		.locator('.tile')
		.nth(1)
		.click({ modifiers: ['Control'] });
	await expect(picked(page)).toHaveCount(2);

	await page.getByRole('button', { name: 'Clear selection' }).click();

	await expect(picked(page)).toHaveCount(0);
	await expect(bar(page)).toBeHidden();
});

/* The actions run over everything picked, not just the first: asserted on the requests, since a
 * screen can look right after acting on one of six. */

/** Pick the first `count` tiles, and wait for the bar to agree. */
/**
 * The two lists the bar draws its Auto-enrich button from, answered and drawn. Asked for before
 * the page is opened and awaited once the bar is up: until both are in, the button is a plain
 * press, and a bar read then is not the bar the page settles on.
 */
function barLists(page: Page) {
	const answered = ['/api/stash-boxes', '/api/music/lookup'].map((path) =>
		page.waitForResponse((answer) => new URL(answer.url()).pathname === path)
	);
	return async () => {
		for (const one of await Promise.all(answered)) await one.finished();
		// A frame, twice: the answer is drawn on the tick after it is read.
		await page.evaluate(
			() => new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn)))
		);
	};
}

async function pickFirst(page: Page, count: number) {
	for (let index = 0; index < count; index += 1) {
		await page
			.locator('.tile')
			.nth(index)
			.click({ modifiers: ['ControlOrMeta'] });
	}
	await expect(bar(page)).toContainText(`${count} ${count === 1 ? 'file' : 'files'} selected`);
}

test('the sharing panel opens on every picked file, not on the first', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/sharing/users', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify([{ id: 'g1', username: 'sam', role: 'guest' }])
		})
	);
	const asked: string[] = [];
	await page.route('**/api/sharing/on', (route) => {
		const { things } = route.request().postDataJSON() as { things: { object_id: string }[] };
		asked.push(...things.map((one) => one.object_id));
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify(things.map(() => ({ grants: [], groups: [] })))
		});
	});

	await pickFirst(page, 3);
	/* Behind the bar's three dots (`barShape`). */
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: 'Share' }).click();

	await expect(page.locator('.share-sheet')).toBeVisible();
	await expect.poll(() => [...asked].sort()).toEqual(['a1', 'a2', 'a3']);
	// It counts them rather than naming one.
	await expect(page.locator('.share-sheet')).toContainText('3 files');
});

test('and Apply writes a grant for each of them', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/sharing/users', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify([{ id: 'g1', username: 'sam', role: 'guest' }])
		})
	);
	await page.route('**/api/sharing?*', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: '[]' })
	);
	const written: string[] = [];
	await page.route('**/api/sharing/selection', (route) => {
		const { things } = route.request().postDataJSON() as { things: { object_id: string }[] };
		written.push(...things.map((one) => one.object_id));
		return route.fulfill({ status: 204 });
	});

	await pickFirst(page, 3);
	/* Behind the bar's three dots. */
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: 'Share' }).click();
	await expect(page.locator('.share-sheet')).toBeVisible();

	// The press itself writes nothing.
	await page
		.locator('.share-sheet')
		.getByRole('listitem')
		.filter({ hasText: 'sam' })
		.getByRole('button', { name: 'Share', exact: true })
		.click();
	expect(written).toEqual([]);

	await page
		.locator('.share-sheet')
		.getByRole('button', { name: /^Apply/ })
		.click();
	await expect(page.locator('.share-sheet')).toBeHidden();
	expect(written.sort()).toEqual(['a1', 'a2', 'a3']);
});

test('the menu favourites every picked file, not the one under the pointer', async ({ page }) => {
	/* Favorite uses the same `targetIds` as every action in the menu. */
	await openGrid(page);
	/* ONE request naming all three, the ids in the body. */
	let hearted: string[] = [];
	await page.route('**/api/assets/favorite', (route) => {
		hearted = route.request().postDataJSON().asset_ids;
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: hearted.length, skipped: 0, vault_locked: false })
		});
	});

	await pickFirst(page, 3);
	await page.locator('.tile').first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Add to' }).hover();
	await page.getByRole('menuitem', { name: 'Favorites', exact: true }).click();

	await expect.poll(() => hearted.length).toBe(3);
	expect([...hearted].sort()).toEqual(['a1', 'a2', 'a3']);
});

test('a selection lets go once its action has run', async ({ page }) => {
	/* The bar and rings go once Favorite has run, so the next click acts on nothing stale. */
	await openGrid(page);
	await page.route('**/api/assets/favorite', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 3, skipped: 0, vault_locked: false })
		})
	);

	await pickFirst(page, 3);
	/* "Add to" opens a SHEET here, since a bar addresses a set (`FileVerbs`). */
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Favorites' }).click();

	await expect(bar(page)).toBeHidden();
	await expect(picked(page)).toHaveCount(0);
});

test('the bar reads: what is picked, the rest of the question, then what can be done', async ({
	page
}) => {
	/* The order, read off the bar's text: the count, take the whole query, then the verbs, with
	 * select-all left of Add to. */
	await openGrid(page);
	await pickFirst(page, 3);

	const text = (await bar(page).innerText()).replace(/\s+/g, ' ');
	expect(text).toContain('3 files selected');
	expect(text.indexOf('3 files selected')).toBeLessThan(text.indexOf('Select all'));
	expect(text.indexOf('Select all')).toBeLessThan(text.indexOf('Add to'));
	expect(text, 'the rating is the mark alone in the bar').not.toContain('Rating');
});

/* The bar at every width from the widest window to the narrowest that is not a phone, over a pick
 * whose question is far bigger than the page, the longest line it draws. */
for (const width of [2286, 1400, 1100, 960, 768]) {
	test(`the bar draws every verb whole on one line, and never scrolls, at ${width}`, async ({
		page
	}) => {
		await openGrid(page);
		await page.route('**/api/assets?*', (route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({ items: ASSETS, total: 234_448, limit: 50, offset: 0 })
			})
		);
		await page.route('**/api/assets/sizes', (route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({ size_bytes: 4_800_000_000, counted: ASSETS.length })
			})
		);
		await page.setViewportSize({ width, height: 900 });
		await page.reload();
		await expect(page.locator('.tile').first()).toBeVisible();
		await pickFirst(page, ASSETS.length);
		await expect(bar(page).locator('.size')).toContainText('4.8 GB');

		/* By name, whatever the bar has room to draw of each. */
		for (const name of ['Play', 'Remove', 'Add to', `More for ${ASSETS.length} files`])
			await expect(bar(page).getByRole('button', { name, exact: true })).toBeVisible();
		for (const name of ['Select 1,000 of 234,448', 'Select all 234,448'])
			await expect(bar(page).getByRole('button', { name })).toBeVisible();

		const drawn = await bar(page).evaluate((node) => {
			const edge = node.getBoundingClientRect();
			const presses = [...node.querySelectorAll('button')].map((one) => ({
				name: one.getAttribute('aria-label') ?? one.textContent?.trim(),
				box: one.getBoundingClientRect()
			}));
			return {
				spills: node.scrollWidth > node.clientWidth,
				strips: node.querySelectorAll('[data-scroll-area-viewport]').length,
				outside: presses
					.filter(({ box }) => box.left < edge.left || box.right > edge.right)
					.map((one) => one.name),
				heights: [...new Set(presses.map(({ box }) => Math.round(box.height)))],
				room: edge.left >= 0 && edge.right <= window.innerWidth
			};
		});
		expect(drawn).toEqual({ spills: false, strips: 0, outside: [], heights: [36], room: true });
	});
}

test('the bar gives way in order as it narrows: size, total, then words for glyphs', async ({
	page
}) => {
	await openGrid(page);
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS, total: 234_448, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/sizes', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ size_bytes: 4_800_000_000, counted: ASSETS.length })
		})
	);
	await page.reload();
	await expect(page.locator('.tile').first()).toBeVisible();
	await pickFirst(page, ASSETS.length);
	await expect(bar(page).locator('.size')).toContainText('4.8 GB');

	/* The screen's own room, narrowed as a panel beside it narrows it. */
	const roomTo = (width: number | null) =>
		bar(page).evaluate((node, to) => {
			const screen = (node as HTMLElement).offsetParent as HTMLElement;
			screen.style.maxInlineSize = to === null ? '' : `${to}px`;
		}, width);
	const seen: string[] = [];
	for (let width = 1200; width >= 480; width -= 20) {
		await roomTo(width);
		await page.evaluate(
			() => new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn)))
		);
		const now = (await bar(page).getAttribute('data-gives-way')) ?? '0';
		if (seen.at(-1) !== now) seen.push(now);
	}
	expect(seen, 'a step was skipped, or came back as the bar narrowed').toEqual([
		'0',
		'1',
		'2',
		'3'
	]);
	expect(await bar(page).evaluate((node) => node.scrollWidth - node.clientWidth)).toBe(0);

	/* At the last step a press is its glyph, named on hover as every glyph-only control is. */
	const play = bar(page).getByRole('button', { name: 'Play', exact: true });
	await play.hover();
	await expect(page.getByRole('tooltip')).toHaveText('Play');

	/* And all of it comes back with the room. */
	await roomTo(null);
	await expect(bar(page)).toHaveAttribute('data-gives-way', '0');
	await expect(bar(page)).toContainText('Select 1,000 of 234,448');
});

test('on a phone the bar stays inside the window', async ({ page }) => {
	await page.setViewportSize({ width: 393, height: 800 });
	await openGrid(page);
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS, total: 234_448, limit: 50, offset: 0 })
		})
	);
	await page.reload();
	await expect(page.locator('.tile').first()).toBeVisible();
	await pickFirst(page, ASSETS.length);
	const box = (await bar(page).boundingBox())!;
	expect(box.x).toBe(393 - (box.x + box.width));
});

/* A phone's lines give way in the bar's one order, the size and then the offers' totals, each whole
 * or not there at all. */
for (const { width, offer, sized } of [
	{ width: 393, offer: 'Select 1,000 of 234,448', sized: true },
	{ width: 360, offer: 'Select 1,000', sized: false }
]) {
	test(`on a phone ${width} wide no word on the bar is cut short`, async ({ page }) => {
		const many = Array.from({ length: 250 }, (_, at) => ({ ...ASSETS[0], id: `m${at}` }));
		await openGrid(page);
		await page.route('**/api/assets?*', (route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({ items: many, total: 234_448, limit: 250, offset: 0 })
			})
		);
		await page.route('**/api/assets/sizes', (route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({ size_bytes: 4_800_000_000, counted: many.length })
			})
		);
		await page.reload();
		await page
			.locator('.tile')
			.first()
			.click({ modifiers: ['ControlOrMeta'] });
		await page.keyboard.press('ControlOrMeta+a');
		await expect(bar(page)).toContainText('250 files selected');
		await expect(bar(page).locator('.size')).toContainText('4.8 GB');
		await page.setViewportSize({ width, height: 800 });
		await expect(bar(page).getByRole('button', { name: 'More for 250 files' })).toBeVisible();

		/* A part taken out of sight on purpose is clipped to a hairline, and is not a cut. */
		const cut = () =>
			bar(page).evaluate((node) =>
				[node, ...node.querySelectorAll<HTMLElement>('*')]
					.filter((one) => one.clientWidth > 0 && getComputedStyle(one).clipPath === 'none')
					.filter((one) => one.scrollWidth > one.clientWidth)
					.map((one) => one.textContent?.trim())
			);
		await expect.poll(cut, 'words on the bar are cut short').toEqual([]);
		await expect(bar(page).locator('.size')).toBeVisible({ visible: sized });
		const drawn = await bar(page)
			.locator('.all button')
			.first()
			.evaluate((node) =>
				[...node.querySelectorAll('.of')].some((of) => getComputedStyle(of).clipPath !== 'none')
					? 'Select 1,000'
					: node.textContent?.trim()
			);
		expect(drawn).toBe(offer);
	});
}

test('every press on the bar stands on one ground', async ({ page }) => {
	await openGrid(page);
	await pickFirst(page, 3);
	const ground = (name: string) =>
		bar(page)
			.getByRole('button', { name, exact: true })
			.evaluate((node) => {
				const style = getComputedStyle(node);
				return [style.backgroundColor, style.fontWeight, style.borderBlockStartWidth].join(' ');
			});
	const play = await ground('Play');
	expect(await ground('Add to')).toBe(play);
	expect(await ground('More for 3 files')).toBe(play);
});

test('Play is a press and an arrow: the arrow opens Open in Theater, and the dots do not', async ({
	page
}) => {
	await openGrid(page);
	await pickFirst(page, 4);

	await bar(page).getByRole('button', { name: 'More for 4 files' }).click();
	await expect(page.getByRole('menu').getByRole('menuitem', { name: 'Hide' })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: /in Theater/ })).toHaveCount(0);
	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toHaveCount(0);

	await bar(page).getByRole('button', { name: 'More ways to play' }).click();
	const row = page.getByRole('menuitem', { name: 'Open in Theater' });
	await expect(row).not.toContainText('left out');
	await row.click();
	await expect(page).toHaveURL(/\/theater$/);
});

test('a right-click on the picks lists Play, and Open in Theater right below it', async ({
	page
}) => {
	await openGrid(page);
	await pickFirst(page, 2);
	await page.locator('.tile').first().click({ button: 'right' });
	const rows = page.getByRole('menu').getByRole('menuitem');
	await expect(rows.nth(0)).toContainText('Play');
	await expect(rows.nth(1)).toContainText('Open in Theater');
});

/* Every other verb on the bar, each asserted on the request it sends. */

test('the stars rate every picked file with the value chosen', async ({ page }) => {
	await openGrid(page);
	const rated: { ids: string[]; rating: number | null }[] = [];
	await page.route('**/api/assets/rating', (route) => {
		const sent = route.request().postDataJSON();
		rated.push({ ids: sent.asset_ids, rating: sent.rating });
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: sent.asset_ids.length, skipped: 0, vault_locked: false })
		});
	});

	await pickFirst(page, 3);
	// Behind the bar's three dots, in a flyout portalled to the end of the document.
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: 'Rating' }).hover();
	await page.getByRole('menuitemradio', { name: '3 stars' }).click();

	// ONE request naming all three.
	await expect.poll(() => rated.length).toBe(1);
	expect([...rated[0].ids].sort()).toEqual(['a1', 'a2', 'a3']);
	// One value for the set: the third of five stars is 6 of ten.
	expect(new Set(rated.map((one) => one.rating))).toEqual(new Set([6]));
});

test('Hide hides every picked file rather than the first', async ({ page }) => {
	await openGrid(page);
	const hidden: { ids: string[]; vault: boolean }[] = [];
	await page.route('**/api/assets/vault', (route) => {
		const sent = route.request().postDataJSON();
		hidden.push({ ids: sent.asset_ids, vault: sent.vault });
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: sent.asset_ids.length, skipped: 0, vault_locked: false })
		});
	});

	await pickFirst(page, 3);
	/* Behind the bar's three dots. */
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: 'Hide' }).click();

	// ONE request naming all three.
	await expect.poll(() => hidden.length).toBe(1);
	expect([...hidden[0].ids].sort()).toEqual(['a1', 'a2', 'a3']);
	expect(hidden[0].vault).toBe(true);
});

test('Add to Collection puts every picked file in the one chosen', async ({ page }) => {
	await openGrid(page);
	await page.route('**/api/collections*', (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			// A page, not a bare list.
			body: JSON.stringify({
				items: [{ id: 'c1', name: 'Summer', item_count: 0 }],
				total: 1,
				limit: 50,
				offset: 0
			})
		});
	});
	let written: { asset_ids: string[] } | null = null;
	await page.route('**/api/collections/c1/items', (route) => {
		written = route.request().postDataJSON();
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 3 })
		});
	});

	await pickFirst(page, 3);
	/* "Add to", then the flyout over the whole set. */
	await bar(page).getByRole('button', { name: 'Add to' }).click();
	await page.getByRole('menuitem', { name: 'Collection' }).click();
	const flyout = page.locator('.pick');
	await expect(flyout).toBeVisible();
	expect(written).toBeNull();
	await flyout.getByRole('menuitemcheckbox', { name: 'Summer' }).click();

	await expect.poll(() => written).not.toBeNull();
	expect(written!.asset_ids.slice().sort()).toEqual(['a1', 'a2', 'a3']);
});

test('Delete asks first, and then deletes every picked file', async ({ page }) => {
	/* The one destructive verb: no request may go out on the press that opens the confirm. */
	await openGrid(page);
	/* ONE request with the ids sent, not a DELETE per file. */
	const asked: string[][] = [];
	await page.route('**/api/assets/delete', (route) => {
		asked.push((route.request().postDataJSON() as { asset_ids: string[] }).asset_ids);
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ removed: 3, refused: 0, reason: null })
		});
	});

	await pickFirst(page, 3);
	await bar(page).getByRole('button', { name: 'Remove' }).click();

	// Opening the question destroys nothing.
	expect(asked).toEqual([]);

	await page.getByRole('button', { name: 'Remove from Sift' }).click();

	await expect.poll(() => asked.length).toBe(1);
	expect([...asked[0]].sort()).toEqual(['a1', 'a2', 'a3']);
});

test('Save downloads every picked file, not just the first', async ({ page }) => {
	/* Watched as browser downloads, not requests. Each file is asked for first with a HEAD, so
	 * these fixture ids are answered here or all of them read as gone. */
	await openGrid(page);
	await page.route('**/api/assets/*/save-to-device', (route) =>
		route.fulfill({ status: 200, contentType: 'application/octet-stream', body: 'a file' })
	);
	const asked: string[] = [];
	page.on('download', (download) => {
		asked.push(download.url().split('/assets/')[1].split('/')[0]);
	});

	await pickFirst(page, 3);
	/* Behind the bar's three dots. */
	await bar(page).getByRole('button', { name: 'More for 3 files' }).click();
	await page.getByRole('menuitem', { name: /^(Save|Download)/ }).click();

	await expect.poll(() => asked.length).toBe(3);
	expect(asked.sort()).toEqual(['a1', 'a2', 'a3']);
});

/** Every verb the bar offers over two files, its own buttons and then the rows behind its dots. */
async function offered(page: Page): Promise<string[]> {
	const buttons = await bar(page).getByRole('button').allTextContents();
	await bar(page).getByRole('button', { name: 'More for 2 files' }).click();
	await expect(page.getByRole('menuitem', { name: 'Run task' })).toBeVisible();
	const rows = await page.getByRole('menu').getByRole('menuitem').allTextContents();
	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toHaveCount(0);
	return [...buttons, ...rows];
}

test('Recently viewed offers the same verbs as the grid', async ({ page }) => {
	/* Recently viewed is the grid narrowed to `viewed=yes`, so its bar must equal the grid's. */
	const landed = barLists(page);
	await openGrid(page);

	// Read once the lists the bar asks the server for have landed.
	await pickFirst(page, 2);
	await landed();
	const fromGrid = await offered(page);
	await page.getByRole('button', { name: 'Clear selection' }).click();

	// The same endpoint, narrowed.
	const landedAgain = barLists(page);
	await page.goto('/recent');
	const watched = page.locator('.frame-body-inner');
	await expect(watched.locator('.tile').first()).toBeVisible();
	for (let index = 0; index < 2; index += 1) {
		await watched
			.locator('.tile')
			.nth(index)
			.click({ modifiers: ['ControlOrMeta'] });
	}
	await expect(bar(page)).toContainText('2 files selected');
	// Its own page asks for the same lists again.
	await landedAgain();
	const fromWatched = await offered(page);

	expect(fromWatched).toEqual(fromGrid);
	// Not two bars agreeing on nothing.
	expect(fromWatched.length).toBeGreaterThan(3);
});

test('on a narrow window a mouse opens the stars with a press, and the press picks none', async ({
	page
}) => {
	/* The stars take the sheet's place, so opened by a pointer passing over Rating they were under
	 * the press on its way, which then picked one. */
	await openGrid(page);
	let rated = 0;
	await page.route('**/api/assets/rating', (route) => {
		rated += 1;
		return route.fulfill({ status: 200, contentType: 'application/json', body: '{"changed":2}' });
	});
	await pickFirst(page, 2);
	await page.setViewportSize({ width: 420, height: 900 });
	await bar(page).getByRole('button', { name: 'More for 2 files' }).click();
	const row = page.getByRole('menuitem', { name: 'Rating' });
	await expect(row).toBeVisible();
	const stars = page.getByRole('menuitemradio', { name: '3 stars' });

	await row.hover();
	await page.waitForTimeout(400);
	await expect(stars).toBeHidden();
	await expect(row).toBeFocused();

	await page.mouse.down();
	await page.waitForTimeout(160);
	await page.mouse.up();
	await expect(stars).toBeVisible();
	await page.waitForTimeout(300);
	expect(rated).toBe(0);
	await stars.click();
	await expect.poll(() => rated).toBe(1);
});

/* Everything the question matches, kept by the server: the offer, the bar with it, and every tile. */
for (const width of [2286, 420]) {
	test(`every file that matches is picked by one press, at ${width}`, async ({ page }, info) => {
		await openGrid(page);
		await page.route('**/api/assets?*', (route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({ items: ASSETS, total: 234_448, limit: 50, offset: 0 })
			})
		);
		await page.route('**/api/selections**', (route) =>
			route.fulfill({
				status: route.request().method() === 'DELETE' ? 204 : 200,
				contentType: 'application/json',
				body:
					route.request().method() === 'DELETE'
						? ''
						: JSON.stringify({ id: 'sel', files: 234_448, state: 'ready', task: null })
			})
		);
		await page.reload();
		await expect(page.locator('.tile').first()).toBeVisible();
		await pickFirst(page, 1);
		await page.setViewportSize({ width, height: 900 });
		await page.screenshot({ path: info.outputPath('offered.png') });

		const fits = () => bar(page).evaluate((node) => node.scrollWidth <= node.clientWidth);
		expect(await fits()).toBe(true);
		await bar(page).getByRole('button', { name: 'Select all 234,448' }).click();
		await expect(bar(page)).toContainText('234,448 files selected');
		await expect(picked(page)).toHaveCount(ASSETS.length);
		await expect(bar(page).locator('.all')).toHaveCount(0);
		expect(await fits()).toBe(true);
		await page.screenshot({ path: info.outputPath('picked.png') });

		await page.locator('.tile').first().click();
		await expect(bar(page)).toContainText('234,447 files selected');

		// A message over the bar covers none of it.
		await page.route('**/api/assets/favorite', (route) => route.fulfill({ status: 503 }));
		await bar(page).getByRole('button', { name: 'Add to' }).click();
		await page.getByRole('menuitem', { name: 'Favorites' }).click();
		const toast = page.locator('.toast');
		await expect(toast).toBeVisible();
		await expect
			.poll(async () => {
				const over = (await toast.boundingBox())!;
				return over.y + over.height - (await bar(page).boundingBox())!.y;
			})
			.toBeLessThanOrEqual(0);
		await page.screenshot({ path: info.outputPath('message.png') });

		// One Escape for the menu, and the next lets go of the selection.
		await bar(page).getByRole('button', { name: 'More for 234,447 files' }).click();
		await expect(page.getByRole('menu')).toBeVisible();
		await page.keyboard.press('Escape');
		await expect(page.getByRole('menu')).toHaveCount(0);
		await page.waitForTimeout(400);
		await page.keyboard.press('Escape');
		await expect(bar(page)).toBeHidden();
		await expect(picked(page)).toHaveCount(0);
	});
}
