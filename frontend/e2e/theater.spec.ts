import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { rewrite } from './routes';
import { readAll, settled } from './settled';
import { carried } from './pointer';

const CLIP = {
	id: 't1',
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

const STILL = readFileSync(
	fileURLToPath(
		new URL('../../src/sift/kernel/tests/fixtures/ingress/accepted.png', import.meta.url)
	)
);

async function serveLibrary(page: Page) {
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [CLIP], total: 1, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/t1', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(CLIP) })
	);
	await page.route('**/api/assets/*/thumb*', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/*/preview*', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/*/sprite*', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/t1/stream*', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/assets/t1/playback', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				route: 'direct',
				reason: '',
				url: '/api/assets/t1/stream',
				scale_height: null,
				projected_realtime: null,
				streamable: true,
				duration_ms: 6000,
				resume_ms: null
			})
		})
	);
	await page.route('**/api/assets/t1/view', (route) => route.fulfill({ status: 204, body: '' }));
	await page.route('**/api/theater/arrangements', (route) =>
		route.request().method() === 'GET'
			? route.fulfill({ status: 200, contentType: 'application/json', body: '{"items":[]}' })
			: route.continue()
	);

	const mine: Record<string, unknown> = {
		'theater.layout': 'side_by_side',
		'theater.autoplay': true,
		'theater.end_behaviour': 'loop_all',
		'theater.timer_seconds': 0
	};

	await page.route('**/api/settings', async (route) => {
		if (route.request().method() !== 'GET') {
			const sent = route.request().postDataJSON() as { values?: Record<string, unknown> } | null;
			const values = sent?.values ?? {};
			const keys = Object.keys(values);
			if (keys.length === 0 || !keys.every((key) => key in mine)) return route.continue();
			for (const key of keys) mine[key] = values[key];
			return route.fulfill({ status: 204, body: '' });
		}

		const swap = (node: unknown): void => {
			if (Array.isArray(node)) return node.forEach(swap);
			if (node === null || typeof node !== 'object') return;
			const one = node as Record<string, unknown>;
			if (typeof one.key === 'string' && one.key in mine) one.value = mine[one.key];
			Object.values(one).forEach(swap);
		};
		await rewrite<unknown>(route, swap);
	});
}

async function stopped(page: Page, target: ReturnType<Page['locator']>): Promise<void> {
	let previous = '';
	for (let attempt = 0; attempt < 40; attempt += 1) {
		const now = JSON.stringify(await target.boundingBox());
		if (now === previous && now !== 'null') return;
		previous = now;
		await page.waitForTimeout(50);
	}
}

function cells(page: Page) {
	return page.locator('section[aria-label^="Cell "]');
}

async function reachFor(
	page: Page,
	edge: 'top' | 'bottom',
	control: ReturnType<Page['getByRole']>
): Promise<void> {
	await expect(async () => {
		const wall = await page.locator('.wall').boundingBox();
		if (wall === null) throw new Error('there is no wall to reach across');
		const y = edge === 'top' ? wall.y + 16 : wall.y + wall.height - 20;
		await page.mouse.move(wall.x + wall.width / 2, y - 4);
		await page.mouse.move(wall.x + wall.width / 2, y);
		await expect(control).toBeVisible({ timeout: 1000 });
	}).toPass({ timeout: 20_000 });
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await serveLibrary(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

async function chooseLayout(page: Page, named: string) {
	await page.getByRole('combobox', { name: /^Choose layout( |$)/ }).click();
	await page.getByRole('option', { name: named, exact: true }).click();
}

test('a wall opens on two feeds, laid out side by side', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await settled(page.locator('html'));
	await stopped(page, cells(page).nth(1));

	const one = await cells(page).nth(0).boundingBox();
	const two = await cells(page).nth(1).boundingBox();
	expect(one).not.toBeNull();
	expect(two).not.toBeNull();
	expect(two!.x).toBeGreaterThan(one!.x);
	expect(Math.abs(two!.y - one!.y)).toBeLessThan(2);
});

test('a feed is removed from its own menu, and the last one stays', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);

	await cells(page).nth(1).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Remove this cell' }).click();
	await expect(cells(page)).toHaveCount(1);

	await cells(page).first().click({ button: 'right' });
	await expect(page.getByRole('menuitem', { name: 'Remove this cell' })).toBeDisabled();
});

