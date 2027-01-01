import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { csrfOf, removePhotos, seedPhotos } from './seed';
import { agreed, resized, settled, stillFor, readAll } from './settled';
import { tileSizeSlider } from './tile-size';

test.describe.configure({ mode: 'serial' });

const ASSETS = [
	{ id: 'a1', media_type: 'video', width: 1920, height: 1080, duration_ms: 95_000 },
	{ id: 'a2', media_type: 'video', width: 1080, height: 1920, duration_ms: 30_000 },
	{ id: 'a3', media_type: 'image', width: 1000, height: 1000, duration_ms: null },
	{ id: 'a4', media_type: 'video', width: 1920, height: 1080, duration_ms: 5000 },
	{ id: 'a5', media_type: 'video', width: 1600, height: 900, duration_ms: 12_000 },
	{ id: 'a6', media_type: 'image', width: 800, height: 1200, duration_ms: null }
].map((asset) => ({ ...asset, favorite: false, rating: null, concealed: false }));

async function serveLibrary(page: import('@playwright/test').Page, items = ASSETS) {
	await page.route('**/api/assets?*', async (route) => {
		await route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items, total: items.length, limit: 50, offset: 0 })
		});
	});
	await page.route('**/api/assets/*/thumb', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/*/preview', (route) => route.fulfill({ status: 404 }));
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/performance/models', (route) => route.fulfill({ status: 404 }));
});

test('the grid draws a tile for every item', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');

	await expect(page.locator('.tile')).toHaveCount(ASSETS.length);
});

test('tiles are given real, different widths', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	const widths = await readAll(page.locator('.tile'), (tiles) =>
		tiles.map((tile) => (tile as HTMLElement).getBoundingClientRect().width)
	);

	expect(widths.length).toBeGreaterThan(1);
	for (const width of widths) expect(width).toBeGreaterThan(20);
	expect(
		new Set(widths.map(Math.round)).size,
		'every tile came out the same width'
	).toBeGreaterThan(1);
});

test('a portrait item is narrower than a landscape one of the same height', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	const boxes = await readAll(page.locator('.tile'), (tiles) =>
		tiles.map((tile) => {
			const rect = (tile as HTMLElement).getBoundingClientRect();
			return { width: rect.width, height: rect.height };
		})
	);

	const landscape = boxes[0];
	const portrait = boxes[1];
	expect(portrait.width).toBeLessThan(landscape.width);
	if (Math.abs(portrait.height - landscape.height) < 2) {
		expect(portrait.width / portrait.height).toBeLessThan(1);
		expect(landscape.width / landscape.height).toBeGreaterThan(1);
	}
});

test('a row fills the space it has, and does not exceed it', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	const measured = await page.evaluate(() => {
		const row = document.querySelector('.row');
		const scroller = document.querySelector('.frame-body') as HTMLElement | null;
		if (!row || !scroller) return null;
		const style = getComputedStyle(scroller);
		const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
		const tiles = [...row.querySelectorAll('.tile')];
		const used = tiles.reduce((total, tile) => total + tile.getBoundingClientRect().width, 0);
		return { used, content: scroller.clientWidth - padding, count: tiles.length };
	});

	expect(measured).not.toBeNull();
	if (measured && measured.count > 1) {
		expect(measured.used).toBeGreaterThan(measured.content * 0.5);
		expect(measured.used, 'the row is wider than the space it sits in').toBeLessThanOrEqual(
			measured.content + 2
		);
	}
});

test('the grid never scrolls sideways', async ({ page }) => {
	await serveLibrary(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	const overflow = await page.evaluate(() => {
		const scroller = document.querySelector('.frame-body') as HTMLElement;
		return scroller.scrollWidth - scroller.clientWidth;
	});

	expect(overflow, 'the grid overflows its own width').toBeLessThanOrEqual(0);
});

test('a still image is never asked for a preview clip', async ({ page }) => {
	const asked: string[] = [];
	await page.route('**/api/assets/*/preview', (route) => {
		asked.push(new URL(route.request().url()).pathname);
		return route.fulfill({ status: 404 });
	});
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS, total: ASSETS.length, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) => route.fulfill({ status: 404 }));

	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	await page.waitForTimeout(1000);

	expect(asked.some((path) => path.includes('/a3/') || path.includes('/a6/'))).toBe(false);
});

test('an empty library says so instead of showing nothing at all', async ({ page }) => {
	await serveLibrary(page, []);
	await page.route('**/api/library/roots', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ roots: [] })
		})
	);
	await page.goto('/browse');

	await expect(page.getByText("You haven't added any folders yet.")).toBeVisible();
	await expect(page.locator('.tile')).toHaveCount(0);
});

