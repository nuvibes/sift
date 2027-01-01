import { expect, test } from './test';
import { SIZE_STEPS } from '../src/lib/grid/justify';
import { signInAsAdmin } from './admin';

const PAGES = ['/browse', '/favorites', '/tags', '/people', '/sites', '/collections', '/downloads'];

test('every top-level title lands at the same x and y', async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 })
		})
	);
	await page.route('**/api/assets/*/thumb', (route) => route.fulfill({ status: 404 }));
	await page.route('**/api/search?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0, applied: [] })
		})
	);

	await page.route('**/api/performance/models', (route) => route.fulfill({ status: 404 }));

	const spots: { path: string; x: number; y: number }[] = [];
	for (const path of PAGES) {
		await page.goto(path);
		const title = page.getByRole('heading', { level: 1 }).first();
		await title.waitFor();
		const box = (await title.boundingBox())!;
		const main = (await page.locator('main').boundingBox())!;
		spots.push({ path, x: Math.round(box.x - main.x), y: Math.round(box.y - main.y) });
	}

	const xs = spots.map((s) => s.x);
	const ys = spots.map((s) => s.y);
	const spread = (ns: number[]) => Math.max(...ns) - Math.min(...ns);

	expect(spread(xs), `x varied across pages: ${JSON.stringify(spots)}`).toBeLessThanOrEqual(1);
	expect(spread(ys), `y varied across pages: ${JSON.stringify(spots)}`).toBeLessThanOrEqual(2);
});

test('no top-level header writes its own prose into the title row', async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });

	const offenders: string[] = [];
	for (const path of PAGES) {
		await page.goto(path);
		await page.getByRole('heading', { level: 1 }).first().waitFor();
		const prose = await page.locator('.page-header .row p').count();
		if (prose > 0) offenders.push(`${path} (${prose})`);
	}

	expect(offenders, `these draw a paragraph inside the title row: ${offenders.join(', ')}`).toEqual(
		[]
	);
});

test('a full-bleed screen visited once does not poison an unrelated one afterwards', async ({
	page
}) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 })
		})
	);

	const me = await page.request.get('/api/auth/me');
	const csrfToken = (await me.json()).csrf_token as string;
	async function create(path: string, data: object): Promise<string> {
		const made = await page.request.post(path, { data, headers: { 'x-csrf-token': csrfToken } });
		expect(made.ok(), await made.text()).toBeTruthy();
		return (await made.json()).id as string;
	}

	const personName = `e2e-alignment-${Date.now()}`;
	await create('/api/people', { name: personName, vault: false });

	const mainPaddingLeft = () =>
		page
			.locator('main .main-inner')
			.first()
			.evaluate((el) => parseFloat(getComputedStyle(el).paddingLeft));

	const titleLeft = async () => {
		const title = page.getByRole('heading', { level: 1 }).first();
		await title.waitFor();
		return Math.round((await title.boundingBox())!.x);
	};

	await page.goto('/browse');

	const destination = (name: string) =>
		page.locator('nav.rail').getByRole('link', { name, exact: true });

	await destination('People').click();
	await expect(page).toHaveURL(/\/people(\?|$)/);
	const framed = await titleLeft();
	expect(framed, 'a framed screen lost its own inset').toBeGreaterThan(20);

	await page.getByRole('searchbox', { name: 'Search People' }).fill(personName);
	await expect(page).toHaveURL(/[?&]q=/);
	await expect(page.locator('.card')).toHaveCount(1);
	await page.getByRole('link', { name: personName, exact: true }).click();
	await expect(page).toHaveURL(/\/people\//);

	await destination('Tags').click();
	await expect(page).toHaveURL(/\/tags(\?|$)/);
	expect(await titleLeft(), "a framed screen lost its inset after a person's own page").toBe(
		framed
	);

	await destination('Collections').click();
	await expect(page).toHaveURL(/\/collections(\?|$)/);
	expect(await titleLeft(), "a second framed screen lost its inset after a person's page").toBe(
		framed
	);

	await destination('Theater').click();
	await expect(page).toHaveURL(/\/theater$/);
	await expect(
		page.locator('main .main-inner'),
		'a screen inside the shell is being scrolled and padded by the layout again'
	).toHaveCount(0);
});

