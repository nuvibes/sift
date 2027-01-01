import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { SIZE_STEPS } from '../src/lib/grid/justify';
import { signInAsAdmin } from './admin';
import { removePeople, seedPeople } from './seed';
import { settled, stillFor } from './settled';

const SCREENS = [
	'/browse',
	'/favorites',
	'/people',
	'/sites',
	'/tags',
	'/collections',
	'/recent',
	'/settings'
] as const;

const HEADINGS: Record<(typeof SCREENS)[number], RegExp> = {
	'/browse': /Browse/,
	'/favorites': /Favorites/,
	'/people': /People/,
	'/sites': /Sites/,
	'/tags': /Tags/,
	'/collections': /Collections/,
	'/recent': /Recently viewed/,
	'/settings': /Folders/
};

async function open(page: Page, screen: (typeof SCREENS)[number]) {
	await page.goto(screen);
	await expect(page.locator('h1').first()).toHaveText(HEADINGS[screen]);
	await page.evaluate(() => document.fonts.ready.then(() => undefined));
}

async function menus(page: Page): Promise<{ name: string; x: number; off: boolean }[]> {
	let previous = '';
	for (let attempt = 0; attempt < 40; attempt += 1) {
		const now = JSON.stringify(await read(page));
		if (now === previous && now !== '[]') break;
		previous = now;
		await page.waitForTimeout(50);
	}
	return await read(page);
}

async function read(page: Page): Promise<{ name: string; x: number; off: boolean }[]> {
	const buttons = page.locator('[role="group"][aria-label="What is on screen"] button');
	await expect(buttons.first()).toBeVisible();
	const bar = (await page.locator('header.topbar').boundingBox())!;
	const middle = bar.x + bar.width / 2;

	const found: { name: string; x: number; off: boolean }[] = [];
	for (const button of await buttons.all()) {
		const box = (await button.boundingBox())!;
		found.push({
			name: (await button.getAttribute('aria-label')) ?? '',
			x: Math.round(box.x - middle),
			off: await button.isDisabled()
		});
	}
	return found;
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1440, height: 900 });
});

test('the same controls, in the same order, on every screen', async ({ page }) => {
	let expected: string[] | null = null;

	for (const screen of SCREENS) {
		await open(page, screen);
		const here = (await menus(page)).map((one) => one.name);

		expect(here, `${screen} has no menus at all`).toContain('Filter');
		expect(here, `${screen} is missing the order control`).toContain('Sort by');
		expect(here, `${screen} still draws the retired kept-filters menu`).not.toContain(
			'Saved Filters'
		);

		if (expected === null) expected = here;
		else expect(here, `the bar changed shape on ${screen}`).toEqual(expected);
	}
});

const SLACK = 4;

async function offCentre(page: Page): Promise<number> {
	return page.evaluate(() => {
		const bar = document.querySelector('header.topbar')!.getBoundingClientRect();
		const group = document.querySelector('header.topbar .centre')!.getBoundingClientRect();
		return (group.left + group.right) / 2 - (bar.left + bar.right) / 2;
	});
}

async function floorShortfall(page: Page): Promise<number> {
	return page.evaluate(() => {
		const bar = document.querySelector('header.topbar') as HTMLElement;
		const style = getComputedStyle(bar);
		const inner =
			bar.clientWidth - parseFloat(style.paddingInlineStart) - parseFloat(style.paddingInlineEnd);
		const end = parseFloat(style.getPropertyValue('--bar-end'));
		const floor = parseFloat(style.getPropertyValue('--centre-floor'));
		return Math.max(0, (floor + 2 * (end + parseFloat(style.columnGap)) - inner) / 2);
	});
}

test('the centre group stands on the middle of the bar at every width, the rail open or not', async ({
	page
}) => {
	await open(page, '/browse');
	for (const collapsed of [false, true]) {
		const toggle = page.locator(
			`header.topbar button[aria-label="${collapsed ? 'Collapse' : 'Expand'} the sidebar"]`
		);
		if ((await toggle.count()) > 0) await toggle.click();
		for (const width of [1024, 1152, 1280, 1440, 1600, 1920, 2560]) {
			await page.setViewportSize({ width, height: 900 });
			await expect
				.poll(async () => Math.abs(await offCentre(page)) - (await floorShortfall(page)), {
					message: `off centre at ${width}px with the rail ${collapsed ? 'collapsed' : 'open'}`
				})
				.toBeLessThanOrEqual(1);
		}
	}
	await page.locator('header.topbar button[aria-label="Expand the sidebar"]').click();
});

