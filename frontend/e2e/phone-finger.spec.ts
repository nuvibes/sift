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
 * at the top of a list stays in the list, a stroke up or down the viewer turns to the next file and
 * one across closes it or opens Info, one tap leaves a picture alone, and every press on the pager, the file's bar and the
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
	test(`a hold on a ${file.media_type} raises no menu, in the viewer or full screen`, async ({
		page
	}) => {
		const picture = await openTheFile(page, file);
		expect(await refused(picture, 'touch'), 'the viewer let the browser menu up').toBe(true);
		// A mouse's right-click opens the file's own menu in the browser's place, and a hold does not.
		const menu = page.getByRole('menu');
		await expect(menu).toHaveCount(0);
		expect(await refused(picture, 'mouse'), "the browser's menu came up over ours").toBe(true);
		await expect(menu).toBeVisible();
		await page.keyboard.press('Escape');
		await expect(menu).toHaveCount(0);

		// A tap on a picture puts its controls away, so only a clip's are asked for by one.
		if (file.media_type === 'video') await picture.tap();
		await page.getByRole('button', { name: 'Full screen', exact: true }).tap();
		await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
		expect(await refused(picture, 'touch'), 'full screen let the browser menu up').toBe(true);
		await expect(menu).toHaveCount(0);
		expect(await refused(picture, 'mouse')).toBe(true);
		await expect(menu).toBeVisible();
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
	await page
		.locator('header.topbar')
		.getByRole('button', { name: /^Search/ })
		.tap();
	const field = page.getByRole('combobox').first();
	await expect(field).toBeVisible();
	expect(await refused(field, 'touch')).toBe(false);
});

test('a word that acts is pressed on its own line, with another on the line below', async ({
	page
}) => {
	await page.setViewportSize({ width: 420, height: 900 });
	await page.goto('/settings/tasks');
	const drawn = page.locator('button.btn:has(> .label)').first();
	await expect(drawn).toBeAttached();
	const met = await drawn.evaluate((button) => {
		// Two presses dressed as links by the button's own styles, each in a line of its own.
		const block = document.createElement('div');
		block.style.cssText = 'position: fixed; inset: 200px auto auto 40px; z-index: 9999;';
		const words = ['upper', 'lower'].map((name) => {
			const line = document.createElement('p');
			line.style.cssText = 'margin: 0; line-height: 24px;';
			const press = document.createElement('button');
			press.className = button.className.replace(/\b(primary|secondary|ghost)\b/, 'link');
			press.value = name;
			const label = button.querySelector('.label')!.cloneNode() as HTMLElement;
			label.textContent = 'Try again';
			press.append(label);
			line.append(press);
			block.append(line);
			return label;
		});
		document.body.append(block);
		const boxes = words.map((label) => label.getBoundingClientRect());
		const at = (x: number, y: number) => document.elementFromPoint(x, y)?.closest('button')?.value;
		return {
			apart: boxes[1].top - boxes[0].top,
			top: boxes.map((box) => at(box.x + box.width / 2, box.top + 2)),
			middle: boxes.map((box) => at(box.x + box.width / 2, box.y + box.height / 2)),
			foot: boxes.map((box) => at(box.x + box.width / 2, box.bottom - 2)),
			below: at(boxes[1].x + boxes[1].width / 2, boxes[1].bottom + 10)
		};
	});
	const own = ['upper', 'lower'];
	expect(met).toEqual({ apart: 24, top: own, middle: own, foot: own, below: 'lower' });
});

test('Save stays over the keyboard while a PIN is typed', async ({ page }) => {
	await page.goto('/more');
	await page.getByRole('button', { name: 'Create a PIN to use Hidden' }).click();
	const sheet = page.locator('.sheet');
	await settled(sheet);
	// The window gives way to the keyboard, which leaves about half of it.
	const left = 480;
	await page.setViewportSize({ width: PHONES[1].width, height: left });
	await agreed(page, () => sheet.boundingBox());
	const save = sheet.locator('button[type="submit"]');
	for (const at of ['first', 'last'] as const) {
		const box = sheet.locator('input')[at]();
		await box.focus();
		await agreed(page, () => save.boundingBox());
		const button = (await save.boundingBox())!;
		expect(button.y + button.height, 'Save is under the keyboard').toBeLessThanOrEqual(left);
		const typed = (await box.boundingBox())!;
		expect(typed.y + typed.height, 'the box is under Save').toBeLessThanOrEqual(button.y);
	}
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

/** Another file under `file` on the wall, for the viewer to turn to. */
const AFTER = { ...PHOTO, id: 'p3', original_filename: 'after.jpg' };

/** Two pictures on the wall, the first of the library, with the first of them open. */
async function openTheFirstOfTwo(page: Page): Promise<void> {
	await serve(page, AFTER);
	await serve(page, PHOTO);
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [PHOTO, AFTER], total: 900, limit: 50, offset: 0 })
		})
	);
	await page.goto('/browse');
	await page.locator('.tile').first().tap();
	await expect(page.locator('.stage img').first()).toBeVisible();
	await expect(named(page)).toHaveText('photo.jpg');
	await settled(page.locator('.sheet').first());
}