test('the Settings title starts where its section list does', async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.goto('/settings/library');
	await expect(page.getByText('Settings', { exact: true }).first()).toBeVisible();

	const lefts = await page.evaluate(() =>
		['.settings > .title', '.settings .sections .heading', '.settings .sections .item'].map(
			(selector) => {
				const element = document.querySelector(selector);
				if (!element) return { selector, left: Number.NaN };
				const range = document.createRange();
				range.selectNodeContents(element);
				const left = Math.round(range.getBoundingClientRect().left);
				range.detach();
				return { selector, left };
			}
		)
	);

	const spread = Math.max(...lefts.map((s) => s.left)) - Math.min(...lefts.map((s) => s.left));
	expect(spread, `these do not start on one line: ${JSON.stringify(lefts)}`).toBeLessThanOrEqual(1);
});

async function settled(sheet: import('@playwright/test').Locator) {
	await sheet.evaluate(async (el) => {
		await Promise.all(el.getAnimations({ subtree: true }).map((one) => one.finished));
		await new Promise(requestAnimationFrame);
	});
}

test('a modal goes away when you click beside it', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/browse');

	await page.getByRole('button', { name: 'Add', exact: true }).click();
	const sheet = page.getByRole('dialog', { name: 'Add media' });
	await expect(sheet).toBeVisible();
	await settled(sheet);

	await page.mouse.click(8, 8);

	await expect(sheet).toBeHidden();
});

test('and so does the one asking a question', async ({ page }) => {
	await signInAsAdmin(page);

	const name = `e2e-dismiss-${Date.now()}`;
	const me = await page.request.get('/api/auth/me');
	const made = await page.request.post('/api/collections', {
		data: { name },
		headers: { 'x-csrf-token': (await me.json()).csrf_token as string }
	});
	expect(made.ok(), await made.text()).toBeTruthy();
	await page.goto('/collections');
	await page.getByRole('searchbox', { name: 'Search Collections' }).fill(name);
	const row = page.locator('.card').filter({ hasText: name });
	await expect(row).toBeVisible();

	await row.click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Delete' }).click();
	const confirm = page.getByRole('alertdialog');
	await expect(confirm).toBeVisible();
	await settled(confirm);

	await page.mouse.click(8, 8);

	await expect(confirm).toBeHidden();
	await expect(row).toBeVisible();
});

test('an icon and a word inside a button are centred together', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/browse');
	await expect(page.locator('nav.rail a.item').first()).toBeVisible();

	await page.locator('nav.rail a.item').first().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Edit the sidebar' }).click();
	await expect(page.locator('button.done')).toBeVisible();

	const room = await page.evaluate(() => {
		const button = document.querySelector('button.done')!;
		const box = button.getBoundingClientRect();
		const parts = Array.from(button.children).map((child) => child.getBoundingClientRect());
		return {
			left: Math.min(...parts.map((part) => part.left)) - box.left,
			right: box.right - Math.max(...parts.map((part) => part.right))
		};
	});

	expect(Math.abs(room.left - room.right)).toBeLessThanOrEqual(0.5);
});

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
	'base64'
);