test('and in the same place, near enough to read as the same place', async ({ page }) => {
	let expected: number[] | null = null;

	for (const screen of SCREENS) {
		await open(page, screen);
		const here = (await menus(page)).map((one) => one.x);
		expect(
			Math.abs(await offCentre(page)),
			`the centre group is off centre on ${screen}`
		).toBeLessThanOrEqual(1);
		if (expected === null) expected = here;
		else {
			expect(here, `the bar is a different shape on ${screen}`).toHaveLength(expected.length);
			for (const [at, x] of here.entries()) {
				expect(
					Math.abs(x - expected[at]),
					`the menus moved sideways on ${screen}: ${here.join(', ')} against ${expected.join(', ')}`
				).toBeLessThanOrEqual(SLACK);
			}
		}
	}
});

test('a control that cannot act is drawn refusing, not drawn missing', async ({ page }) => {
	await page.goto('/settings');
	const off = new Map((await menus(page)).map((one) => [one.name, one.off]));

	expect(off.get('Filter'), 'Filter acts on a screen with no files on it').toBe(true);
	expect(off.get('Sort by'), 'Sort acts on a screen with nothing to order').toBe(true);
	expect(off.has('Saved Filters'), 'the retired trigger is back').toBe(false);

	await page.goto('/browse');
	const live = new Map((await menus(page)).map((one) => [one.name, one.off]));
	expect(live.get('Filter'), 'Filter is dead on a wall of files').toBe(false);
	expect(live.get('Sort by'), 'Sort is dead on a wall of files').toBe(false);
});

test('the size slider acts on a wall of cards, not only on a wall of files', async ({ page }) => {
	const slider = page.locator('.size input[type="range"]');

	await page.goto('/people');
	await expect(slider).toBeEnabled();

	await page.goto('/tags');
	await expect(slider).toBeEnabled();

	await page.goto('/collections');
	await expect(slider).toBeEnabled();
});

test('a notch grows the cards, and the wall still fills its width', async ({ page }) => {
	const me = await page.request.get('/api/auth/me');
	const csrf = (await me.json()).csrf_token;
	const stamp = Date.now();
	for (let at = 0; at < 24; at += 1) {
		await page.request.post('/api/people', {
			data: { name: `e2e-notch-${stamp}-${at}`, vault: false },
			headers: { 'x-csrf-token': csrf }
		});
	}

	const wide: number[] = [];

	for (const width of [1024, 1440, 2560]) {
		await page.setViewportSize({ width, height: 900 });
		let previous = 0;
		const seen: number[] = [];

		for (const notch of SIZE_STEPS) {
			await page.goto('/people');
			await page.evaluate((value) => {
				localStorage.setItem('sift.grid.rowHeight', String(value));
			}, notch);
			await page.goto('/people');

			const face = page.locator('.card:not([aria-hidden]) .face').first();
			await expect(face).toBeVisible();
			const box = (await face.boundingBox())!;

			expect(
				box.height,
				`at ${width}px, notch ${notch} drew a picture ${Math.round(box.height)} tall: smaller than a media tile at the same notch`
			).toBeGreaterThanOrEqual(notch);

			expect(
				box.height,
				`at ${width}px, notch ${notch} (${Math.round(box.height)}) came out smaller than the notch below it (${Math.round(previous)})`
			).toBeGreaterThanOrEqual(previous - 1);
			previous = box.height;
			seen.push(Math.round(box.height));

			const wall = (await page.locator('.wall').first().boundingBox())!;
			const edges = await page
				.locator('.card')
				.evaluateAll((cards) => cards.map((one) => one.getBoundingClientRect().right));
			const shortfall = wall.x + wall.width - Math.max(...edges);
			expect(
				shortfall,
				`at ${width}px, notch ${notch} left ${Math.round(shortfall)}px of empty ground down the right of the wall`
			).toBeLessThan(4);
		}

		if (width === 2560) wide.push(...seen);
	}

	expect(new Set(wide).size, `the four notches drew ${wide.join(', ')} on a wide window`).toBe(4);
});