const viewer = (page: Page) => page.getByRole('dialog').first();
const named = (page: Page) => page.locator('.sheet > .head .title');

/** One finger drawn over the middle of the picture by so much, slowly enough to be no flick. */
async function draw(page: Page, x: number, y: number): Promise<void> {
	const { width, height } = page.viewportSize()!;
	const from = { x: width / 2 - x / 2, y: height / 2 - y / 2 };
	const finger = await page.context().newCDPSession(page);
	const send = (type: 'touchStart' | 'touchMove' | 'touchEnd', share: number) =>
		finger.send('Input.dispatchTouchEvent', {
			type,
			touchPoints:
				type === 'touchEnd' ? [] : [{ x: from.x + x * share, y: from.y + y * share, id: 1 }]
		});
	await send('touchStart', 0);
	for (let step = 1; step <= 10; step += 1) await send('touchMove', step / 10);
	await send('touchEnd', 1);
	await finger.detach();
}

test('a stroke up turns to the next file and one down to the one before', async ({ page }) => {
	await openTheFirstOfTwo(page);
	const place = page.locator('.sheet > .head .place');
	await expect(place).toHaveText('1 of 900');

	await draw(page, 0, -400);
	await expect(named(page)).toHaveText('after.jpg');
	await expect(place).toHaveText('2 of 900');
	await expect(page).toHaveURL(/\/asset\/p3$/);

	await draw(page, 0, 400);
	await expect(named(page)).toHaveText('photo.jpg');

	// Nothing is before the first: it gives a little and goes back, and the viewer stays.
	await draw(page, 0, 400);
	await expect(page).toHaveURL(/\/asset\/p2$/);
	await expect(viewer(page)).toBeVisible();
});

test('a stroke to the left opens Info and one to the right closes the viewer', async ({ page }) => {
	await openTheFirstOfTwo(page);
	await draw(page, -300, 0);
	const info = page.locator('aside.drawer.open');
	await expect(info).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(info).toHaveCount(0);
	await expect(viewer(page)).toBeVisible();

	await draw(page, 300, 0);
	await expect(page.locator('.sheet')).toHaveCount(0);
	await expect(page).toHaveURL(/\/browse/);
});

test('one tap leaves a picture alone on the screen, and the next brings the rest back', async ({
	page
}) => {
	const picture = await openTheFile(page, PHOTO);
	// It grows out of its tile as it opens.
	await settled(page.locator('.sheet').first());
	const round = [
		page.locator('.sheet > .head'),
		page.locator('.acts'),
		page.locator('.stage .player-bar')
	];
	for (const one of round) await expect(one).toHaveCSS('opacity', '1');
	const stood = await picture.boundingBox();

	await picture.tap();
	for (const one of round) await expect(one).toHaveCSS('opacity', '0');
	expect(await picture.boundingBox(), 'the picture moved').toEqual(stood);
	await shot(page, 'picture-alone');

	await picture.tap();
	for (const one of round) await expect(one).toHaveCSS('opacity', '1');
});