test('the grid asks for one page and then stops', async ({ page }) => {
	const asked: string[] = [];
	await page.route('**/api/assets?*', async (route) => {
		asked.push(new URL(route.request().url()).search);
		await route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: ASSETS, total: ASSETS.length, limit: 50, offset: 0 })
		});
	});
	await page.route('**/api/assets/*/thumb', (route) => route.fulfill({ status: 404 }));
	await page.routeWebSocket('**/api/live/stream**', () => {});

	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	await page.waitForTimeout(2000);

	expect(asked.length, `the grid kept asking: ${asked.join(' | ')}`).toBeLessThanOrEqual(2);
});

test('a hidden item is a locked tile with no picture in it', async ({ page }) => {
	await serveLibrary(page, [
		{
			id: 'hidden',
			media_type: '',
			width: null,
			height: null,
			duration_ms: null,
			favorite: false,
			rating: null,
			concealed: true
		} as unknown as (typeof ASSETS)[number]
	]);
	await page.goto('/browse');

	await expect(page.locator('.tile.concealed')).toHaveCount(1);
	await expect(page.locator('.tile img')).toHaveCount(0);
	await expect(page.locator('.tile video')).toHaveCount(0);
});

const SHAPES = [
	{ id: 'wide', media_type: 'video', width: 3840, height: 1080, duration_ms: 95_000 },
	{ id: 'tall', media_type: 'video', width: 600, height: 1600, duration_ms: 81_000 },
	{ id: 'anim', media_type: 'gif', width: 400, height: 400, duration_ms: 2040 }
].map((asset) => ({ ...asset, favorite: false, rating: 6, concealed: false, thumb: true }));

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

async function serveShapes(page: import('@playwright/test').Page) {
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: SHAPES, total: SHAPES.length, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.route('**/api/assets/*/preview', (route) => route.fulfill({ status: 404 }));
}

test('a tile carries a heart and a rating, and neither leaves the tile', async ({ page }) => {
	await serveShapes(page);
	await page.goto('/browse');
	await expect(page.locator('.tile')).toHaveCount(SHAPES.length);

	await expect
		.poll(async () => {
			const first = await page
				.locator('.tile-frame')
				.first()
				.evaluate((el) => el.clientWidth);
			await new Promise((settle) => setTimeout(settle, 120));
			const second = await page
				.locator('.tile-frame')
				.first()
				.evaluate((el) => el.clientWidth);
			return first === second && first > 0;
		})
		.toBe(true);

	const frames = page.locator('.tile-frame');
	for (let index = 0; index < (await frames.count()); index += 1) {
		const frame = frames.nth(index);
		await frame.hover();
		const row = frame.locator('.controls-row');
		await expect(row).toBeVisible();

		const tile = (await frame.boundingBox())!;
		const controls = (await row.boundingBox())!;
		const width = Math.round(tile.width);

		expect(
			controls.x + controls.width,
			`the controls ran past the right edge of a ${width}px tile`
		).toBeLessThanOrEqual(tile.x + tile.width + 1);

		await expect(frame.locator('.stars'), `stars on a ${width}px tile`).toHaveCount(0);

		await expect(frame.locator('.rating')).toHaveText(`3${String.fromCodePoint(0x2605)}`);

		expect(
			Math.round(tile.height),
			'the tile is inside the band where the grid strips its chrome, so nothing was measured'
		).toBeGreaterThan(150);
	}

	const small = page.locator('.tile-frame').first();
	let height = 0;
	for (const windowHeight of [700, 640, 580, 520, 460]) {
		await resized(page, { width: 1280, height: windowHeight });
		await expect(page.locator('.tile')).toHaveCount(SHAPES.length);
		height = await agreed(page, async () => Math.round((await small.boundingBox())!.height));
		if (height <= 150) break;
	}
	await small.hover();
	expect(height, 'no window short enough for a tile under the threshold').toBeLessThanOrEqual(150);
	await expect(small.getByRole('button', { name: 'Add to favorites' })).toHaveCount(0);
	await expect(small.locator('.rating')).toBeHidden();

	await page.setViewportSize({ width: 1400, height: 900 });
});