test('the controls survive filling the screen, and stay above it', async ({ page }) => {
	await page.goto('/theater');
	const layout = page.getByRole('combobox', { name: /^Choose layout( |$)/ });
	await expect(layout).toBeVisible();

	const before = await layout.boundingBox();
	await page.keyboard.press('f');
	await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);

	await page.mouse.move(700, 500);
	await expect(layout, 'the controls went off the window with the rest of the page').toBeVisible();
	const after = await layout.boundingBox();
	const height = page.viewportSize()!.height;
	expect(before!.y, 'the bar was not at the top to begin with').toBeLessThan(height / 2);
	expect(after!.y, 'the bar left the top of the window').toBeLessThan(height / 2);

	const wall = await cells(page).first().boundingBox();
	expect(wall!.y, 'the bar is drawn over the wall rather than above it').toBeGreaterThanOrEqual(
		after!.y + after!.height - 1
	);
});

test('the bar goes quiet while filled, and reaching for it brings it back', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await page.keyboard.press('f');
	await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);

	const layout = page.getByRole('combobox', { name: /^Choose layout( |$)/ });
	const wall = page.locator('.wall');

	await reachFor(page, 'top', layout);
	const tallWithBar = (await wall.boundingBox())!.height;

	await page.keyboard.press('b');
	await expect(layout).toBeHidden();

	const tallWithout = (await wall.boundingBox())!.height;
	expect(tallWithout, 'the wall did not grow into the space the bar left').toBeGreaterThan(
		tallWithBar
	);

	await page.keyboard.press('b');
	await expect(layout, 'B did not bring the bars back').toBeVisible();
	await page.keyboard.press('b');
	await expect(layout).toBeHidden();

	await reachFor(page, 'top', layout);
	await expect(layout).toBeVisible();
});

test('the cells ease down with the top bar rather than jump', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await page.keyboard.press('f');
	await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
	const layout = page.getByRole('combobox', { name: /^Choose layout( |$)/ });
	await page.keyboard.press('b');
	await expect(layout).toBeHidden();
	await settled(page.locator('html'));
	await stopped(page, cells(page).first());

	const sampling = page.evaluate(
		() =>
			new Promise<number[]>((resolve) => {
				const tops: number[] = [];
				const frame = () => {
					const cell = document.querySelector('section[aria-label^="Cell "]')!;
					tops.push(cell.getBoundingClientRect().top);
					const moved = tops.some((top) => top !== tops[0]);
					const still = moved && tops.slice(-30).every((top) => top === tops.at(-1));
					if (still || tops.length > 600) resolve(tops);
					else requestAnimationFrame(frame);
				};
				requestAnimationFrame(frame);
			})
	);
	await reachFor(page, 'top', layout);
	const tops = await sampling;

	const moves = tops.filter((top, at) => at > 0 && top !== tops[at - 1]).length;
	expect(moves, 'the cells jumped to their place in one frame').toBeGreaterThan(5);
});

test('a panel goes OVER the wall rather than pushing it down', async ({ page }) => {
	await page.goto('/theater');
	const wall = cells(page).first();
	await settled(page.locator('html'));
	const before = await wall.boundingBox();

	await page.getByRole('button', { name: 'Saved Layouts', exact: true }).click();
	const panel = page.locator('.drawer').first();
	await expect(panel).toBeVisible();
	await settled(page.locator('html'));

	const after = await wall.boundingBox();
	expect(
		Math.round(after!.height),
		'the panel took height from the wall, so it is in the flow rather than over it'
	).toBeGreaterThanOrEqual(Math.round(before!.height));

	const position = await page
		.locator('.drawer')
		.first()
		.evaluate((element) => getComputedStyle(element).position);
	expect(position, 'the panel is in the flow, so it pushes whatever is under it').toBe('absolute');
});

