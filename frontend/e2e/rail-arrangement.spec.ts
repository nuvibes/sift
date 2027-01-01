import { type Locator, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin, tipsSeen } from './admin';
import { agreed, settled, readAll, readAny } from './settled';
import { rewrite } from './routes';
import { carried } from './pointer';

test.use({ trace: 'retain-on-failure' });

const ORDER = 'sift.rail.order';
const HIDDEN = 'sift.rail.hidden';

const shown = (page: Page) =>
	readAll(page.locator('nav.rail a.item'), (links) =>
		links.map((link) => link.getAttribute('href') ?? '')
	);

const drawn = (page: Page) => expect(page.locator('nav.rail a.item').first()).toBeVisible();

async function centre(page: Page, name: string): Promise<{ x: number; y: number }> {
	const box = (await page.getByRole('link', { name, exact: true }).boundingBox())!;
	return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

async function arranging(page: Page): Promise<void> {
	await expect(page.locator('nav.rail .put-away').first()).toBeVisible();
	await expect(page.locator('.page-shield')).toHaveCount(0);
}

const accounts = new WeakMap<Page, Record<string, string | null>>();

async function remember(page: Page, order: string | null, hidden: string | null): Promise<void> {
	Object.assign(accounts.get(page) ?? {}, { 'rail.order': order, 'rail.hidden': hidden });
	await page.addInitScript(
		([orderKey, hiddenKey, storedOrder, storedHidden]) => {
			if (storedOrder === null) localStorage.removeItem(orderKey as string);
			else localStorage.setItem(orderKey as string, storedOrder as string);
			if (storedHidden === null) localStorage.removeItem(hiddenKey as string);
			else localStorage.setItem(hiddenKey as string, storedHidden as string);
		},
		[ORDER, HIDDEN, order, hidden]
	);
}

async function ownRail(page: Page): Promise<void> {
	const held: Record<string, string | null> = await tipsSeen(page);
	accounts.set(page, held);

	await page.route('**/api/settings/interface', async (route) => {
		const request = route.request();
		if (request.method() === 'PUT') {
			const sent = request.postDataJSON() as { state?: Record<string, string | null> };
			Object.assign(held, sent.state ?? {});
		}
		await route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ state: held })
		});
	});
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	await ownRail(page);
	await page.setViewportSize({ width: 1400, height: 900 });
});

test('a row moved with the keyboard stays moved', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	const before = await shown(page);
	const startedAt = before.indexOf('/collections');
	expect(startedAt, 'Collections is not on the shipped rail').toBeGreaterThan(0);

	await page.getByRole('link', { name: 'Collections', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();

	await page.getByRole('link', { name: 'Collections', exact: true }).focus();
	await page.keyboard.press('ArrowUp');

	const moved = [...before];
	moved.splice(startedAt, 1);
	moved.splice(startedAt - 1, 0, '/collections');

	await expect.poll(() => shown(page)).toEqual(moved);

	await page.reload();
	await drawn(page);

	expect(await shown(page)).toEqual(moved);
});

test('a row can cross the rule, because the rule is a position and not a wall', async ({
	page
}) => {
	await remember(
		page,
		'browse,collections,people,sites,favorites,--,tags,downloads,hidden,settings,profile',
		null
	);
	await page.goto('/browse');

	const footer = page.locator('nav.rail .footer');
	await expect(footer.locator('a[href="/tags"]')).toBeVisible();
});

test('a row put away stays away, and comes back from Appearance', async ({ page }) => {
	await page.goto('/browse');

	await page.getByRole('link', { name: 'Tags', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Hide' }).click();

	await expect(page.locator('nav.rail a[href="/tags"]')).toHaveCount(0);

	await page.reload();
	await expect(page.locator('nav.rail a[href="/tags"]')).toHaveCount(0);

	await page.goto('/settings/appearance');
	await page.getByRole('switch', { name: 'Show Tags in the sidebar' }).click();

	await expect(page.locator('nav.rail a[href="/tags"]')).toHaveCount(1);
});

test('Settings cannot be put away, because it is the way back', async ({ page }) => {
	await page.goto('/browse');

	await page.getByRole('link', { name: 'Settings', exact: true }).click({ button: 'right' });
	await expect(page.getByRole('menuitem', { name: 'Hide' })).toBeDisabled();
	await page.keyboard.press('Escape');

	await page.goto('/settings/appearance');
	await expect(page.getByRole('switch', { name: 'Show Settings in the sidebar' })).toHaveCount(0);
});

test('reset puts back both the order and everything hidden', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);
	const shipped = await shown(page);

	await remember(
		page,
		'tags,browse,collections,people,sites,favorites,--,downloads,hidden,settings,profile',
		'favorites'
	);
	await page.goto('/settings/appearance');

	await expect.poll(async () => (await shown(page))[0]).toBe('/tags');

	await page
		.locator('.row')
		.filter({ hasText: 'Reset the sidebar' })
		.getByRole('button', { name: 'Reset the sidebar', exact: true })
		.click();

	await expect.poll(() => shown(page)).toEqual(shipped);
});

test('nothing on the sidebar can be dragged until rearranging is asked for', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	const draggable = await readAll(page.locator('nav.rail a.item'), (links) =>
		links.map((link) => link.getAttribute('draggable'))
	);

	expect(draggable.length).toBeGreaterThan(0);
	expect(draggable.every((value) => value === 'false')).toBe(true);
});