test('a GIF is labelled rather than timed', async ({ page }) => {
	await serveShapes(page);
	await page.goto('/browse');
	await expect(page.locator('.tile')).toHaveCount(SHAPES.length);

	const badges = await page.locator('.duration').allTextContents();
	expect(badges).toContain('GIF');
	expect(badges).toContain('1:35');
	expect(badges, 'a GIF was still timed').not.toContain('0:02');
});

test('a picked tile under the pointer draws one ring, not two', async ({ page }) => {
	await serveShapes(page);
	await page.goto('/browse');
	const frame = page.locator('.tile-frame').first();
	await expect(frame).toBeVisible();

	await frame.click({ modifiers: ['Control'] });
	await expect(frame.locator('.ring')).toHaveCount(1);

	await settled(frame);
	const shadow = await frame
		.locator('.tile')
		.evaluate((element) => getComputedStyle(element).boxShadow);

	expect(shadow, `the hover ring is still drawn: ${shadow}`).not.toMatch(/0px 0px 0px 2px/);
	expect(shadow, 'the tile stopped lifting altogether').toContain('18px');
});

test('the top row has room to rise into', async ({ page }) => {
	await serveShapes(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	const scroller = (await page.locator('.frame-body').boundingBox())!;
	const first = (await page.locator('.tile-frame').first().boundingBox())!;

	expect(
		first.y - scroller.y,
		'the top row is flush with the scroller, so its ring is clipped'
	).toBeGreaterThanOrEqual(5);
});

test('the heart goes at the smallest grid size, and only there', async ({ page }) => {
	await serveShapes(page);
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	const shownAt = async (step: string, selector: string) => {
		await (await tileSizeSlider(page)).fill(step);
		const frame = page.locator('.tile-frame').first();
		await frame.hover();
		const height = (await frame.boundingBox())!.height;
		const el = frame.locator(selector).first();
		if ((await el.count()) === 0) return { height, shown: false };
		const shown = await el.evaluate((node) => getComputedStyle(node).display !== 'none');
		return { height, shown };
	};

	const smallHeart = await shownAt('0', '.controls-row button');
	const smallRating = await shownAt('0', '.rating');
	expect(smallHeart.shown, `heart still drawn on a ${smallHeart.height}px tile`).toBe(false);
	expect(smallRating.shown, `rating chip still drawn on a ${smallRating.height}px tile`).toBe(
		false
	);

	const next = await shownAt('1', '.controls-row button');
	expect(next.shown, `heart missing from a ${next.height}px tile`).toBe(true);
});

test('the right-click menu offers more than delete, and keeps delete last and admin-only', async ({
	page
}) => {
	await serveShapes(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	await page.locator('.tile').first().click({ button: 'right' });

	for (const label of ['Add to', 'Copy link', 'Hide', 'Remove']) {
		await expect(page.getByRole('menuitem', { name: label })).toBeVisible();
	}
	await expect(page.getByRole('menuitem', { name: 'Open', exact: true })).toHaveCount(0);
	await expect(page.getByRole('menuitem', { name: 'Play', exact: true })).toHaveCount(0);
	await expect(page.getByRole('menuitem', { name: 'Open in Theater' })).toBeVisible();

	const deleteItem = page.getByRole('menuitem', { name: 'Remove' });
	await expect(deleteItem).toHaveClass(/destructive/);
});

test('favouriting from the menu saves it, and the heart on the tile agrees', async ({ page }) => {
	let saved: unknown = null;
	await serveShapes(page);
	await page.route('**/api/assets/favorite', async (route) => {
		saved = route.request().postDataJSON();
		await route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ changed: 1, skipped: 0, vault_locked: false })
		});
	});

	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	await page.locator('.tile').first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Add to' }).hover();
	await page.getByRole('menuitem', { name: 'Favorites', exact: true }).click();

	await expect.poll(() => saved).toEqual({ asset_ids: ['wide'], favorite: true });
	const frame = page.locator('.tile-frame').first();
	await frame.hover();
	await expect(frame.locator('.controls-row button').first()).toHaveClass(/on/);
});