test('a layout is chosen from the menu and applies immediately', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);

	await chooseLayout(page, 'Grid 2x2');

	await expect(cells(page)).toHaveCount(4);
	await chooseLayout(page, 'Grid 1x2 (P)');
	await expect(cells(page)).toHaveCount(2);

	await page.getByRole('combobox', { name: /^Choose layout( |$)/ }).click();
	for (const gone of ['One', 'Stacked', 'Stacked three', 'One above two', 'Two above one']) {
		await expect(page.getByRole('option', { name: gone, exact: true })).toHaveCount(0);
	}
	await expect(page.getByRole('option', { name: 'Grid 2x2', exact: true })).toBeVisible();
	await expect(page.getByRole('option', { name: 'Grid 1x2 (L)', exact: true })).toBeVisible();
});

test('the whole wall goes to the corner, not one cell of it', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);

	const corner = page.getByRole('button', { name: 'Open mini player', exact: true });
	await reachFor(page, 'bottom', corner);
	await corner.click();

	const panel = page.getByRole('region', { name: 'Mini player' });
	await expect(panel).toBeVisible();
	await expect(panel.locator('section[aria-label^="Cell "]')).toHaveCount(2);
});

test('the wall in the corner grows and shrinks with the panel', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	const corner = page.getByRole('button', { name: 'Open mini player', exact: true });
	await reachFor(page, 'bottom', corner);
	await corner.click();

	const panel = page.getByRole('region', { name: 'Mini player' });
	await expect(panel).toBeVisible();
	const feed = panel.locator('section[aria-label="Cell 1"]');
	const box = async (thing: typeof panel) => {
		const at = await thing.boundingBox();
		if (at === null) throw new Error('nothing to measure');
		return at;
	};

	let last = '';
	await expect
		.poll(async () => {
			const now = JSON.stringify(await box(panel));
			const still = now === last;
			last = now;
			if (!still) await page.waitForTimeout(100);
			return still;
		})
		.toBe(true);
	const startedAt = await box(feed);
	const panelAt = await box(panel);

	const grip = await box(panel.locator('.corner.se'));
	const held = { x: grip.x + 8, y: grip.y + 8 };
	const smaller = { x: held.x - 320, y: held.y - 260 };
	await page.mouse.move(held.x, held.y);
	await page.mouse.down();
	await carried(page, held, smaller);
	await carried(page, smaller, { x: held.x + 320, y: held.y + 260 });
	await page.mouse.up();

	const grewTo = await box(panel);
	expect(grewTo.width, 'the panel itself did not resize').toBeGreaterThan(panelAt.width + 100);

	await expect
		.poll(async () => (await box(feed)).height, {
			message: 'the wall did not grow with the panel it is in'
		})
		.toBeGreaterThan(startedAt.height + 100);

	const again = await box(panel.locator('.corner.se'));
	const larger = { x: again.x + 8, y: again.y + 8 };
	await page.mouse.move(larger.x, larger.y);
	await page.mouse.down();
	await carried(page, larger, { x: larger.x - 300, y: larger.y - 240 });
	await page.mouse.up();

	await expect
		.poll(async () => (await box(feed)).height, {
			message: 'the wall grew with the panel but would not shrink with it'
		})
		.toBeLessThan(startedAt.height + 100);
});

