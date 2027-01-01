import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { stillFor } from './settled';
import { rewrite } from './routes';
import { tileSizeSlider } from './tile-size';

const WALLS = ['/browse', '/favorites', '/people', '/sites', '/tags', '/collections'] as const;

function files(count: number) {
	return Array.from({ length: count }, (_, at) => ({
		id: `f${at}`,
		media_type: 'video',
		width: 1920,
		height: 1080,
		duration_ms: 61_000,
		favorite: false,
		rating: null,
		concealed: false,
		thumb: true
	}));
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.route('**/api/performance/models', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: files(3), total: 3, limit: 60, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
});

async function frame(page: Page) {
	return page.evaluate(() => {
		const box = (selector: string) => {
			const element = document.querySelector(selector);
			if (!element) return null;
			const rect = element.getBoundingClientRect();
			return { top: Math.round(rect.top), bottom: Math.round(rect.bottom) };
		};
		return {
			body: box('.frame-body'),
			footer: box('.frame-footer'),
			inside: Boolean(document.querySelector('.frame-body .pager, .frame-body [class*="pager"]'))
		};
	});
}

test('the pager is below the scrolling body, on every wall', async ({ page }) => {
	for (const wall of WALLS) {
		await page.goto(wall);
		await expect(page.locator('.frame-footer')).toBeVisible();

		const { body, footer, inside } = await frame(page);
		expect(body, `${wall} has no scrolling body`).not.toBeNull();
		expect(footer, `${wall} has no footer`).not.toBeNull();

		expect(inside, `${wall} draws its pager inside the scroller`).toBe(false);
		expect(footer!.top, `${wall} draws its pager above the body`).toBeGreaterThanOrEqual(
			body!.bottom - 1
		);
	}
});

test('the frame reaches the bottom of the window on every wall', async ({ page }) => {
	for (const wall of [...WALLS, '/recent']) {
		await page.goto(wall);
		await expect(page.locator('.frame')).toBeVisible();

		const bottom = await page.evaluate(() =>
			Math.round(document.querySelector('.frame')!.getBoundingClientRect().bottom)
		);
		const height = page.viewportSize()!.height;
		expect(
			height - bottom,
			`${wall} ends ${height - bottom}px above the window, so something is drawn outside the frame`
		).toBeLessThanOrEqual(1);
	}
});

test('the pager lands in the same place on every wall, to the pixel', async ({ page }) => {
	const bottoms = new Map<string, number>();
	for (const wall of WALLS) {
		await page.goto(wall);
		await expect(page.locator('.frame-footer')).toBeVisible();
		const { footer } = await frame(page);
		bottoms.set(wall, footer!.top);
	}

	const seen = [...new Set(bottoms.values())];
	expect(
		seen.length,
		`the pager starts at different heights: ${[...bottoms].map(([w, y]) => `${w}=${y}`).join(', ')}`
	).toBe(1);
});

test('the footer band is the pager and nothing else', async ({ page }) => {
	for (const wall of WALLS) {
		await page.goto(wall);
		await expect(page.locator('.frame-footer')).toBeVisible();

		const { track, pager } = await page.evaluate(() => {
			const height = (selector: string) => {
				const element = document.querySelector(selector);
				return element ? Math.round(element.getBoundingClientRect().height) : -1;
			};
			return { track: height('.frame-footer'), pager: height('.pager') };
		});

		expect(pager, `${wall} draws no pager`).toBeGreaterThan(0);
		expect(track - pager, `${wall} pads ${track - pager}px around its pager`).toBe(0);
	}
});

test('a short page keeps the pager at the bottom, not under the last row', async ({ page }) => {
	await page.goto('/browse');
	await expect(page.locator('.tile')).toHaveCount(3);
	await expect(page.locator('.frame-footer')).toBeVisible();

	const { footer } = await frame(page);
	const height = page.viewportSize()!.height;
	expect(footer!.top, 'the pager climbed up to the content').toBeGreaterThan(height * 0.75);
});

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