test('the hover lift is not clipped by the top of the scrolling body', async ({ page }) => {
	const me = await page.request.get('/api/auth/me');
	const csrf = (await me.json()).csrf_token;
	for (let at = 0; at < 6; at += 1) {
		await page.request.post('/api/people', {
			data: { name: `e2e-lift-${Date.now()}-${at}`, vault: false },
			headers: { 'x-csrf-token': csrf }
		});
	}

	await page.goto('/people');
	const card = page.locator('.card').first();
	await expect(card).toBeVisible();

	const slider = page.locator('.size input[type="range"]');
	await slider.fill('1');
	const body = page.locator('.frame-body').first();
	await stillFor(card, 300);
	await stillFor(body, 300);

	const scroller = (await body.boundingBox())!;
	await card.hover();
	await settled(card);
	const lifted = (await card.boundingBox())!;

	expect(
		lifted.y,
		`the lifted card starts at ${lifted.y.toFixed(1)} and the scroller clips everything above ${scroller.y.toFixed(1)}`
	).toBeGreaterThanOrEqual(scroller.y);
});

test('a press on the orders a pause opened keeps them open', async ({ page }) => {
	await open(page, '/tags');
	const sort = page.getByRole('combobox', { name: /Sort by/ });
	await expect(sort).toBeEnabled();
	await sort.hover();
	await expect(page.getByRole('option', { name: 'Newest first' })).toHaveCount(1);
	await sort.click();
	await page.mouse.move(0, 0);
	await expect(page.getByRole('option', { name: 'Newest first' })).toHaveCount(1);
	await page.keyboard.press('Escape');
});

test('every wall offers the same four orders the file grid does', async ({ page }) => {
	const UNIVERSAL = ['Newest first', 'Oldest first', 'Name A-Z', 'Name Z-A'];

	const SIZE_PAIR: Record<string, readonly string[]> = {
		'/browse': ['Largest file', 'Smallest file'],
		'/people': [
			'Most files',
			'Fewest files',
			'Largest in total',
			'Smallest in total',
			'Longest in total',
			'Shortest in total'
		],
		'/sites': [
			'Most files',
			'Fewest files',
			'Largest in total',
			'Smallest in total',
			'Longest in total',
			'Shortest in total'
		],
		'/tags': [
			'Most files',
			'Fewest files',
			'Largest in total',
			'Smallest in total',
			'Longest in total',
			'Shortest in total'
		],
		'/collections': [
			'Most files',
			'Fewest files',
			'Largest in total',
			'Smallest in total',
			'Longest in total',
			'Shortest in total'
		]
	};
	const OPINIONS = ['Favorites first', 'Highest rated'];

	const walls = ['/browse', '/people', '/sites', '/tags', '/collections'] as const;
	for (const screen of walls) {
		await open(page, screen);

		const sort = page.getByRole('combobox', { name: /Sort by/ });
		await expect(sort).toBeEnabled();
		await sort.click();

		for (const order of [...UNIVERSAL, ...SIZE_PAIR[screen], ...OPINIONS]) {
			await expect(
				page.getByRole('option', { name: order }),
				`${screen} does not offer ${order}`
			).toHaveCount(1);
		}

		await page.keyboard.press('Escape');
	}
});

const CAPTION_BUTTONS = 154;

test('the search field never hangs over the row below with nothing typed in it', async ({
	page
}) => {
	await page.goto('/browse');
	const bar = page.locator('header.topbar');
	const field = page.locator('header.topbar .search');
	const size = page.locator('header.topbar .size');
	await expect(field).toBeVisible();

	await page.addStyleTag({
		content: `header.topbar { padding-inline-end: ${CAPTION_BUTTONS}px !important; }`
	});

	for (const width of [1440, 1200, 1100, 1060, 1024, 1000, 960]) {
		await page.setViewportSize({ width, height: 900 });
		await expect
			.poll(
				async () => {
					const [inner, outer] = [await field.boundingBox(), await bar.boundingBox()];
					if (!inner || !outer) return null;
					return Math.round(inner.y + inner.height - (outer.y + outer.height));
				},
				{ message: `the search field hangs below the bar at ${width}px` }
			)
			.toBeLessThanOrEqual(0);

		await expect
			.poll(async () => Math.round((await field.boundingBox())!.width), {
				message: `the field went under its floor at ${width}px`
			})
			.toBeGreaterThanOrEqual(227);
		await expect(size, `the tile size left the bar at ${width}px`).toBeVisible();
	}

	const paste = page.getByRole('button', { name: 'Paste from clipboard' });
	await page.setViewportSize({ width: 1024, height: 900 });
	await expect(paste).toBeHidden();
	await page.setViewportSize({ width: 1100, height: 900 });
	await expect(paste, 'the paste half did not come back').toBeVisible();
});