test('nothing on the wall wears the scrollbar of a box that should not scroll', async ({
	page
}) => {
	await page.goto('/theater');
	await chooseLayout(page, 'Grid 1x3');
	await expect(cells(page)).toHaveCount(3);
	await cells(page).first().hover();
	await settled(page.locator('html'));

	const scrollers = await page.evaluate(() => {
		const found: string[] = [];
		for (const cell of document.querySelectorAll('section[aria-label^="Cell "]')) {
			for (const node of cell.querySelectorAll('*')) {
				const box = node as HTMLElement;
				const style = getComputedStyle(box);
				const bars =
					(/(auto|scroll)/.test(style.overflowY) && box.scrollHeight > box.clientHeight + 1) ||
					(/(auto|scroll)/.test(style.overflowX) && box.scrollWidth > box.clientWidth + 1);
				if (bars) found.push(`${box.tagName}.${box.className}`);
			}
		}
		return found;
	});

	expect(scrollers, 'something inside a cell is drawn larger than the cell').toEqual([]);
});

test('every control on a cell bar answers the pointer', async ({ page }) => {
	await page.goto('/theater');
	await cells(page).first().hover();
	await settled(page.locator('html'));

	const swallowed = await page.evaluate(() => {
		const bar = document.querySelector('.player-bar');
		if (!bar) return ['there is no bar at all'];
		const lost: string[] = [];
		for (const node of bar.querySelectorAll('button, input')) {
			if (!node.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
			const box = node.getBoundingClientRect();
			if (box.width < 1 || box.height < 1) continue;
			const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
			if (!bar.contains(top)) {
				const name =
					node.getAttribute('aria-label') ??
					node.querySelector('[aria-label]')?.getAttribute('aria-label') ??
					node.className;
				lost.push(
					`${name} at ${Math.round(box.x)},${Math.round(box.y)} ${Math.round(box.width)}x${Math.round(box.height)} -> ${top?.tagName}.${(top as HTMLElement)?.className}`
				);
			}
		}
		return lost;
	});

	expect(swallowed, 'something is drawn over the cell bar and taking its clicks').toEqual([]);
});

test('a cell bar is the player bar, at the player size', async ({ page }) => {
	await page.goto('/theater');
	await cells(page).first().hover();
	await settled(page.locator('html'));

	const shape = await page.evaluate(() => {
		const bar = document.querySelector('.player-bar')!;
		const play = bar.querySelector('.play')!.getBoundingClientRect();
		const line = bar.querySelector('.timeline')!.getBoundingClientRect();
		const row = bar.querySelector('.row')!.getBoundingClientRect();
		return { play: Math.round(play.width), above: line.bottom <= row.top + 1 };
	});

	expect(shape.play, 'the play button is the size of every other icon on the row').toBe(44);
	expect(shape.above, 'the scrubber is on the same line as the transport').toBe(true);
});

test('portrait feeds reach the foot of a filled wall, and stop 8px above the bar while it is up', async ({
	page
}) => {
	const PORTRAIT = { ...CLIP, width: 1080, height: 1920 };
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [PORTRAIT], total: 1, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/t1', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(PORTRAIT) })
	);
	await page.setViewportSize({ width: 1800, height: 900 });
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await chooseLayout(page, 'Grid 1x3');
	await expect(cells(page)).toHaveCount(3);

	await page.keyboard.press('f');
	await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
	await page.keyboard.press('b');
	await expect(page.locator('.stage-bar')).toBeHidden();
	await settled(page.locator('html'));
	await stopped(page, cells(page).first());

	const bottoms = () =>
		page.evaluate(() => {
			const wall = document.querySelector('.wall')!.getBoundingClientRect();
			return {
				wall: wall.bottom,
				cells: [...document.querySelectorAll('section[aria-label^="Cell "]')].map(
					(cell) => cell.getBoundingClientRect().bottom
				)
			};
		});

	const hidden = await bottoms();
	for (const [at, bottom] of hidden.cells.entries()) {
		expect(
			Math.abs(hidden.wall - bottom),
			`cell ${at + 1} stops ${(hidden.wall - bottom).toFixed(1)}px short of the foot of the wall`
		).toBeLessThanOrEqual(1);
	}

	await reachFor(page, 'bottom', page.locator('.stage-bar'));
	await page.locator('.stage-bar').hover();
	await stopped(page, cells(page).first());
	const barTop = (await page.locator('.stage-bar').boundingBox())!.y;
	const up = await bottoms();
	for (const [at, bottom] of up.cells.entries()) {
		expect(
			Math.abs(barTop - bottom - 8),
			`cell ${at + 1} stops ${(barTop - bottom).toFixed(1)}px above the bar`
		).toBeLessThanOrEqual(1);
	}
});