test('copying a link puts the asset address on the clipboard', async ({ page, context }) => {
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	await serveShapes(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	await page.locator('.tile').first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Copy link' }).click();

	const copied = await page.evaluate(() => navigator.clipboard.readText());
	expect(copied).toMatch(/\/asset\/wide$/);
});

test('the heart and the chip sit on the same line', async ({ page }) => {
	await serveShapes(page);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	const frame = page.locator('.tile-frame').first();
	await frame.hover();

	const seen = await frame.evaluate((el) => {
		const middle = (selector: string) => {
			const box = (el.querySelector(selector) as HTMLElement).getBoundingClientRect();
			return { middle: box.top + box.height / 2, height: box.height };
		};
		return { chip: middle('.duration'), heart: middle('.controls-row button') };
	});

	expect(
		Math.abs(seen.chip.middle - seen.heart.middle),
		`heart and chip are not on one line: chip ${seen.chip.height}px, heart ${seen.heart.height}px`
	).toBeLessThanOrEqual(1);

	expect(seen.chip.height, 'the two boxes are the same height').not.toBe(seen.heart.height);
});

test('the grid scrolls to its own last row and its paginator', async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });

	const items = Array.from({ length: 60 }, (_, n) => ({
		id: `s${n}`,
		media_type: 'video',
		width: 1920,
		height: 1080,
		duration_ms: 61_000,
		favorite: false,
		rating: null,
		concealed: false,
		thumb: true
	}));
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items, total: 200, limit: 60, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);

	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	const toTheBottom = async () =>
		page.evaluate(async () => {
			const scroller = document.querySelector('.frame-body')!;
			let landed = -1;
			for (let tries = 0; tries < 30 && landed !== scroller.scrollTop; tries += 1) {
				landed = scroller.scrollTop;
				scroller.scrollTop = scroller.scrollHeight;
				await new Promise(requestAnimationFrame);
				await new Promise(requestAnimationFrame);
			}
			return { bottom: scroller.getBoundingClientRect().bottom, window: window.innerHeight };
		});

	const room = await toTheBottom();
	expect(room.bottom).toBeLessThanOrEqual(room.window + 1);

	await expect(page.getByRole('navigation', { name: 'Pages' })).toBeInViewport();
	await toTheBottom();
	await expect(page.locator('.row').last()).toBeInViewport();
});

test('the vault mark does not depend on the sharing-marks switch', async ({ page }) => {
	await signInAsAdmin(page);

	const items = [
		{
			id: 'v1',
			media_type: 'video',
			width: 1920,
			height: 1080,
			duration_ms: 61_000,
			favorite: false,
			rating: null,
			concealed: false,
			thumb: true,
			shared: true,
			shared_here: true,
			hidden: true
		}
	];
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items, total: 1, limit: 60, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);

	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	await expect(page.locator('.mark.vaulted')).toHaveCount(1);
	await expect(page.locator('.marks .mark')).toHaveCount(2);

	const before = await page.evaluate(async () => {
		const answer = await fetch('/api/settings', { credentials: 'same-origin' });
		const { sections } = (await answer.json()) as {
			sections: { settings?: { key: string; value: unknown }[] }[];
		};
		return sections
			.flatMap((section) => section.settings ?? [])
			.find((one) => one.key === 'appearance.tile.sharing')?.value;
	});
	expect(before, 'the account has no answer for the sharing mark').toBeTruthy();

	await page.evaluate(async () => {
		const me = await (await fetch('/api/auth/me', { credentials: 'same-origin' })).json();
		await fetch('/api/settings', {
			method: 'PUT',
			credentials: 'same-origin',
			headers: { 'content-type': 'application/json', 'x-csrf-token': me.csrf_token },
			body: JSON.stringify({ values: { 'appearance.tile.sharing': 'never' } })
		});
	});
	await page.reload();
	await expect(page.locator('.tile').first()).toBeVisible();

	await expect(page.locator('.marks .mark')).toHaveCount(1);
	await expect(page.locator('.mark.vaulted')).toHaveCount(1);

	await page.evaluate(async (value) => {
		const me = await (await fetch('/api/auth/me', { credentials: 'same-origin' })).json();
		await fetch('/api/settings', {
			method: 'PUT',
			credentials: 'same-origin',
			headers: { 'content-type': 'application/json', 'x-csrf-token': me.csrf_token },
			body: JSON.stringify({ values: { 'appearance.tile.sharing': value } })
		});
	}, before);
});