for (const width of [412, 360, 320]) {
	test(`a still keeps its controls on one row ${width} wide`, async ({ page }) => {
		await page.setViewportSize({ width, height: 800 });
		await openTheFile(page, PHOTO);
		await settled(page.locator('.sheet').first());
		const bar = page.locator('.stage .player-bar');
		// Neither the position track nor the sound, which a still can never use.
		await expect(bar.getByRole('slider')).toHaveCount(0);
		await shot(page, `still-bar-${width}`);
		const boxes = await bar.getByRole('button').evaluateAll((buttons) =>
			buttons.map((button) => {
				const { left, right, top, bottom } = button.getBoundingClientRect();
				return {
					name: button.getAttribute('aria-label'),
					left,
					right,
					middle: (top + bottom) / 2
				};
			})
		);
		expect(boxes.map((one) => one.name).slice(1)).toEqual([
			'More controls',
			"A picture doesn't have sound",
			'Open mini player',
			'Full screen'
		]);
		for (const [at, one] of boxes.entries()) {
			expect(one.left, `${one.name} starts off the screen`).toBeGreaterThanOrEqual(0);
			expect(one.right, `${one.name} runs off the screen`).toBeLessThanOrEqual(width);
			expect(one.middle, `${one.name} is on another row`).toBeCloseTo(boxes[0].middle, 0);
			if (at > 0) expect(one.left).toBeGreaterThanOrEqual(boxes[at - 1].right - 0.5);
		}

		await bar.getByRole('button', { name: 'More controls' }).tap();
		const drawer = bar.locator('.bridge');
		await expect(drawer.getByRole('button')).toHaveCount(9);
		await expect(drawer.getByRole('button', { name: 'Shuffle', exact: true })).toBeEnabled();
	});
}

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
		// The words, all but the counter's figure, give way to the glyphs where a column cannot hold
		// one, and are still there to be read out.
		const clipped = await bar
			.locator('.words, .label')
			.evaluateAll((words) => words.map((word) => getComputedStyle(word).clipPath !== 'none'));
		const narrow = width <= 350;
		expect(clipped).toEqual([narrow, narrow, false, narrow, narrow, narrow, narrow]);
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
			if (phone) {
				const over = await panel
					.locator('[data-scroll-area-viewport]')
					.evaluate((view) => view.scrollHeight - view.clientHeight);
				expect(over, 'two rows and a fold scroll in a sheet with room').toBeLessThanOrEqual(0);
			}
			await shot(page, `sharing-link-${size.width}`);

			// A choice not applied is asked about, and kept by staying.
			// The same press at every width: a phone's row is a wide window's.
			const share = panel.getByRole('button', { name: 'Share', exact: true });
			if (phone)
				expect(await reach(share), 'Share is a press too small').toBeGreaterThanOrEqual(FINGER);
			await share.click();
			await link.click();
			const question = page.getByRole('alertdialog');
			await expect(question).toContainText('1 unsaved change');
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

/** A finger put down on `on`, drawn `dy` down in steps, slowly enough to be a drag, and let go. */
async function drag(page: Page, on: Locator, dy: number): Promise<void> {
	const box = (await on.boundingBox())!;
	const x = Math.round(box.x + box.width / 2);
	const y = Math.round(box.y + Math.min(box.height / 2, 24));
	const touch = await page.context().newCDPSession(page);
	const at = (to: number) => [{ x, y: to, id: 1 }];
	await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: at(y) });
	for (let step = 1; step <= 10; step += 1) {
		await touch.send('Input.dispatchTouchEvent', {
			type: 'touchMove',
			touchPoints: at(y + Math.round((dy * step) / 10))
		});
		await page.waitForTimeout(90);
	}
	await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
	await touch.detach();
}