test('a cell is the shape of its own picture, so nothing is padded or cropped', async ({
	page
}) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await expect(cells(page).first().locator('video, img')).toBeAttached();
	await settled(page.locator('html'));

	const wanted = CLIP.width / CLIP.height;
	const drawn = await page.evaluate(() =>
		[...document.querySelectorAll('section[aria-label^="Cell "]')].map((cell) => {
			const picture = cell.querySelector('video, img') as HTMLElement | null;
			const box = cell.getBoundingClientRect();
			return {
				ratio: box.width / box.height,
				fit: picture ? getComputedStyle(picture).objectFit : 'no picture'
			};
		})
	);

	expect(drawn.length).toBe(2);
	for (const [at, one] of drawn.entries()) {
		expect(
			Math.abs(one.ratio - wanted),
			`cell ${at + 1} is not the shape of its picture: ${one.ratio.toFixed(3)} against ${wanted.toFixed(3)}`
		).toBeLessThan(0.02);
		expect(one.fit).toBe('contain');
	}
});

test('a bar on a narrow cell stays on that cell', async ({ page }) => {
	await page.goto('/theater');
	await chooseLayout(page, 'Grid 1x3');
	await expect(cells(page)).toHaveCount(3);
	await cells(page).first().hover();
	await settled(page.locator('html'));

	const escaped = await page.evaluate(() => {
		const out: string[] = [];
		for (const cell of document.querySelectorAll('section[aria-label^="Cell "]')) {
			const bar = cell.querySelector('.player-bar');
			if (!bar) continue;
			const edge = cell.getBoundingClientRect();
			for (const node of bar.querySelectorAll('button, input')) {
				if (!node.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
				const box = node.getBoundingClientRect();
				if (box.width < 1) continue;
				if (box.left < edge.left - 1 || box.right > edge.right + 1) {
					const name =
						node.getAttribute('aria-label') ??
						node.querySelector('[aria-label]')?.getAttribute('aria-label') ??
						node.className;
					out.push(`${name} runs from ${Math.round(box.left)} to ${Math.round(box.right)}`);
				}
			}
		}
		return out;
	});

	expect(escaped, 'a control on the bar is drawn outside its own cell').toEqual([]);
});

test('a press lands on the cell even where its number sits', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await settled(page.locator('html'));
	await stopped(page, cells(page).nth(1));

	const corner = await page.evaluate(() => {
		const cell = document.querySelectorAll('section[aria-label^="Cell "]')[1];
		const badge = cell?.querySelector('.at');
		if (!badge) return null;
		const box = badge.getBoundingClientRect();
		const x = box.left + box.width / 2;
		const y = box.top + box.height / 2;
		const hit = document.elementFromPoint(x, y);
		return {
			x,
			y,
			reaches: hit?.closest('video, img.picture, canvas.picture, .say-press') !== null
		};
	});

	expect(corner, 'no number was drawn on the cell').not.toBeNull();
	expect(corner!.reaches, 'something over the cell takes the pointer where the number sits').toBe(
		true
	);

	await page.mouse.click(corner!.x, corner!.y);
	await expect(cells(page).nth(1)).toHaveClass(/chosen/);
});