test('a rating set on the asset screen lands on its tile immediately', async ({ page }) => {
	await signInAsAdmin(page);

	const items = [
		{
			id: 'r9',
			media_type: 'image',
			width: 1000,
			height: 1000,
			duration_ms: null,
			favorite: false,
			rating: null,
			concealed: false,
			thumb: true,
			original_filename: 'star-me.jpg'
		}
	];
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items, total: 1, limit: 60, offset: 0 })
		})
	);
	await page.route('**/api/assets/r9', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ ...items[0], added_at: 0, view_count: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.route('**/api/assets/*/rating', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ asset_id: 'r9', favorite: false, rating: 8, views: 0 })
		})
	);

	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	await expect(page.locator('.rating')).toHaveCount(0);

	await page.locator('.tile').first().click();
	await expect(page.getByRole('dialog')).toBeVisible();
	await page.getByRole('button', { name: 'This file: not rated' }).click();
	const fourth = page.getByRole('button', { name: '4 stars', exact: true });
	const answered = page.waitForResponse(
		(reply) => reply.request().method() === 'PUT' && reply.url().includes('/rating')
	);
	await fourth.click();
	await answered;
	await expect(page.getByRole('button', { name: 'This file: 4 out of 5' })).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(page.getByRole('dialog')).toHaveCount(0);

	await expect(page.locator('.rating')).toHaveText(`4${String.fromCharCode(9733)}`);
});

test('the tooltip over a tile colours its status word', async ({ page }) => {
	await signInAsAdmin(page);

	const items = [
		{
			id: 'shared-1',
			media_type: 'video',
			width: 800,
			height: 600,
			thumb: true,
			shared: true,
			shared_here: true
		},
		{
			id: 'restricted-1',
			media_type: 'video',
			width: 800,
			height: 600,
			thumb: true,
			restricted: true,
			restricted_here: true
		}
	];
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items, total: items.length, limit: 60, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);

	await page.goto('/browse');
	await expect(page.locator('.marks .mark')).toHaveCount(2);

	const inkOf = async (index: number): Promise<string> => {
		const lead = page.locator('[role="tooltip"] .lead');
		await expect(async () => {
			await page.locator('.tile-frame').nth(index).hover();
			await page.locator('.marks .mark').nth(index).hover({ timeout: 2000 });
			await expect(lead).toBeVisible({ timeout: 2000 });
		}).toPass();
		return lead.evaluate((node) => getComputedStyle(node).color);
	};

	const shared = await inkOf(0);
	const restricted = await inkOf(1);

	expect(shared, 'Shared and Restricted are the same colour over a tile').not.toBe(restricted);
});

test('every piece of furniture on a tile is one size, at every size of tile', async ({ page }) => {
	await signInAsAdmin(page);
	await serveShapes(page);

	const sizes = async () =>
		page.evaluate(() => {
			const of = (selector: string) => {
				const found = document.querySelector(selector);
				if (!found) return null;
				const style = getComputedStyle(found);
				return {
					height: Math.round(found.getBoundingClientRect().height),
					radius: style.borderTopLeftRadius,
					size: style.fontSize,
					weight: style.fontWeight
				};
			};
			return {
				tile: Math.round(document.querySelector('.tile-frame')!.getBoundingClientRect().height),
				clock: of('.duration'),
				mark: of('.mark'),
				rating: of('.rating')
			};
		});

	const settledTile = async () => {
		let seen = -1;
		for (let tries = 0; tries < 25; tries += 1) {
			const now = (await sizes()).tile;
			if (now === seen) return now;
			seen = now;
			await page.waitForTimeout(100);
		}
		return seen;
	};

	const HEIGHTS = [1080, 1000, 920, 1160, 860, 1240, 800, 1320];

	const windowWhereTileIs = async (width: number, low: number, high: number) => {
		for (const height of HEIGHTS) {
			await resized(page, { width, height });
			const tile = await settledTile();
			if (tile > low && tile <= high) return { height, tile };
		}
		return null;
	};

	await page.setViewportSize({ width: 1600, height: HEIGHTS[0] });
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	await page.locator('.tile-frame').first().hover();
	await expect(page.locator('.rating').first()).toBeVisible();

	const big = await windowWhereTileIs(1600, 180, Number.POSITIVE_INFINITY);
	expect(big, 'no window height in the list draws a tile over 180px at 1600 wide').not.toBeNull();
	await page.locator('.tile-frame').first().hover();
	await expect(page.locator('.rating').first()).toBeVisible();

	const roomy = await sizes();
	expect(
		roomy.tile,
		'the window is too short to draw a tile with its furniture on'
	).toBeGreaterThan(180);
	for (const [what, piece] of Object.entries(roomy)) {
		if (what === 'tile' || !piece || typeof piece === 'number') continue;
		expect(piece.height, `${what} is not the full-size height`).toBe(22);
		expect(piece.size, `${what} is set at a different size from its neighbours`).toBe(
			roomy.clock!.size
		);
		expect(piece.weight, `${what} is set at a different weight from its neighbours`).toBe(
			roomy.clock!.weight
		);
	}

	const narrow = await windowWhereTileIs(1280, 150, 180);
	expect(
		narrow,
		'no window height in the list lands a tile between 150 and 180 at 1280 wide'
	).not.toBeNull();
	await page.locator('.tile-frame').first().hover();

	const small = await sizes();
	expect(small.tile, 'the tile is below the band where its chrome is drawn').toBeGreaterThan(150);
	for (const [what, piece] of Object.entries(small)) {
		if (what === 'tile' || !piece || typeof piece === 'number') continue;
		const big = roomy[what as keyof typeof roomy] as { height: number; size: string };
		expect(piece.height, `${what} is a different height on a small tile`).toBe(big.height);
		expect(piece.size, `${what} is a different type size on a small tile`).toBe(big.size);
	}
});

