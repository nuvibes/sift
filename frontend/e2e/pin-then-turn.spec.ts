/*
 * A wall goes on drawing its files after one of them moves. Pinning a file from its menu moves the
 * tile that has the focus, and a browser takes the focus off an element as it is moved, in the
 * middle of the wall being laid. Nothing but a real browser does that.
 */
import { type Page, type WebSocketRoute } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { seedCollection } from './seed';

const MANY = 600;

/** The tiles that have had the focus, kept in the page by `listed`. */
declare const given: Set<string>;

/**
 * A list of files that keeps its pins at the front, as the server does. The answer is how the
 * server tells the page of a file's heart, stars and pin over the live connection.
 */
async function listed(page: Page, path: string): Promise<(asset_id: string) => void> {
	let live: WebSocketRoute | undefined;
	await page.routeWebSocket('**/api/live/stream**', (socket) => void (live = socket));
	const pinned = new Set<number>();
	await page.addInitScript(() => {
		const given = new Set<string>();
		Object.assign(window, { given });
		addEventListener('focusin', ({ target }) => {
			const tile = (target as Element).closest<HTMLElement>('[data-tile-id]');
			if (tile) given.add(tile.dataset.tileId!);
		});
	});
	await page.route('**/api/assets/pin', async (route) => {
		const { asset_ids: ids } = route.request().postDataJSON() as { asset_ids: string[] };
		for (const id of ids) pinned.add(Number(id.slice(1)));
		await route.fulfill({ json: { changed: ids.length, skipped: 0 } });
	});
	await page.route(`**${path}?*`, async (route) => {
		// After a pin, answered once the closing menu has given the focus back, as a server's is.
		for (const at of pinned) await page.waitForFunction((id) => given.has(id), `f${at}`);
		const asked = new URL(route.request().url()).searchParams;
		const limit = Number(asked.get('limit') ?? '50');
		const numbers = Array.from({ length: MANY }, (_, at) => at);
		const order = [
			...numbers.filter((at) => pinned.has(at)),
			...numbers.filter((at) => !pinned.has(at))
		];
		const place = (id: string) => order.indexOf(Number(id.slice(1)));
		const [after, from] = [asked.get('after'), asked.get('from')];
		const offset =
			after !== null
				? place(after) + 1
				: from !== null
					? place(from)
					: Number(asked.get('offset') ?? '0');
		const items = order.slice(offset, offset + limit).map((at) => ({
			id: `f${at}`,
			media_type: 'image',
			width: 600 + (at % 7) * 300,
			height: 1000,
			duration_ms: null,
			favorite: true,
			rating: null,
			concealed: false,
			pinned: pinned.has(at)
		}));
		await route.fulfill({ json: { items, total: MANY, limit, offset } });
	});
	await page.route('**/api/assets/*/thumb*', (route) => route.fulfill({ status: 404 }));
	return (asset_id) =>
		live!.send(
			JSON.stringify({
				marker: 'after-the-pin',
				about: ['opinions'],
				opinions: [{ asset_id, favorite: true, rating: null, views: 0, o_count: 0, pinned: true }],
				more_opinions: false,
				commands: []
			})
		);
}

/** Pin the fourth file from its menu, as the server goes on to tell the page of it. */
async function pinTheFourth(page: Page, tell: (asset_id: string) => void): Promise<void> {
	const first = page.locator('.frame-body [data-tile-id]').first();
	await expect(first).toHaveAttribute('data-tile-id', 'f0');
	await page.locator('[data-tile-id="f3"]').click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Pin', exact: true }).click();
	await expect(first).toHaveAttribute('data-tile-id', 'f3');
	await expect(page.getByRole('menu')).toHaveCount(0);
	await expect
		.soft(page.locator('[data-tile-id="f3"] .tile'), 'the moved tile keeps the focus')
		.toBeFocused({ timeout: 1000 });
	tell('f3');
}

test.beforeEach(async ({ page }) => {
	await signInAsAdmin(page);
	// The suggestion of models is drawn above the wall and takes rows from it.
	await page.route('**/api/performance/models', (route) => route.fulfill({ status: 404 }));
});

test('Favorites draws the next pages after a file is pinned from its menu', async ({ page }) => {
	await page.setViewportSize({ width: 2286, height: 1200 });
	const tell = await listed(page, '/api/assets');
	await page.goto('/favorites');
	await pinTheFourth(page, tell);

	const pager = page.getByRole('navigation', { name: 'Pages' });
	const range = pager.locator('.range');
	for (let turn = 1; turn <= 2; turn += 1) {
		const was = await range.innerText();
		await pager.getByRole('button', { name: 'Next page' }).click();
		await expect(range).not.toHaveText(was);
		const begins = Number((await range.innerText()).split('-')[0].replace(/\D/g, '')) - 1;
		await expect(
			page.locator('.frame-body [data-tile-id]').first(),
			`what turn ${turn} draws first`
		).toHaveAttribute('data-tile-id', `f${begins}`);
	}
});

test('a Collection on a phone draws what is scrolled to after a file is pinned', async ({
	page
}) => {
	await page.setViewportSize({ width: 420, height: 900 });
	const id = await seedCollection(page, `e2e-pinned-${Date.now()}`);
	const tell = await listed(page, `/api/collections/${id}/items`);
	await page.goto(`/collections/${id}`);
	await pinTheFourth(page, tell);

	/* Which file is in the middle of the screen, wherever the wall is scrolled to. */
	const inTheMiddle = () =>
		page.evaluate(
			() =>
				document
					.elementsFromPoint(innerWidth / 3, innerHeight / 2)
					.map((one) => one.closest<HTMLElement>('[data-tile-id]')?.dataset.tileId)
					.find(Boolean) ?? null
		);
	for (const screens of [2, 4]) {
		await page.locator('.frame-body').evaluate((body, by) => {
			let box: HTMLElement | null = body as HTMLElement;
			while (box && box.scrollHeight <= box.clientHeight + 5) box = box.parentElement;
			box!.scrollTop = innerHeight * by;
		}, screens);
		await expect.poll(inTheMiddle, `the file ${screens} screens down`).not.toBeNull();
	}
});