test('every layout mounts only the cells of its grid, and no more videos than they are', async ({
	page
}) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	for (const [named, count] of [
		['Grid 1x1', 1],
		['Grid 1x2 (P)', 2],
		['Grid 1x3', 3],
		['Grid 1x2 (L)', 2],
		['Grid 2x2', 4]
	] as const) {
		await chooseLayout(page, named);
		await expect(cells(page), named).toHaveCount(count);
		await expect(page.locator('.grid section[aria-label^="Cell "]'), named).toHaveCount(count);
		expect(await page.locator('video').count(), named).toBeLessThanOrEqual(count);
	}
});

test('a press on the layouts a pause opened keeps them open', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	const layout = page.getByRole('combobox', { name: /^Choose layout( |$)/ });
	await layout.hover();
	await expect(layout).toHaveAttribute('aria-expanded', 'true');
	await layout.click();
	await expect(layout).toHaveAttribute('aria-expanded', 'true');

	await page.getByRole('option', { name: 'Grid 2x2', exact: true }).click();
	await expect(cells(page)).toHaveCount(4);
});

test('pointing at a facet value washes the cell it will narrow, and only that one', async ({
	page
}) => {
	await page.route('**/api/assets/facets*', (route) => {
		const facet = new URL(route.request().url()).searchParams.get('facet') ?? '';
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ facet, values: [{ value: 'runway', count: 1 }] })
		});
	});
	await page.route('**/api/assets/facets/columns*', (route) => {
		const asked = new URL(route.request().url()).searchParams.getAll('facet');
		const columns = asked.map((facet) => ({ facet, values: [{ value: 'runway', count: 1 }] }));
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ columns })
		});
	});
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);

	await page.getByRole('button', { name: 'Filter', exact: true }).click();
	const value = page.locator('.column .value').first();
	await expect(value).toBeVisible();

	await value.hover();
	await expect(
		cells(page).nth(0).locator('[data-aimed]'),
		'the chosen cell was not lit'
	).toHaveCount(1);
	await expect(
		cells(page).nth(1).locator('[data-aimed]'),
		'a cell the panel is not editing was lit'
	).toHaveCount(0);

	await page.mouse.move(1, 1);
	await expect(cells(page).nth(0).locator('[data-aimed]')).toHaveCount(0);
});

test('at a laptop width the screen row holds the menus, drawn and pressable with the pointer off the wall', async ({
	page
}) => {
	await page.setViewportSize({ width: 1366, height: 768 });
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await page.mouse.move(1361, 5);

	const sort = page.getByRole('combobox', { name: 'Sort by' });
	await expect(sort).toBeVisible();
	await sort.click({ timeout: 3000 });
	const opened = await page
		.getByRole('listbox')
		.waitFor({ state: 'visible', timeout: 2000 })
		.then(
			() => true,
			() => false
		);
	if (!opened) await sort.click({ timeout: 3000 });
	await expect(page.getByRole('listbox')).toBeVisible();
});

test('the keyboard is told Portrait and Landscape, as the pointer is', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await page.mouse.move(1, 1);

	await page.getByRole('combobox', { name: /^Choose layout( |$)/ }).focus();
	await page.keyboard.press('Enter');
	await page.keyboard.press('Home');
	const highlighted = page.locator('[role=option][data-highlighted]');
	await page.keyboard.press('ArrowDown');
	await expect(highlighted).toContainText('Grid 1x2 (P)');
	await expect(page.getByRole('tooltip').filter({ hasText: 'Portrait' })).toBeVisible();

	await page.keyboard.press('ArrowDown');
	await expect(highlighted).toContainText('Grid 1x3');
	await page.keyboard.press('ArrowDown');
	await expect(highlighted).toContainText('Grid 1x2 (L)');
	await expect(page.getByRole('tooltip').filter({ hasText: 'Landscape' })).toBeVisible();
});

