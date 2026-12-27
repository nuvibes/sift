import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { removePeople, seedPeople } from './seed';

/*
 * What a finger meets on a phone: a hold on a picture never raises the browser's own menu, and a
 * pull at the top of a list stays in the list. The library is intercepted, so the files are the same each run.
 */

const PHONES = [
	{ width: 412, height: 915 },
	{ width: 360, height: 800 }
] as const;

const REAL_MP4 = readFileSync(
	fileURLToPath(
		new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.mp4', import.meta.url)
	)
);
const REAL_JPG = readFileSync(
	fileURLToPath(
		new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.jpg', import.meta.url)
	)
);

const CLIP = {
	id: 'p1',
	media_type: 'video',
	width: 320,
	height: 240,
	duration_ms: 6000,
	favorite: true,
	rating: 9,
	o_count: 128,
	concealed: false,
	thumb: true,
	original_filename: 'clip.mp4'
};
const PHOTO = {
	...CLIP,
	id: 'p2',
	media_type: 'photo',
	duration_ms: null,
	original_filename: 'photo.jpg'
};

/** One file on the wall, of a library of several pages. */
async function serve(page: Page, file: typeof CLIP | typeof PHOTO): Promise<void> {
	const json = (body: unknown) => ({
		status: 200,
		contentType: 'application/json',
		body: JSON.stringify(body)
	});
	await page.route('**/api/assets?*', (route) =>
		route.fulfill(json({ items: [file], total: 900, limit: 50, offset: 0 }))
	);
	await page.route(`**/api/assets/${file.id}`, (route) => route.fulfill(json(file)));
	for (const still of ['thumb', 'preview']) {
		await page.route(`**/api/assets/*/${still}*`, (route) =>
			route.fulfill({ status: 200, contentType: 'image/jpeg', body: REAL_JPG })
		);
	}
	await page.route(`**/api/assets/${file.id}/playback*`, (route) =>
		route.fulfill(
			json({
				route: 'direct',
				reason: 'Your browser can play this file as it is.',
				url: `/api/assets/${file.id}/stream`,
				scale_height: null,
				projected_realtime: null,
				streamable: true,
				duration_ms: 6000,
				resume_ms: null
			})
		)
	);
	await page.route(`**/api/assets/${file.id}/stream*`, (route) =>
		route.fulfill(
			file.media_type === 'video'
				? { status: 200, contentType: 'video/mp4', body: REAL_MP4 }
				: { status: 200, contentType: 'image/jpeg', body: REAL_JPG }
		)
	);
	await page.route(`**/api/assets/${file.id}/view`, (route) =>
		route.fulfill({ status: 204, body: '' })
	);
}

async function openTheFile(page: Page, file: typeof CLIP | typeof PHOTO): Promise<Locator> {
	await serve(page, file);
	await page.goto('/browse');
	await page.locator('.tile').first().tap();
	const picture = page.locator('.stage').locator(file.media_type === 'video' ? 'video' : 'img');
	await expect(picture.first()).toBeVisible();
	return picture.first();
}

/**
 * Raise a `contextmenu` on whatever is drawn at the middle of the picture, and answer whether the
 * app refused it. Raised by hand: a long touch sent to this browser raises none, as a phone's does.
 */
async function refused(picture: Locator, pointerType: 'touch' | 'mouse'): Promise<boolean> {
	return picture.evaluate((element, kind) => {
		const box = element.getBoundingClientRect();
		const at = { clientX: box.x + box.width / 2, clientY: box.y + box.height / 2 };
		const under = document.elementFromPoint(at.clientX, at.clientY) ?? element;
		const raised = new PointerEvent('contextmenu', {
			bubbles: true,
			cancelable: true,
			composed: true,
			pointerType: kind,
			button: kind === 'touch' ? 0 : 2,
			...at
		});
		under.dispatchEvent(raised);
		return raised.defaultPrevented;
	}, pointerType);
}

test.use({ hasTouch: true, isMobile: true, viewport: PHONES[0] });

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
});

for (const file of [PHOTO, CLIP]) {
	test(`a hold on a ${file.media_type} raises no browser menu, in the viewer or full screen`, async ({
		page
	}) => {
		const picture = await openTheFile(page, file);
		expect(await refused(picture, 'touch'), 'the viewer let the browser menu up').toBe(true);
		expect(await refused(picture, 'mouse'), "a mouse's right-click was taken away").toBe(false);

		await picture.tap();
		await page.getByRole('button', { name: 'Full screen', exact: true }).tap();
		await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
		expect(await refused(picture, 'touch'), 'full screen let the browser menu up').toBe(true);
		expect(await refused(picture, 'mouse')).toBe(false);
	});
}

test("a hold on a person's cover raises no browser menu", async ({ page }) => {
	const [id] = await seedPeople(page, `e2e-held-${Date.now()}`, 1);
	try {
		await page.route(`**/api/people/${id}`, async (route) => {
			const answer = await route.fetch();
			const person = (await answer.json()) as Record<string, unknown>;
			await route.fulfill({ response: answer, json: { ...person, cover_asset_id: 'p2' } });
		});
		await serve(page, PHOTO);
		await page.goto(`/people/${id}`);
		const cover = page.locator('.cover-column img').first();
		await expect(cover).toBeVisible();
		expect(await refused(cover, 'touch')).toBe(true);
		expect(await refused(cover, 'mouse')).toBe(false);
	} finally {
		await page.unrouteAll({ behavior: 'ignoreErrors' });
		await removePeople(page, [id]);
	}
});

test('a hold still raises the menu of a field, where pasting is', async ({ page }) => {
	await serve(page, PHOTO);
	await page.goto('/browse');
	await page.getByRole('button', { name: 'Search', exact: true }).tap();
	const field = page.getByRole('combobox').first();
	await expect(field).toBeVisible();
	expect(await refused(field, 'touch')).toBe(false);
});

test('a pull past the top of a list stays in the app', async ({ page }) => {
	// The browser's own pull to refresh is a phone's; what turns it off is read here.
	await serve(page, PHOTO);
	await page.goto('/browse');
	await expect(page.locator('.tile').first()).toBeVisible();
	const kept = (selector: string) =>
		page
			.locator(selector)
			.first()
			.evaluate((element) => getComputedStyle(element).overscrollBehaviorY);
	expect(await kept('html')).toBe('contain');
	expect(await kept('body')).toBe('contain');
	expect(await kept('.frame-body')).toBe('contain');
});