test('a field too narrow for the keyboard hint drops the hint, not the row', async ({ page }) => {
	await page.setViewportSize({ width: 1600, height: 900 });
	await page.goto('/browse');
	const field = page.locator('header.topbar .search');
	const hint = page.locator('header.topbar .search .shortcut');

	await expect(hint).toBeVisible();
	const oneRow = (await field.boundingBox())?.height;
	expect(oneRow, 'the field should be one row to begin with').toBeLessThan(60);

	const track = (px: number) =>
		page.addStyleTag({
			content: `header.topbar .centre > .wrap { inline-size: ${px}px !important; }`
		});

	await track(300);
	await expect(hint, 'there is room for the hint at 300px').toBeVisible();

	for (const width of [260, 240, 228, 220, 200, 180, 160]) {
		await track(width);
		expect(
			(await field.boundingBox())?.height,
			`the field grew a row instead of dropping the hint at ${width}px`
		).toBe(oneRow);
	}

	await expect(hint).toBeHidden();
});

test('every row of the search list lies inside the bar, its words whole', async ({ page }) => {
	await page.setViewportSize({ width: 1024, height: 900 });
	await page.goto('/browse');
	await page.getByRole('combobox', { name: 'Search' }).first().click();
	const rows = page.locator('#search-suggestions [role=option]');
	const network = rows.filter({ hasText: /network/i });
	for (let presses = 0; presses < 10 && (await network.count()) === 0; presses += 1) {
		await rows
			.filter({ hasText: /Show \d+ more/ })
			.last()
			.click();
	}
	await expect(network.first(), 'Show more never reached the Network row').toBeVisible();
	await settled(page.locator('header.topbar'));
	await settled(page.locator('#search-suggestions'));

	const outside = await page.evaluate(() => {
		const bar = document.querySelector('header.topbar')!;
		const box = bar.getBoundingClientRect();
		const style = getComputedStyle(bar);
		const start = box.left + parseFloat(style.paddingLeft);
		const end = box.right - parseFloat(style.paddingRight);
		return [...document.querySelectorAll('#search-suggestions [role=option]')].flatMap((row) => {
			const at = row.getBoundingClientRect();
			const cut = [...row.querySelectorAll('span')].filter(
				(one) => one.clientWidth > 0 && one.scrollWidth > one.clientWidth
			);
			const out = at.left < start - 0.5 || at.right > end + 0.5;
			return out || cut.length > 0 ? [`${row.textContent?.trim()} (${cut.length} cut)`] : [];
		});
	});
	expect(outside, 'rows past the bar or with their words cut').toEqual([]);
});

test('the bar is one row at every width, its trail ending in an ellipsis', async ({ page }) => {
	for (const width of [1024, 1400, 1770, 2286]) {
		await page.setViewportSize({ width, height: 800 });
		for (const screen of ['/browse', '/people'] as const) {
			await page.goto(screen);
			await settled(page.locator('header.topbar'));
			const bar = page.locator('header.topbar');
			await expect(bar.locator('.centre .menus'), `${screen} at ${width}`).toBeVisible();
			await expect(bar.locator('.size input[type="range"]'), `${screen} at ${width}`).toBeVisible();
			await expect(page.locator('.bar-fold:not(.folded)'), `a row opened at ${width}`).toHaveCount(
				0
			);
			expect((await bar.boundingBox())?.height, `${screen} at ${width}`).toBe(56);
		}
	}

	await page.setViewportSize({ width: 1024, height: 800 });
	const [person] = await seedPeople(
		page,
		'Wren Halloway of the long trail that runs well past the room the bar has for it at this width',
		1
	);
	try {
		await page.goto(`/people/${person}`);
		await settled(page.locator('header.topbar'));
		const trail = page.locator('header.topbar nav[aria-label="Breadcrumb"]');
		await expect(trail).toBeVisible();
		await expect(trail.locator('button.fold')).toHaveCount(0);
		const line = await trail.locator('ol').evaluate((list) => {
			const seen = getComputedStyle(list);
			return {
				style: `${seen.textOverflow} ${seen.whiteSpace}`,
				cut: list.scrollWidth > list.clientWidth
			};
		});
		expect(line.style).toBe('ellipsis nowrap');
		expect(line.cut, 'the trail had room for itself, so nothing was cut').toBe(true);
		const steps = (await trail.locator('li > a, li > .here').allTextContents()).map((one) =>
			one.trim()
		);
		await trail.hover();
		await expect(page.getByRole('tooltip')).toHaveText(steps.join(' \u203a '));
	} finally {
		await removePeople(page, [person]);
	}
});