test('the bar leads with the transport and keeps Shuffle in its drawer', async ({ page }) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await reachFor(page, 'bottom', page.locator('.stage-bar'));
	const labels = await readAll(page.locator('.stage-bar .row button'), (buttons) =>
		buttons.map((one) => one.getAttribute('aria-label') ?? one.textContent?.trim() ?? '')
	);
	expect(labels[0]).toMatch(/^(This is the first file|Previous)/);
	expect(labels[1]).toMatch(/^(Play|Pause)/);
	expect(labels).not.toContain('Shuffle');
});

test('a filled 1x1 Portrait cell rises as the bars leave and never dips first', async ({
	page
}) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await chooseLayout(page, 'Grid 1x1');
	await expect(cells(page)).toHaveCount(1);
	await cells(page).first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Shape' }).hover();
	await page.getByRole('menuitem', { name: /Portrait/ }).click();

	await page.keyboard.press('f');
	await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
	await reachFor(page, 'top', page.getByRole('combobox', { name: /^Choose layout( |$)/ }));
	await settled(page.locator('html'));
	await stopped(page, cells(page).first());

	const sampling = page.evaluate(
		() =>
			new Promise<number[]>((resolve) => {
				const tops: number[] = [];
				const frame = () => {
					const cell = document.querySelector('section[aria-label="Cell 1"]')!;
					tops.push(cell.getBoundingClientRect().top);
					const moved = tops.some((top) => top !== tops[0]);
					const still = moved && tops.slice(-30).every((top) => top === tops.at(-1));
					if (still || tops.length > 600) resolve(tops);
					else requestAnimationFrame(frame);
				};
				requestAnimationFrame(frame);
			})
	);
	await page.keyboard.press('b');
	const tops = await sampling;

	const end = tops.at(-1)!;
	expect(end, 'the cell did not move when the bars left').toBeLessThan(tops[0]);
	const away = Math.max(...tops) - tops[0];
	expect(away, `the cell went ${away.toFixed(1)}px down before rising`).toBeLessThanOrEqual(0.5);
});

test('leaving full screen from a 1x1 Portrait cell, the cell moves one way only', async ({
	page
}) => {
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await chooseLayout(page, 'Grid 1x1');
	await expect(cells(page)).toHaveCount(1);
	await cells(page).first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Shape' }).hover();
	await page.getByRole('menuitem', { name: /Portrait/ }).click();
	await page.keyboard.press('f');
	await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
	await settled(page.locator('html'));
	await stopped(page, cells(page).first());

	// quirk: A timer can run between two frames and read a place the browser never draws
	const sampling = page.evaluate(
		() =>
			new Promise<number[]>((resolve) => {
				const tops: number[] = [];
				const frame = () => {
					const drawn = new IntersectionObserver(([cell]) => {
						drawn.disconnect();
						tops.push(cell.boundingClientRect.top);
						const moved = tops.some((top) => top !== tops[0]);
						const still = moved && tops.slice(-30).every((top) => top === tops.at(-1));
						if (still || tops.length > 600) resolve(tops);
						else requestAnimationFrame(frame);
					});
					drawn.observe(document.querySelector('section[aria-label="Cell 1"]')!);
				};
				requestAnimationFrame(frame);
			})
	);
	await page.keyboard.press('f');
	const tops = await sampling;

	const back = tops.slice(1).map((top, at) => top - tops[at]);
	expect(Math.max(...back), 'the cell did not move when full screen was left').toBeGreaterThan(0);
	expect(
		Math.min(...back),
		`a step moved the cell back: ${back.join(', ')}`
	).toBeGreaterThanOrEqual(-0.5);
});