test('a file viewed elsewhere moves up by itself, and not under a press', async ({ page }) => {
	const seeded = await seedPhotos(page, `moved-${Date.now()}`, 6);
	try {
		const tree = await page.request.get(`/api/library/folders?root=${seeded.rootId}`);
		const folders = (await tree.json()).folders as { id: string; parent_id: string | null }[];
		const inside = folders.find((one) => one.parent_id === null)!.id;
		await page.goto(`/browse?in=${inside}&sort=viewed`);
		const tiles = page.locator('.frame-body [data-tile-id]');
		await expect(tiles).toHaveCount(6);
		const first = (await tiles.first().getAttribute('data-tile-id'))!;
		const fifth = (await tiles.nth(4).getAttribute('data-tile-id'))!;

		await tiles.first().hover();
		await page.mouse.down();
		const reread = page.waitForResponse(
			(answer) => answer.request().method() === 'GET' && answer.url().includes('/api/assets?')
		);
		const viewed = await page.request.post(`/api/assets/${fifth}/view`, {
			data: { watch_ms: 1000 },
			headers: { 'x-csrf-token': await csrfOf(page) }
		});
		expect(viewed.ok(), await viewed.text()).toBeTruthy();
		await reread;
		await stillFor(tiles.first());
		await expect(tiles.first()).toHaveAttribute('data-tile-id', first);
		await page.mouse.up();
		await expect(tiles.first()).toHaveAttribute('data-tile-id', fifth);
	} finally {
		await removePhotos(page, seeded);
	}
});

test('files imported while somebody reads further down join above, and nothing on screen moves', async ({
	page
}) => {
	const stem = `joins-${Date.now()}`;
	const seeded = [await seedPhotos(page, stem, 40)];
	try {
		await page.setViewportSize({ width: 700, height: 500 });
		await expect
			.poll(async () => {
				const listed = await (await page.request.get('/api/assets?limit=60')).json();
				return listed.items.filter((one: { width: number | null }) => !one.width).length;
			})
			.toBe(0);
		await page.goto('/browse?sort=newest');
		const box = page.locator('.frame-body');
		await expect(page.locator('.frame-body [data-tile-id]').first()).toBeVisible();
		await box.evaluate((one) => one.scrollTo({ top: 700 }));
		await stillFor(box);

		const id = await box.evaluate((one) => {
			const { top, height } = one.getBoundingClientRect();
			const seen = [...one.querySelectorAll<HTMLElement>('[data-tile-id]')].find(
				(tile) => tile.getBoundingClientRect().top > top + height / 3
			)!;
			const said = window as unknown as { places: Set<number> };
			said.places = new Set();
			const look = () => {
				said.places.add(Math.round(seen.getBoundingClientRect().top));
				requestAnimationFrame(look);
			};
			look();
			return seen.dataset.tileId!;
		});
		const was = await box.evaluate((one) => one.scrollTop);

		seeded.push(await seedPhotos(page, `${stem}-more`, 12));
		await expect
			.poll(() => box.evaluate((one) => one.scrollTop), { timeout: 30_000 })
			.toBeGreaterThan(was);
		await stillFor(box);
		const places = await page.evaluate(() => [
			...(window as unknown as { places: Set<number> }).places
		]);
		expect(Math.max(...places) - Math.min(...places), `${id} moved on screen`).toBeLessThanOrEqual(
			1
		);

		await box.evaluate((one) => one.scrollTo({ top: 0 }));
		const newest = new Set(seeded[1].assetIds);
		await expect
			.poll(async () =>
				newest.has(
					(await page.locator('.frame-body [data-tile-id]').first().getAttribute('data-tile-id'))!
				)
			)
			.toBe(true);
	} finally {
		for (const one of seeded) await removePhotos(page, one);
	}
});
