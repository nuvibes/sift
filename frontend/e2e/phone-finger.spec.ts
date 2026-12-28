import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { rewrite } from './routes';
import { removePeople, seedPeople } from './seed';
import { agreed, settled } from './settled';

/*
 * What a finger meets on a phone: a hold on a picture never raises the browser's own menu, a pull
 * at the top of a list stays in the list, and every press on the pager, the file's bar and the
 * sharing panel can be reached. The library is intercepted, so the files are the same each run.
 */

const PHONES = [
	{ width: 412, height: 915 },
	{ width: 360, height: 800 }
] as const;

const FINGER = 48;
/** How tall a phone's browser toolbar is. */
const TOOLBAR = 56;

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

/** A phone's dialog stands on the foot of the window, all its width, under a head with a Close. */
async function fromTheFoot(
	page: Page,
	sheet: Locator,
	size: { width: number; height: number }
): Promise<void> {
	await agreed(page, () => sheet.boundingBox());
	const box = (await sheet.boundingBox())!;
	expect(box.x, 'the sheet stands off the side').toBe(0);
	expect(box.width, 'the sheet is not the width of the window').toBe(size.width);
	expect(box.y + box.height, 'the sheet stands off the foot').toBeCloseTo(size.height, 0);
	expect(box.y, 'the sheet covers the whole window').toBeGreaterThan(0);
	await expect(sheet.locator('.menu-sheet-head .handle')).toBeVisible();
	const close = (await sheet.getByRole('button', { name: 'Close', exact: true }).boundingBox())!;
	expect(close.height, 'Close is lower than a finger').toBeGreaterThanOrEqual(FINGER);
	expect(close.width, 'Close is narrower than a finger').toBeGreaterThanOrEqual(FINGER);
}