test('the chip in a tile corner centres its LETTERS, not its line box', async ({ page }) => {
	await signInAsAdmin(page);

	const items = [
		{ id: 'gif-1', media_type: 'gif', width: 800, height: 600, thumb: true, duration_ms: 2000 },
		{ id: 'vid-1', media_type: 'video', width: 800, height: 600, thumb: true, duration_ms: 112000 }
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
	await page.addInitScript(
		(size) => localStorage.setItem('sift.grid.rowHeight', String(size)),
		SIZE_STEPS[SIZE_STEPS.length - 1]
	);
	await page.route('**/api/performance/models', (route) => route.fulfill({ status: 404 }));
	await page.goto('/browse');
	await expect(page.locator('.duration')).toHaveCount(2);
	await settled(page.locator('main'));
	await page.evaluate(() => document.fonts.ready);

	const shots: { what: string; png: string }[] = [];
	for (const chip of await page.locator('.duration').all()) {
		shots.push({
			what: (await chip.textContent()) ?? '',
			png: (await chip.screenshot()).toString('base64')
		});
	}

	const chips = await page.evaluate(async (taken) => {
		const read = async (png: string) => {
			const image = new Image();
			image.src = `data:image/png;base64,${png}`;
			await image.decode();
			const canvas = document.createElement('canvas');
			canvas.width = image.width;
			canvas.height = image.height;
			const context = canvas.getContext('2d')!;
			context.drawImage(image, 0, 0);
			const { data } = context.getImageData(0, 0, image.width, image.height);

			const brightest: number[] = [];
			for (let y = 0; y < image.height; y++) {
				let most = 0;
				for (let x = 0; x < image.width; x++) {
					const at = (y * image.width + x) * 4;
					most = Math.max(most, (data[at] + data[at + 1] + data[at + 2]) / 3);
				}
				brightest.push(most);
			}
			const floor = Math.min(...brightest);
			const inked = brightest
				.map((value, y) => ({ value, y }))
				.filter((row) => row.value > floor + 60)
				.map((row) => row.y);
			return {
				above: inked[0],
				below: image.height - 1 - inked[inked.length - 1],
				height: image.height
			};
		};
		return Promise.all(taken.map(async (one) => ({ what: one.what, ...(await read(one.png)) })));
	}, shots);

	expect(chips).toHaveLength(2);
	for (const chip of chips) {
		expect(Math.abs(chip.above - chip.below), `${chip.what} sits off-centre`).toBeLessThanOrEqual(
			1
		);
	}
});

test('a glyph alone in a button is centred in it', async ({ page }) => {
	await signInAsAdmin(page);

	await page.goto('/browse?q=anything');
	await expect(page.locator('h1').first()).toBeVisible();

	await page.evaluate(async () => {
		await document.fonts.ready;
		await document.fonts.load('24px "Material Symbols Rounded"');
		await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
	});
	expect(
		await page.evaluate(() => document.fonts.check('24px "Material Symbols Rounded"', 'close')),
		'the icon font never arrived, so every measurement below would be of the fallback'
	).toBe(true);

	for (const name of ['Clear the search', 'Collapse the sidebar']) {
		const clear = page.getByRole('button', { name }).first();
		await expect(clear, `${name} is not on this screen`).toBeVisible();

		let settled = '';
		for (let tries = 0; tries < 20; tries += 1) {
			const now = JSON.stringify(await clear.boundingBox());
			if (now === settled) break;
			settled = now;
			await page.waitForTimeout(100);
		}

		const png = (await clear.screenshot()).toString('base64');

		const ink = await page.evaluate(async (shot) => {
			const image = new Image();
			image.src = `data:image/png;base64,${shot}`;
			await image.decode();
			const canvas = document.createElement('canvas');
			canvas.width = image.width;
			canvas.height = image.height;
			const context = canvas.getContext('2d')!;
			context.drawImage(image, 0, 0);
			const { data } = context.getImageData(0, 0, image.width, image.height);

			const bright = (x: number, y: number) => {
				const at = (y * image.width + x) * 4;
				return (data[at] + data[at + 1] + data[at + 2]) / 3;
			};
			let floor = 255;
			for (let y = 0; y < image.height; y++)
				for (let x = 0; x < image.width; x++) floor = Math.min(floor, bright(x, y));

			const rows: number[] = [];
			const columns: number[] = [];
			for (let y = 0; y < image.height; y++) {
				let most = 0;
				for (let x = 0; x < image.width; x++) most = Math.max(most, bright(x, y));
				if (most > floor + 40) rows.push(y);
			}
			for (let x = 0; x < image.width; x++) {
				let most = 0;
				for (let y = 0; y < image.height; y++) most = Math.max(most, bright(x, y));
				if (most > floor + 40) columns.push(x);
			}
			return {
				above: rows[0],
				below: image.height - 1 - rows[rows.length - 1],
				left: columns[0],
				right: image.width - 1 - columns[columns.length - 1]
			};
		}, png);

		expect(
			ink.above === undefined || ink.left === undefined,
			`${name}: nothing was drawn in the button, so there was no glyph to measure`
		).toBe(false);

		expect(
			Math.abs(ink.above - ink.below),
			`${name}: the glyph sits high in its button`
		).toBeLessThanOrEqual(1);
		expect(
			Math.abs(ink.left - ink.right),
			`${name}: the glyph sits off to one side`
		).toBeLessThanOrEqual(1);
	}
});

test('pointing at a link does not change the page you are on', async ({ page }) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1400, height: 900 });
	await page.route('**/api/assets?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 })
		})
	);

	await page.goto('/browse');
	const body = page.locator('.frame-body');
	await expect(body).toBeVisible();

	const bottom = async () => {
		const box = (await body.boundingBox())!;
		return Math.round(box.y + box.height);
	};
	const before = await bottom();

	for (const name of ['Theater', 'Organize', 'People', 'Collections', 'Downloads', 'Hidden']) {
		const link = page.locator('nav.rail').getByRole('link', { name, exact: true });
		if ((await link.count()) === 0) continue;
		await link.hover();
		await page.waitForTimeout(600);
		expect(
			await bottom(),
			`Pointing at ${name} changed the page behind it. Something in that route's stylesheet is ` +
				'written unanchored: a `:global` rule with no local selector in front of it reaches ' +
				'every screen, and preloading is enough to apply it.'
		).toBe(before);
	}
});