test('a refused folder is asked for on the token, and a name beginning with a minus is a name', async ({
	page
}) => {
	const asked: string[] = [];
	page.on('request', (request) => {
		const url = new URL(request.url());
		if (url.pathname === '/api/assets') asked.push(url.searchParams.get('q') ?? '');
	});
	await page.route('**/api/assets/facets/columns*', (route) => {
		const asked = new URL(route.request().url()).searchParams.getAll('facet');
		const columns = asked.map((facet) => {
			const value = { in: 'Raw Cuts', tags: '-cut' }[facet];
			return { facet, values: value ? [{ value, count: 1 }] : [] };
		});
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ columns })
		});
	});
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	await page.keyboard.press('Control+Space');
	await page.getByRole('button', { name: 'Filter', exact: true }).click();

	await page.locator('.column .value', { hasText: '-cut' }).first().click();
	await expect.poll(() => asked.some((q) => q.includes('tags:"-cut"'))).toBe(true);
	await expect(page.locator('.value', { hasText: /^-cut$/ }).first()).toBeVisible();
	await expect(page.locator('.value.struck', { hasText: '-cut' })).toHaveCount(0);

	await page.locator('.column .value', { hasText: 'Raw Cuts' }).first().click();
	await page.getByRole('button', { name: /^folder:\s*Raw Cuts$/ }).click();
	await expect.poll(() => asked.some((q) => q.includes('-in:"Raw Cuts"'))).toBe(true);
	expect(asked.some((q) => q.includes('in:"-Raw Cuts"'))).toBe(false);
	await expect(page.locator('.value.struck', { hasText: 'Raw Cuts' })).toHaveCount(1);
});

test('a file the window refuses is asked for again as a conversion, and the cell says why', async ({
	page
}) => {
	const SAID =
		"Your browser tried to play this file and couldn't, so it is being converted as you watch.";
	const fallbacks: string[] = [];
	await page.route('**/api/assets/t1/playback?fallback=true', (route) => {
		fallbacks.push(route.request().url());
		return route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				route: 'transcode',
				reason: SAID,
				url: '/api/assets/t1/hls/index.m3u8?route=transcode',
				scale_height: null,
				projected_realtime: 8,
				streamable: true,
				duration_ms: 6000,
				resume_ms: null
			})
		});
	});
	await page.route('**/api/assets/t1/hls/**', (route) => route.fulfill({ status: 404 }));
	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);

	await expect.poll(() => fallbacks.length).toBeGreaterThan(0);
	await expect(
		cells(page).first().getByRole('button', { name: 'Why Sift is transcoding this file' })
	).toBeAttached();
	await expect(cells(page).first().locator('.notice .words')).toHaveText(SAID);
});

test('with the bars away, Tab from the last cell lands on the controls of the wall', async ({
	page
}) => {
	const picture = { ...CLIP, media_type: 'image', duration_ms: null };
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [picture], total: 1, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/t1', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(picture) })
	);
	await page.route('**/api/assets/t1/stream*', (route) =>
		route.fulfill({ status: 200, contentType: 'image/png', body: STILL })
	);
	const bar = page.locator('.stage-bar');
	const inTheBar = () =>
		page.evaluate(() => document.activeElement?.closest('.stage-bar') !== null);

	await page.goto('/theater');
	await expect(cells(page)).toHaveCount(2);
	const last = cells(page).last().getByRole('button', { name: 'Cell 2', exact: true });
	await expect(last).toBeVisible();

	for (const filled of [false, true]) {
		if (filled) {
			await page.keyboard.press('f');
			await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
		}
		const at = filled ? 'in full screen' : 'in the window';
		const wall = (await page.locator('.wall').boundingBox())!;
		await page.mouse.move(wall.x + wall.width / 2, wall.y + wall.height / 2);
		await last.focus();
		await expect(bar, `the bar stayed up ${at}`).toHaveClass(/quiet/);
		expect(await inTheBar()).toBe(false);

		await page.keyboard.press('Tab');
		await expect.poll(inTheBar, `Tab went past the bar ${at}`).toBe(true);
		await expect(bar).not.toHaveClass(/quiet/);
	}
});