test('the first painted sidebar is the stored one, never a default corrected afterwards', async ({
	page
}) => {
	await page.goto('/browse');
	await drawn(page);

	const rowsIn = (selector: string) =>
		readAll(page.locator(selector), (rows) =>
			rows.map((row) => ({
				id: row.getAttribute('data-rail-row')!,
				href: row.getAttribute('href')!
			}))
		);

	const above = await rowsIn('nav.rail .group:not(.footer) a[data-rail-row]');
	const below = await rowsIn('nav.rail .footer a[data-rail-row]');
	expect(above.length, 'nothing above the rule to rearrange').toBeGreaterThan(1);

	const rotated = [above[above.length - 1], ...above.slice(0, -1)];
	const arrangement = [...rotated.map((row) => row.id), '--', ...below.map((row) => row.id)];
	const first = rotated[0];

	await remember(page, arrangement.join(','), null);

	await page.addInitScript(() => {
		const painted: string[] = [];
		(window as unknown as { painted: string[] }).painted = painted;
		const record = () => {
			const rail = document.querySelector('nav.rail');
			if (!rail) return;
			const order = [...rail.querySelectorAll('a.item')]
				.map((link) => link.getAttribute('href'))
				.join(',');
			if (order && order !== painted[painted.length - 1]) painted.push(order);
		};
		new MutationObserver(record).observe(document, { childList: true, subtree: true });
	});

	await page.goto('/browse');
	await expect(page.locator(`nav.rail a[href="${first.href}"]`)).toBeVisible();

	const painted = await page.evaluate(() => (window as unknown as { painted: string[] }).painted);

	const stored = [...rotated, ...below].map((row) => row.href).join(',');
	const drawnRows = above.length + below.length;
	const complete = painted.filter((order) => order.split(',').length === drawnRows);

	expect(complete.length).toBeGreaterThan(0);
	expect([...new Set(complete)]).toEqual([stored]);
});

test('Recently viewed put back at the bottom stays there, whatever an older copy in the browser says', async ({
	page
}) => {
	await page.goto('/browse');
	await drawn(page);
	const shipped = await shown(page);
	expect(shipped.at(-1)).toBe('/recent');

	const older = shipped.filter((href) => href !== '/recent');
	older.splice(older.indexOf('/organize'), 0, '/recent');
	const ids = await readAll(page.locator('nav.rail a[data-rail-row]'), (rows) =>
		Object.fromEntries(
			rows.map((row) => [row.getAttribute('href'), row.getAttribute('data-rail-row')])
		)
	);
	const cached = older.map((href) => ids[href]);
	cached.splice(cached.indexOf('organize'), 0, '--');

	await page.addInitScript(
		([orderKey, order]) => localStorage.setItem(orderKey as string, order as string),
		[ORDER, cached.join(',')]
	);
	const sent: string[] = [];
	page.on('request', (request) => {
		if (request.url().endsWith('/api/settings/interface') && request.method() === 'PUT') {
			sent.push(request.postData() ?? '');
		}
	});

	await page.reload();
	await drawn(page);
	await expect.poll(() => shown(page)).toEqual(shipped);
	await page.reload();
	await drawn(page);
	await expect.poll(() => shown(page)).toEqual(shipped);
	expect(sent).toEqual([]);
});