const TOP_MARKS = [
	'appearance.tile.pinned',
	'appearance.tile.views',
	'appearance.tile.o_count',
	'appearance.tile.sharing',
	'appearance.tile.hidden'
];

async function wallOfMarkedTiles(page: Page, count = 24) {
	const items = Array.from({ length: count }, (_, at) => ({
		id: `m${at}`,
		media_type: 'video',
		width: 1920,
		height: 1080,
		duration_ms: 61_000,
		favorite: false,
		rating: null,
		concealed: false,
		thumb: true,
		shared: at % 2 === 0,
		shared_here: at % 2 === 0,
		hidden: at % 3 === 0,
		hidden_here: at % 6 === 0,
		views: at + 1
	}));
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items, total: count, limit: 60, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();

	await (await tileSizeSlider(page)).fill('2');
	await expect(page.locator('.marks').first()).toBeVisible();
}

test('the count is the first mark on a tile, whatever else is drawn', async ({ page }) => {
	await page.route('**/api/settings', async (route) => {
		if (route.request().method() !== 'GET') return route.fallback();
		await rewrite<{ sections: { settings?: { key: string; value: unknown }[] }[] }>(
			route,
			(body) => {
				for (const section of body.sections) {
					for (const one of section.settings ?? []) {
						if (TOP_MARKS.includes(one.key)) one.value = 'hover';
					}
				}
			}
		);
	});
	await wallOfMarkedTiles(page);

	await expect
		.poll(() =>
			page.evaluate(
				() =>
					document.querySelectorAll('.tile-frame').length -
					document.querySelectorAll('.tile-frame .marks').length
			)
		)
		.toBe(0);

	const rows = await page.evaluate(() =>
		[...document.querySelectorAll('.marks')].map((row) =>
			[...row.children].map((child) => {
				const mark = child.classList.contains('mark') ? child : child.querySelector('.mark');
				return (mark ?? child).className.toString();
			})
		)
	);

	expect(rows.length, 'one tile at most is on this wall').toBeGreaterThan(1);
	expect(
		new Set(rows.map((row) => row.length)).size,
		'every row is the same shape'
	).toBeGreaterThan(1);
	for (const row of rows) {
		expect(row[0], `the count is not first in [${row.join(', ')}]`).toContain('seen');
	}
});

test('the marks are the same size at every notch of the slider', async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	await wallOfMarkedTiles(page);
	const slider = await tileSizeSlider(page);
	await expect(slider).toBeEnabled();

	const heights: number[] = [];
	for (const notch of [1, 2, 3]) {
		await slider.fill(String(notch));
		await stillFor(page.locator('.tile').first(), 300);
		const height = await page.evaluate(() => {
			const mark = document.querySelector('.marks .mark');
			return mark ? Math.round(mark.getBoundingClientRect().height) : 0;
		});
		if (height > 0) heights.push(height);
	}

	expect(heights.length, 'no notch drew a mark at all').toBeGreaterThan(1);
	expect(new Set(heights).size, `the marks measured ${heights.join(', ')} across the notches`).toBe(
		1
	);
});

test('the vault mark is solid only where the file itself is the one hidden', async ({ page }) => {
	await page.setViewportSize({ width: 1600, height: 1200 });
	await wallOfMarkedTiles(page);

	const eyes = await page.evaluate(() =>
		[...document.querySelectorAll('.mark.vaulted')].map((mark) => {
			const glyph = mark.querySelector('.icon, [class*="icon"]');
			const weight = glyph ? getComputedStyle(glyph).fontVariationSettings : '';
			return { filled: /FILL.\s*1/.test(weight) };
		})
	);

	expect(eyes.length, 'no tile carries a vault mark').toBeGreaterThan(2);
	const solid = eyes.filter((eye) => eye.filled).length;
	expect(solid, 'every vault mark is solid, so the fill says nothing').toBeLessThan(eyes.length);
	expect(solid, 'no vault mark is solid, so the fill says nothing').toBeGreaterThan(0);
});