test('a trail leaves the title exactly where an untrailed one and Theater sit', async ({
	page
}) => {
	await signInAsAdmin(page);

	await page.route('**/api/people/p1', (route) =>
		route.fulfill({
			json: {
				id: 'p1',
				name: 'Wren Halloway',
				vault: false,
				asset_count: 0,
				cover_asset_id: null,
				cover_track_id: null,
				favorite: false,
				rating: null,
				shared: false,
				restricted: false
			}
		})
	);

	await page.addInitScript(() => {
		const lines: number[] = [];
		Object.assign(window, { titleLines: lines });
		const look = () => {
			const title = document.querySelector('main h1');
			const y = title ? Math.round(title.getBoundingClientRect().top) : null;
			if (y !== null && y !== lines.at(-1)) lines.push(y);
			requestAnimationFrame(look);
		};
		requestAnimationFrame(look);
	});

	async function measure(path: string) {
		await page.goto(path);
		await page.getByRole('heading', { level: 1 }).first().waitFor();
		const at = await page.evaluate(async () => {
			const frame = () => new Promise<number>((done) => requestAnimationFrame(done));
			const row = document.querySelector('.screenbar')!;
			const top = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
			let still = 0;
			let last = Number.NaN;
			for (let i = 0; i < 600 && still < 12; i++) {
				await frame();
				const now = top('main h1').top;
				still = now === last && row.getAnimations({ subtree: true }).length === 0 ? still + 1 : 0;
				last = now;
			}
			return {
				title: top('main h1').top,
				main: top('main').top,
				row: row.getBoundingClientRect().height,
				lines: (window as unknown as { titleLines: number[] }).titleLines
			};
		});
		return {
			inMain: Math.round(at.title - at.main),
			fromTop: Math.round(at.title),
			row: Math.round(at.row),
			lines: at.lines,
			inBar: (await page.locator('header.topbar nav[aria-label="Breadcrumb"] a').count()) > 0,
			banded: (await page.locator('.frame-trail').count()) > 0
		};
	}

	for (const [width, height] of [
		[1400, 900],
		[1024, 768]
	]) {
		await page.setViewportSize({ width, height });
		const bare = await measure('/people');
		expect(bare.inBar, 'a top-level wall drew a trail, which it has nowhere to go from').toBe(
			false
		);

		const trailed = await measure('/people/p1');
		if (width === 1400)
			expect(trailed.inBar, 'a person page drew no trail on the top bar').toBe(true);
		expect(trailed.banded, 'a desk frame drew a trail band of its own').toBe(false);

		const theater = await measure('/theater');

		for (const [name, one] of Object.entries({ bare, trailed, theater })) {
			const seen = JSON.stringify({ width, bare, [name]: one });
			expect(
				Math.abs(one.inMain - bare.inMain),
				`${name}'s title is off the line: ${seen}`
			).toBeLessThanOrEqual(2);
			expect(
				Math.abs(one.fromTop - bare.fromTop - (one.row - bare.row)),
				`${name}'s title moved by more than the screen's row: ${seen}`
			).toBeLessThanOrEqual(2);
			expect(
				one.lines.length,
				`${name}'s title slid as the row came in: ${seen}`
			).toBeLessThanOrEqual(2);
		}
	}
});
