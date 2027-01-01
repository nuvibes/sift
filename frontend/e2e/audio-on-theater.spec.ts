import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin, tipsSeen } from './admin';
import { carried } from './pointer';

const CLIP = {
	id: 'a1',
	media_type: 'video',
	width: 320,
	height: 240,
	duration_ms: 6000,
	favorite: false,
	rating: null,
	concealed: false,
	original_filename: 'clip.mp4',
	thumb: true
};

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

const json = (body: unknown) => ({
	status: 200,
	contentType: 'application/json',
	body: JSON.stringify(body)
});

async function serve(page: Page): Promise<Record<string, string>> {
	const state = await tipsSeen(page);
	await page.route('**/api/assets?*', (route) =>
		route.fulfill(json({ items: [CLIP], total: 1, limit: 50, offset: 0 }))
	);
	await page.route('**/api/assets/a1', (route) => route.fulfill(json(CLIP)));
	await page.route('**/api/assets/*/thumb*', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
	);
	for (const part of ['preview', 'sprite', 'stream']) {
		await page.route(`**/api/assets/*/${part}*`, (route) => route.fulfill({ status: 404 }));
	}
	await page.route('**/api/assets/a1/playback', (route) =>
		route.fulfill(
			json({
				route: 'direct',
				reason: '',
				url: '/api/assets/a1/stream',
				scale_height: null,
				projected_realtime: null,
				streamable: true,
				duration_ms: 6000,
				resume_ms: null
			})
		)
	);
	await page.route('**/api/assets/a1/view', (route) => route.fulfill({ status: 204, body: '' }));
	await page.route('**/api/theater/arrangements', (route) =>
		route.request().method() === 'GET' ? route.fulfill(json({ items: [] })) : route.continue()
	);
	await page.route('**/api/settings/interface', (route) => {
		if (route.request().method() === 'GET') return route.fulfill(json({ state }));
		const sent = route.request().postDataJSON() as { state?: Record<string, string> } | null;
		Object.assign(state, sent?.state ?? {});
		return route.fulfill(json({}));
	});
	return state;
}

const player = (page: Page) => page.locator('section.mini.bar');
const theBar = (page: Page) => page.locator('.stage-bar');

async function toTheater(page: Page) {
	await page.goto('/browse');
	await page.locator('.tile').first().click();
	await page.locator('.stage').hover({ position: { x: 40, y: 40 } });
	await page.keyboard.press('a');
	await expect(player(page)).toBeVisible();
	await page.locator('.shell > :first-child a[href*="/theater"]').first().click();
	await expect(page.locator('section.mini.bar.beside')).toBeVisible();
	await wake(page);
}

async function wake(page: Page) {
	await expect(async () => {
		const wall = (await page.locator('.wall').boundingBox())!;
		await page.mouse.move(wall.x + wall.width / 2, wall.y + wall.height - 24);
		await page.mouse.move(wall.x + wall.width / 2, wall.y + wall.height - 20);
		await expect(theBar(page)).toBeVisible({ timeout: 1000 });
	}).toPass({ timeout: 20_000 });
}

async function boxes(page: Page) {
	let last = '';
	for (let attempt = 0; attempt < 40; attempt += 1) {
		const now = {
			mine: (await player(page).boundingBox())!,
			bar: (await theBar(page).boundingBox())!
		};
		if (JSON.stringify(now) === last) return now;
		last = JSON.stringify(now);
		await page.waitForTimeout(60);
	}
	throw new Error('the two never stood still');
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test('stands at the left end of the bar, beside it and never over it', async ({ page }) => {
	await serve(page);
	await toTheater(page);
	const { mine, bar } = await boxes(page);
	expect(mine.x + mine.width, 'the Audio player is over the bar').toBeLessThanOrEqual(bar.x);
	expect(
		Math.abs(mine.y + mine.height - (bar.y + bar.height)),
		"not on the bar's line"
	).toBeLessThan(2);
});

test('goes to the other end on a press and a drag, and the end is remembered', async ({ page }) => {
	const state = await serve(page);
	await toTheater(page);
	await page.getByRole('button', { name: 'Move to the right end' }).click();
	await expect.poll(() => state['theater.audio_side']).toBe('right');
	let { mine, bar } = await boxes(page);
	expect(mine.x, 'the Audio player is over the bar').toBeGreaterThanOrEqual(bar.x + bar.width);

	const grip = page.getByRole('button', { name: 'Move to the left end' });
	const from = (await grip.boundingBox())!;
	const held = { x: from.x + from.width / 2, y: from.y + from.height / 2 };
	await page.mouse.move(held.x, held.y);
	await page.mouse.down();
	await carried(page, held, { x: 200, y: held.y });
	await page.mouse.up();
	await expect.poll(() => state['theater.audio_side']).toBe('left');
	({ mine, bar } = await boxes(page));
	expect(mine.x + mine.width).toBeLessThanOrEqual(bar.x);
});

test('is back in its own place on the way out of Theater', async ({ page }) => {
	await serve(page);
	await toTheater(page);
	await page.locator('.shell > :first-child a[href*="/browse"]').first().click();
	await expect(page.locator('section.mini.bar.beside')).toHaveCount(0);
	await expect(player(page)).toBeVisible();
	await expect(player(page).getByRole('button', { name: 'Open mini player' })).toBeVisible();
});

async function theMiniPlayerOnTheater(page: Page) {
	await page.goto('/browse');
	await page.locator('.tile').first().click();
	await page.locator('.stage').hover({ position: { x: 40, y: 40 } });
	await page.keyboard.press('i');
	await expect(page.getByRole('region', { name: 'Mini player' })).toBeVisible();
	await page.locator('.shell > :first-child a[href*="/theater"]').first().click();
	await expect(page).toHaveURL(/\/theater(?:[?#]|$)/);
	await expect(theBar(page)).toBeVisible();
}

for (const size of [
	{ width: 2286, height: 1200 },
	{ width: 1100, height: 1200 }
]) {
	test(`opened from the mini player it is inside the window and answers a press at ${size.width}`, async ({
		page
	}) => {
		await page.setViewportSize(size);
		await serve(page);
		await theMiniPlayerOnTheater(page);
		await page.locator('.screen-box').evaluate((box) => box.requestFullscreen());
		await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
		await page.evaluate(() => document.exitFullscreen());
		await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(false);

		const panel = page.getByRole('region', { name: 'Mini player' });
		await panel.hover();
		await panel.getByRole('button', { name: 'Audio player' }).click();
		await expect(page.locator('section.mini.bar.beside')).toBeVisible();
		await wake(page);
		const { mine, bar } = await boxes(page);
		expect(mine.x).toBeGreaterThanOrEqual(0);
		expect(mine.x + mine.width).toBeLessThanOrEqual(bar.x);
		expect(mine.y).toBeGreaterThanOrEqual(0);
		expect(mine.y + mine.height, 'drawn off the foot of the window').toBeLessThanOrEqual(
			size.height
		);
		expect(
			Math.abs(mine.y + mine.height - (bar.y + bar.height)),
			"not on the bar's line"
		).toBeLessThan(2);

		await player(page).getByRole('button', { name: 'Close', exact: true }).click();
		await expect(player(page)).toHaveCount(0);
	});
}