test('a sheet is dragged between half and full, scrolls once it is up, and is dragged away', async ({
	page
}) => {
	const faces = Array.from({ length: 12 }, (_, index) => ({
		track_id: `t${index}`,
		asset_id: CLIP.id,
		person_id: null,
		person_name: index === 0 ? 'Wren Halloway' : null,
		pile_id: null,
		pile_status: null,
		started_ms: index * 100,
		ended_ms: index * 100 + 50,
		picture_ms: index * 100,
		confidence: 0.9,
		art: null,
		attribution: null
	}));
	await page.route('**/api/assets/*/faces', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ faces, looked: true })
		})
	);
	await page.route('**/api/faces/*/crop*', (route) =>
		route.fulfill({ status: 200, contentType: 'image/jpeg', body: REAL_JPG })
	);
	await openTheFile(page, CLIP);
	await page.getByRole('button', { name: 'Show info' }).tap();
	const sheet = page.locator('.drawer[data-side="bottom"].open');
	const head = sheet.locator('.menu-sheet-head');
	const row = sheet.getByRole('button', { name: /Wren Halloway/ });
	await expect(row).toBeVisible();
	const height = async () => (await agreed(page, () => sheet.boundingBox()))!.height;
	const window = PHONES[0].height;
	expect(await height(), 'it opens at half').toBeCloseTo(window / 2, -1);
	await shot(page, 'info-half');

	await drag(page, row, -300);
	const full = await height();
	expect(full, 'it is pulled up to the top bar').toBeGreaterThan(window * 0.8);
	await expect(page.locator('.menu-sheet'), 'the drag pressed the row').toHaveCount(0);
	await shot(page, 'info-full');

	const scrolled = () =>
		sheet.evaluate((node) => {
			const views = [...node.querySelectorAll<HTMLElement>('[data-scroll-area-viewport]')];
			return views.filter((one) => one.scrollHeight > one.clientHeight + 1).length;
		});
	expect(await scrolled(), 'one thing in it scrolls').toBe(1);
	const view = sheet.locator('.body > .scroll-root > [data-scroll-area-viewport]');
	await drag(page, row, -200);
	await expect.poll(() => view.evaluate((one) => one.scrollTop)).toBeGreaterThan(50);
	expect(await height()).toBe(full);
	await view.evaluate((one) => one.scrollTo(0, one.scrollHeight));
	await shot(page, 'info-end');
	await view.evaluate((one) => one.scrollTo(0, 0));

	await row.tap();
	const doings = page.locator('.menu-sheet');
	await expect(doings).toBeVisible();
	await settled(doings);
	await shot(page, 'info-face');
	await doings.getByRole('button', { name: 'Close' }).tap();
	await expect(doings).toHaveCount(0);

	await drag(page, head, 260);
	expect(await height(), 'it steps down to half').toBeCloseTo(window / 2, -1);
	await drag(page, head, 220);
	await expect(sheet).toHaveCount(0);
	await expect(page.locator('.acts')).toBeVisible();
});

test('the row that removes a file is never the nearest to the thumb', async ({ page }) => {
	await openTheFile(page, PHOTO);
	await page.getByRole('button', { name: 'More for this file' }).tap();
	const sheet = page.locator('.menu-sheet');
	const rows = sheet.getByRole('menuitem');
	await expect(sheet.locator('.item.destructive')).toBeVisible();
	await settled(sheet);
	await shot(page, 'file-more');
	await expect(rows.last()).not.toHaveClass(/destructive/);
	const line = sheet.locator('.menu-group:has(.destructive) > .menu-separator');
	await expect(line).toBeVisible();
	await sheet.locator('.item.destructive').tap();
	const question = page.getByRole('alertdialog');
	await settled(question);
	await expect(question.locator('.consequence')).toHaveCount(0);
	await shot(page, 'remove-question');
});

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

/* A file with every status a tile can mark. */
const MARKED = { ...PHOTO, views: 12, hidden: true, hidden_here: true, pinned: true };

test('a tile is its picture: no mark, one tap opens it, and nothing is left showing', async ({
	page
}) => {
	await serve(page, MARKED);
	await page.goto('/browse');
	const frame = page.locator('.tile-frame').first();
	await expect(frame.locator('img')).toBeVisible();
	await expect(frame.locator('.marks, .mark, .controls, .tile-mark-on-hover')).toHaveCount(0);
	await expect(frame.locator('button')).toHaveCount(1);

	await frame.locator('.tile').tap();
	await expect(page.locator('.stage img').first()).toBeVisible();

	await page.goBack();
	await expect(page.locator('.stage')).toHaveCount(0);
	// The finger's press is still this browser's hover: it lifts nothing and reveals nothing.
	const tile = frame.locator('.tile');
	await expect(tile).toHaveCSS('box-shadow', 'none');
	await expect(tile).toHaveCSS('translate', 'none');
	await expect(frame.locator('.marks, .mark, .controls')).toHaveCount(0);
});

test.describe('a touch screen too wide to be a phone', () => {
	test.use({ viewport: { width: 1280, height: 900 }, isMobile: true, hasTouch: true });

	test('rests its waiting marks shown, and one tap on the picture opens the file', async ({
		page
	}) => {
		await serve(page, MARKED);
		await page.goto('/browse');
		const frame = page.locator('.tile-frame').first();
		await expect(frame.locator('img')).toBeVisible();
		// No pointer will come to reveal them, and a press that did would be spent on the reveal.
		const waiting = frame.locator('.tile-mark-on-hover');
		expect(await waiting.count()).toBeGreaterThan(0);
		for (const mark of await waiting.all()) await expect(mark).toHaveCSS('opacity', '1');

		const box = (await frame.boundingBox())!;
		await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
		await expect(page.locator('.stage img').first()).toBeVisible();
	});
});