test('holding a row down starts rearranging, and does not follow the link', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	const row = page.getByRole('link', { name: 'Tags', exact: true });
	const box = (await row.boundingBox())!;

	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	await page.waitForTimeout(700);
	await page.mouse.up();

	await expect(page.locator('nav.rail .put-away').first()).toBeVisible();
	expect(new URL(page.url()).pathname).toBe('/browse');
});

test('and a row dragged onto another lands where it was dropped, and stays there', async ({
	page
}) => {
	await page.goto('/browse');
	await drawn(page);

	await page.getByRole('link', { name: 'Tags', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await arranging(page);

	const from = await centre(page, 'Tags');
	const target = (await page.getByRole('link', { name: 'Browse', exact: true }).boundingBox())!;

	await page.mouse.move(from.x, from.y);
	await page.mouse.down();
	await carried(page, from, { x: target.x + target.width / 2, y: target.y + target.height * 0.25 });
	await page.mouse.up();

	await expect.poll(async () => (await shown(page))[0]).toBe('/tags');

	await page.reload();
	await drawn(page);
	expect((await shown(page))[0]).toBe('/tags');
});

test('picking a row up and putting it straight back leaves it where it was', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	const before = await shown(page);

	await page.getByRole('link', { name: 'Browse', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await arranging(page);

	const from = await centre(page, 'Browse');
	await page.mouse.move(from.x, from.y);
	await page.mouse.down();
	await carried(page, from, { x: from.x, y: from.y + 6 }, 6);
	await page.mouse.up();

	expect(await shown(page)).toEqual(before);
});

test('a row below the rule can be walked back above it, press after press', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	await page.getByRole('link', { name: 'Settings', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await arranging(page);
	await page.getByRole('link', { name: 'Settings', exact: true }).focus();
	await expect(page.getByRole('link', { name: 'Settings', exact: true })).toBeFocused();

	const startedAt = (await shown(page)).indexOf('/settings');

	for (let press = 0; press < 3; press += 1) await page.keyboard.press('ArrowUp');

	const landedAt = (await shown(page)).indexOf('/settings');
	expect(landedAt, 'the row stopped travelling after the first press').toBeLessThan(startedAt - 1);

	await expect(page.getByRole('link', { name: 'Settings', exact: true })).toBeFocused();
});

test('the empty space above the rule takes a drop', async ({ page }) => {
	await page.setViewportSize({ width: 1400, height: 1024 });
	await page.goto('/browse');
	await drawn(page);

	await page.getByRole('link', { name: 'Settings', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await arranging(page);

	const group = (await page.locator('nav.rail .group:not(.footer)').boundingBox())!;
	const rows = page.locator('nav.rail .group:not(.footer) a.item');
	const last = (await rows.last().boundingBox())!;
	const blank = group.y + group.height - (last.y + last.height);
	expect(blank, 'the top half does not reach past its last row').toBeGreaterThan(20);

	const gap = { x: group.x + group.width / 2, y: last.y + last.height + blank / 2 };

	const from = await centre(page, 'Settings');
	await page.mouse.move(from.x, from.y);
	await page.mouse.down();
	await carried(page, from, gap);
	await page.mouse.up();

	const order = await shown(page);
	const settingsAt = order.indexOf('/settings');
	const dividerAt = await readAll(
		page.locator('nav.rail .group:not(.footer) a.item'),
		(links) => links.length
	);
	expect(settingsAt, 'settings did not come back above the rule').toBeLessThan(dividerAt);
});

const WOBBLE = 12;

const inFooter = (page: Page) =>
	readAny(page.locator('nav.rail .footer a.item'), (links) =>
		links.map((link) => link.getAttribute('href'))
	);

async function startArranging(page: Page, row: string): Promise<void> {
	await page.getByRole('link', { name: row, exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await arranging(page);
}

async function railAtRest(page: Page): Promise<void> {
	await agreed(page, () =>
		readAll(page.locator('nav.rail :is(.row, .zone)'), (parts) =>
			parts.map((part) => {
				const { x, y, width, height } = part.getBoundingClientRect();
				return [x, y, width, height];
			})
		)
	);
}

async function dragTo(
	page: Page,
	row: string,
	to: { x: number; y: number },
	lit?: Locator
): Promise<void> {
	const from = await centre(page, row);
	await page.mouse.move(from.x, from.y);
	await page.mouse.down();
	await carried(page, from, to);
	await expect(page.locator('nav.rail.carrying'), 'the row is in the air').toBeVisible();
	await railAtRest(page);
	await carried(page, to, { x: to.x, y: to.y + WOBBLE }, 2);
	await railAtRest(page);
	if (lit) await expect(lit, 'the hand is over the destination').toHaveClass(/over/);
	await page.mouse.up();
}

async function emptySpaceOf(group: Locator): Promise<{ x: number; y: number; height: number }> {
	return group.evaluate((el) => {
		const box = el.getBoundingClientRect();
		const x = box.left + box.width / 2;
		let best = { top: 0, height: 0 };
		let top: number | null = null;
		for (let y = Math.ceil(box.top); y <= box.bottom; y++) {
			const bare = y < box.bottom && document.elementFromPoint(x, y) === el;
			if (bare && top === null) top = y;
			if (!bare && top !== null) {
				if (y - top > best.height) best = { top, height: y - top };
				top = null;
			}
		}
		return { x, y: best.top + best.height / 2, height: best.height };
	});
}

test('a row dropped in the band between the halves stays just below the rule', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	await startArranging(page, 'Tags');

	const band = (await page.locator('nav.rail .zone.between').boundingBox())!;
	await dragTo(page, 'Tags', { x: band.x + band.width / 2, y: band.y + band.height / 2 });

	await expect.poll(async () => (await inFooter(page))[0]).toBe('/tags');

	await page.reload();
	await drawn(page);
	expect((await inFooter(page))[0]).toBe('/tags');
});

test('the drop zones can be reached by a pointer even while the page is inert', async ({
	page
}) => {
	await page.setViewportSize({ width: 1400, height: 1024 });
	await page.goto('/browse');
	await drawn(page);

	await page.getByRole('link', { name: 'Tags', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await expect(page.locator('nav.rail .put-away').first()).toBeVisible();
	await expect(page.locator('.page-shield')).toHaveCount(0);

	const reach = await page.evaluate(() => {
		const band = document.querySelector('nav.rail .zone.between')!;
		const rows = [...document.querySelectorAll('nav.rail .group:not(.footer) a.item')];
		const box = band.getBoundingClientRect();
		const last = rows[rows.length - 1].getBoundingClientRect();
		const at = (x: number, y: number) => document.elementFromPoint(x, y)?.tagName ?? 'NOTHING';
		return {
			band: at(box.left + box.width / 2, box.top + box.height / 2),
			blank: at(box.left + box.width / 2, (last.bottom + box.top) / 2)
		};
	});

	expect(reach.band, 'the band is not hit-testable').toBe('DIV');
	expect(reach.blank, 'the empty space above the band is not hit-testable').toBe('DIV');
});

test('a drop in the gap BETWEEN two zones still lands somewhere', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	const before = await shown(page);
	await startArranging(page, 'Tags');

	const band = (await page.locator('nav.rail .zone.between').boundingBox())!;
	await dragTo(page, 'Tags', { x: band.x + band.width / 2, y: band.y - 2 });

	const after = await shown(page);
	expect(after, 'the drop did nothing at all').not.toEqual(before);
});

test('a row dropped in the empty space of a half stays at the end of that half', async ({
	page
}) => {
	await page.goto('/browse');
	await drawn(page);

	await startArranging(page, 'Browse');

	const footer = page.locator('nav.rail .footer');
	const space = await emptySpaceOf(footer);
	expect(space.height, 'the bottom half has room that is nothing else').toBeGreaterThan(4);

	await dragTo(page, 'Browse', { x: space.x, y: space.y - WOBBLE / 2 }, footer);

	const below = await inFooter(page);
	expect(below[below.length - 1]).toBe('/browse');
});

test('the drop zones do not change size while a row is in the air', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	const below = await inFooter(page);
	const firstBelow = below[0];
	const label = await page.locator(`nav.rail a[href="${firstBelow}"] .label`).innerText();

	await startArranging(page, label);

	const band = page.locator('nav.rail .zone.between');
	const room = () =>
		band.evaluate((el) => ({
			height: (el as HTMLElement).offsetHeight,
			top: (el as HTMLElement).offsetTop
		}));
	const resting = (await band.boundingBox())!;
	const before = await room();

	const from = await centre(page, label);
	await page.mouse.move(from.x, from.y);
	await page.mouse.down();
	await carried(page, from, {
		x: resting.x + resting.width / 2,
		y: resting.y + resting.height / 2
	});

	await expect(band).toHaveClass(/over/);
	await settled(band);

	expect(await room()).toEqual(before);

	await page.mouse.up();
});

test('the rows move while a row is being dragged, not when it is let go', async ({ page }) => {
	await page.goto('/browse');
	await drawn(page);

	await page.getByRole('link', { name: 'Tags', exact: true }).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await arranging(page);

	const before = await shown(page);
	const started = before.indexOf('/tags');
	expect(started, 'Tags is not on the rail to drag').toBeGreaterThan(0);

	const from = await centre(page, 'Tags');
	const target = (await page.getByRole('link', { name: 'Browse', exact: true }).boundingBox())!;

	await page.mouse.move(from.x, from.y);
	await page.mouse.down();
	await carried(page, from, { x: target.x + target.width / 2, y: target.y + target.height * 0.1 });

	await expect
		.poll(async () => (await shown(page)).indexOf('/tags'), {
			message: 'the rail did not move until the row was let go'
		})
		.toBeLessThan(started);

	await page.mouse.up();
});

test('the sidebar can be rearranged from Appearance as well', async ({ page }) => {
	await page.goto('/settings/appearance');
	await expect(page.getByRole('heading', { name: 'Appearance' })).toBeVisible();

	const order = () =>
		readAll(page.locator('.rows li'), (rows) =>
			rows.map((row) => row.querySelector('.what')?.textContent?.trim())
		);

	const before = await order();
	const second = before[1];
	expect(second, 'not enough rows to rearrange').toBeTruthy();

	await page.locator('.rows li').nth(1).locator('.handle').focus();
	await page.keyboard.press('Alt+ArrowUp');

	await expect.poll(async () => (await order())[0]).toBe(second);

	await page.reload();
	await expect(page.getByRole('heading', { name: 'Appearance' })).toBeVisible();
	expect((await order())[0]).toBe(second);
});

for (const height of [460, 900])
	test(`the leaf comes and goes without moving a row, in a window ${height} tall`, async ({
		page
	}) => {
		await page.setViewportSize({ width: 1400, height });
		let eco = false;
		await page.routeWebSocket('**/api/live/stream**', () => {});
		await page.route('**/api/jobs/glance', (route) =>
			rewrite<{ running: number; stepping_back: boolean; turbo_mode: boolean }>(route, (body) => {
				body.running = 1;
				body.stepping_back = eco;
				body.turbo_mode = false;
			})
		);
		const leaf = page.locator('nav.rail .turbo-mode button');
		const open = async () => {
			const read = page.waitForResponse(
				(answer) => answer.request().method() === 'GET' && answer.url().endsWith('/api/jobs/glance')
			);
			await page.goto('/browse');
			await read;
			await drawn(page);
			await expect(leaf).toHaveCount(eco ? 1 : 0);
			return agreed(page, () =>
				readAll(page.locator('nav.rail a.item'), (rows) =>
					rows.map((row) => `${row.getAttribute('href')} ${row.getBoundingClientRect().top}`)
				)
			);
		};

		const before = await open();
		eco = true;
		expect(await open()).toEqual(before);
	});