/** The buttons of a bar that a finger cannot press all over: covered, cut or off the screen. */
async function unreachable(bar: Locator): Promise<string[]> {
	return bar.evaluate((element) => {
		const lost: string[] = [];
		for (const button of element.querySelectorAll('button')) {
			const box = button.getBoundingClientRect();
			const corners = [
				[box.left + 2, box.top + 2],
				[box.right - 2, box.top + 2],
				[box.left + 2, box.bottom - 2],
				[box.right - 2, box.bottom - 2],
				[box.left + box.width / 2, box.top + box.height / 2]
			];
			const met = corners.filter(([x, y]) => {
				const top = document.elementFromPoint(x, y);
				return top !== null && (button.contains(top) || top.contains(button));
			});
			if (met.length < corners.length) {
				lost.push(
					`${button.getAttribute('aria-label')}: ${met.length} of 5 at ${Math.round(box.left)}-${Math.round(box.right)} x ${Math.round(box.top)}-${Math.round(box.bottom)}`
				);
			}
		}
		return lost;
	});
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
		await page.route(`**/api/people/${id}`, (route) =>
			rewrite<Record<string, unknown>>(route, (person) => {
				person.cover_asset_id = 'p2';
			})
		);
		await serve(page, PHOTO);
		await page.goto(`/people/${id}`);
		const cover = page.locator('.top .cover img').first();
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

for (const phone of PHONES) {
	test.describe(`at ${phone.width} wide`, () => {
		test.use({ viewport: phone });

		test('the frame is the window, as the browser toolbar comes and goes', async ({ page }) => {
			await serve(page, PHOTO);
			await page.goto('/browse');
			const tabs = page.getByRole('navigation', { name: 'Main' });
			await expect(tabs).toBeVisible();
			const past = () =>
				page.evaluate(() => {
					const shell = document.querySelector('.shell')!.getBoundingClientRect();
					const bar = document.querySelector('nav.tabs')!.getBoundingClientRect();
					return [shell.top, shell.bottom - innerHeight, bar.bottom - innerHeight];
				});
			for (const height of [phone.height, phone.height - TOOLBAR, phone.height]) {
				await page.setViewportSize({ width: phone.width, height });
				await expect.poll(past, `the frame at ${height} high`).toEqual([0, 0, 0]);
			}
			/* A phone's browser can keep an old answer to a viewport unit, which this one never does:
			   the frame is held to the page's own height instead. */
			const asked = await page.evaluate(() =>
				[...document.styleSheets]
					.flatMap((sheet) => [...sheet.cssRules])
					.filter((rule) => rule instanceof CSSStyleRule)
					.filter((rule) => document.querySelector('.shell')!.matches(rule.selectorText))
					.map((rule) => rule.style.height)
					.filter((height) => height !== '')
			);
			expect(asked).toEqual(['100%']);
		});

		test('the docked mini player leaves the whole pager to press', async ({ page }) => {
			const picture = await openTheFile(page, CLIP);
			await picture.tap();
			await page.getByRole('button', { name: 'Open mini player' }).tap();
			const docked = page.locator('section.mini.docked');
			await expect(docked).toBeVisible();
			await expect(page.locator('.sheet')).toHaveCount(0);
			await settled(docked);
			await shot(page, `docked-pager-${phone.width}`);
			const pager = page.getByRole('navigation', { name: 'Pages' });
			await expect(pager).toBeVisible();
			// The pages are one scroll here, so the line that says where it stands is the one press.
			await expect(pager.getByRole('button')).toHaveCount(1);
			await expect(pager.locator('button.where .range')).toHaveText(/^\d+ to \d+$/);
			expect(await unreachable(pager)).toEqual([]);
			expect(await unreachable(page.locator('nav.tabs, .mobile-tabs').first())).toEqual([]);
		});
	});
}

test("a still has no player's rows on a phone, only the press that fills the screen", async ({
	page
}) => {
	await openTheFile(page, PHOTO);
	const stage = page.locator('.stage');
	await expect(stage.getByRole('button', { name: 'Full screen', exact: true })).toBeVisible();
	await expect(stage.getByRole('button')).toHaveCount(1);
	await expect(stage.getByRole('slider')).toHaveCount(0);
});

for (const width of [412, 360, 320]) {
	test(`the file's bar fits a screen ${width} wide`, async ({ page }) => {
		await page.setViewportSize({ width, height: 800 });
		await openTheFile(page, CLIP);
		const bar = page.locator('.acts');
		await expect(bar.getByRole('button', { name: 'More for this file' })).toBeVisible();
		await settled(page.locator('.sheet').first());
		await shot(page, `file-bar-${width}`);
		const boxes = await bar.getByRole('button').evaluateAll((buttons) =>
			buttons.map((button) => {
				const { left, right, width: wide, height } = button.getBoundingClientRect();
				// Less the glyph, which is a letter of the icon font's own.
				const words = button
					.textContent!.replace(/\p{Co}/gu, '')
					.replace(/\s+/g, ' ')
					.trim();
				return { name: words, left, right, wide, height };
			})
		);
		// Each glyph wears its word: a finger has no tooltip to read one from.
		expect(boxes.map((one) => one.name.replace(/^5 /, ''))).toEqual([
			'Favorite',
			'Rate',
			'128',
			'Share',
			'Add to',
			'Info',
			'More'
		]);
		for (const [at, one] of boxes.entries()) {
			expect(one.left, `${one.name} starts off the screen`).toBeGreaterThanOrEqual(0);
			expect(one.right, `${one.name} runs off the screen`).toBeLessThanOrEqual(width);
			expect(one.wide, `${one.name} is narrower than a finger`).toBeGreaterThanOrEqual(
				Math.min(FINGER, Math.floor(width / 7))
			);
			expect(one.height, `${one.name} is lower than a finger`).toBeGreaterThanOrEqual(FINGER);
			if (at > 0) {
				expect(one.left, `${one.name} runs into the press before it`).toBeGreaterThanOrEqual(
					boxes[at - 1].right - 0.5
				);
			}
		}
		expect(await unreachable(bar)).toEqual([]);
	});
}

for (const size of [PHONES[0], PHONES[1], { width: 1400, height: 900 }]) {
	test(`the way from sharing to User Management takes the panel away, ${size.width} wide`, async ({
		page
	}) => {
		await page.setViewportSize(size);
		const phone = size.width < 768;
		const [id] = await seedPeople(page, `e2e-shared-${Date.now()}`, 1);
		// One guest, whose sign-in is off: the row that names User Management.
		await page.route('**/api/sharing/users', (route) =>
			route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify([{ id: 'g1', username: 'quillmoss', role: 'guest', disabled: true }])
			})
		);
		try {
			await page.goto(`/people/${id}`);
			await page.getByRole('button', { name: 'Options', exact: true }).click();
			await page.getByRole('menuitem', { name: 'Edit sharing' }).click();
			const panel = page.locator('.share-sheet');
			const link = panel.getByRole('link', { name: 'User Management' }).first();
			await link.scrollIntoViewIfNeeded();
			await settled(panel);
			if (phone)
				expect(await reach(link), 'the link is a press too small').toBeGreaterThanOrEqual(FINGER);
			if (phone) await fromTheFoot(page, panel, size);
			else await expect(panel.locator('.menu-sheet-head')).toHaveCount(0);
			await shot(page, `sharing-link-${size.width}`);

			// A choice not applied is asked about, and kept by staying.
			await panel.getByRole('button', { name: 'Share', exact: true }).click();
			await link.click();
			const question = page.getByRole('alertdialog');
			await expect(question).toContainText('1 change');
			await settled(question);
			if (phone) await fromTheFoot(page, question, size);
			await shot(page, `sharing-question-${size.width}`);
			await question.getByRole('button', { name: 'Cancel' }).click();
			await expect(question).toBeHidden();
			await expect(panel.getByRole('button', { name: 'Apply (1)' })).toBeVisible();

			// Escape takes the newest layer alone: the panel under the question stays.
			await link.click();
			await expect(question).toBeVisible();
			await page.keyboard.press('Escape');
			await expect(question).toBeHidden();
			await expect(panel.getByRole('button', { name: 'Apply (1)' })).toBeVisible();

			await link.click();
			await question.getByRole('button', { name: 'Leave' }).click();
			await expect(page).toHaveURL(/\/settings\/users/);
			await expect(panel, 'the sharing panel stayed over Settings').toHaveCount(0);
			const heading = page.getByRole('heading', { name: 'User Management', level: 1 });
			await expect(heading).toBeVisible();
			await agreed(page, () => heading.boundingBox());
			await shot(page, `sharing-followed-${size.width}`);
			// Settings answers a press: nothing of the panel is left over it.
			await page.getByLabel('Username').first().click({ timeout: 5000 });
		} finally {
			await page.unrouteAll({ behavior: 'ignoreErrors' });
			await removePeople(page, [id]);
		}
	});
}

/** How tall the box around a link is that a finger can press, ring included. */
async function reach(link: Locator): Promise<number> {
	return link.evaluate((element) => {
		const box = element.getClientRects()[0];
		const x = box.left + box.width / 2;
		const middle = box.top + box.height / 2;
		let tall = 0;
		for (let y = middle - 40; y <= middle + 40; y += 0.5) {
			// The link's words are a span of their own, over its ring.
			if (element.contains(document.elementFromPoint(x, y))) tall += 0.5;
		}
		return tall;
	});
}

/** A photograph for a person to look at, when the run names a folder for them. */
async function shot(page: Page, name: string): Promise<void> {
	const folder = process.env.E2E_LOOKS;
	if (folder) await page.screenshot({ path: `${folder}/${name}.png` });
}
