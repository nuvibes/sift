import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { removePeople, seedPeople } from './seed';

const PAGES = ['/browse', '/favorites', '/tags', '/people', '/collections', '/downloads'];

const NARROW_RAIL = { width: 1000, height: 800 };
const WIDE_RAIL = { width: 1400, height: 800 };

const WIDE = { width: 1600, height: 900 };
const NARROWER = [
	{ width: 1200, height: 800 },
	{ width: 960, height: 700 }
];

test('no screen spills past the window after it is made smaller', async ({ page }) => {
	await signInAsAdmin(page);

	const SHAPES = [
		{ media_type: 'video', width: 3840, height: 2160, duration_ms: 95_000 },
		{ media_type: 'video', width: 1080, height: 1920, duration_ms: 41_000 },
		{ media_type: 'image', width: 2400, height: 1600, duration_ms: 0 },
		{ media_type: 'gif', width: 640, height: 640, duration_ms: 2040 }
	];
	const items = Array.from({ length: 48 }, (_, index) => ({
		...SHAPES[index % SHAPES.length],
		id: `fixture-${String(index).padStart(3, '0')}`,
		favorite: false,
		rating: 6,
		concealed: false,
		thumb: true
	}));
	const page1 = { items, total: items.length, limit: 50, offset: 0 };

	await page.route('**/api/assets?*', (route) =>
		route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(page1) })
	);
	await page.route('**/api/assets/*/thumb', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'image/png',
			body: Buffer.from(
				'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
				'base64'
			)
		})
	);
	await page.route('**/api/search?*', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({ ...page1, applied: [] })
		})
	);

	const stem = `e2e-${'verylongname'.repeat(4)}-${Date.now()}`;
	const people = await seedPeople(page, stem, 12);
	await page.route('**/api/people?*', (route) => {
		const asked = new URL(route.request().url());
		asked.searchParams.set('prefix', stem);
		return route.continue({ url: asked.href });
	});

	const spilling = () =>
		page.evaluate(() => {
			const out: { tag: string; cls: string; right: number }[] = [];
			for (const el of Array.from(document.querySelectorAll('*'))) {
				const box = el.getBoundingClientRect();
				if (box.width <= 2) continue;
				if (box.right <= window.innerWidth + 1) continue;
				if (getComputedStyle(el).visibility === 'hidden') continue;
				out.push({
					tag: el.tagName,
					cls: String((el as HTMLElement).className ?? '').slice(0, 60),
					right: Math.round(box.right)
				});
			}
			return out;
		});

	try {
		for (const path of PAGES) {
			await page.setViewportSize(WIDE);
			await page.goto(path);
			await expect(page.locator('main')).toBeVisible();
			if (path === '/people')
				await expect(page.locator('.card', { hasText: stem })).toHaveCount(people.length);
			await page.waitForTimeout(800);

			for (const size of NARROWER) {
				await page.setViewportSize(size);
				await page.waitForTimeout(400);
				await expect
					.poll(spilling, `${path} at ${size.width}px has elements past the right edge`)
					.toEqual([]);
			}
		}
	} finally {
		await page.unrouteAll({ behavior: 'ignoreErrors' });
		await removePeople(page, people);
	}
});

test('nothing in the rail hangs out of the rail, at either width', async ({ page }) => {
	await signInAsAdmin(page);

	const fits = () =>
		page.evaluate(() => {
			const rail = document.querySelector('nav.rail');
			if (rail === null) return null;
			const edge = rail.getBoundingClientRect();
			const over = [];
			for (const el of Array.from(rail.querySelectorAll('*'))) {
				const box = el.getBoundingClientRect();
				if (box.width <= 0) continue;
				if (box.right > edge.right + 1 || box.left < edge.left - 1) {
					over.push({
						tag: el.tagName,
						cls: String(el.className ?? '').slice(0, 40),
						right: Math.round(box.right)
					});
				}
			}
			return { railRight: Math.round(edge.right), railWidth: Math.round(edge.width), over };
		});

	for (const size of [WIDE_RAIL, NARROW_RAIL]) {
		await page.setViewportSize(size);
		await page.goto('/browse');
		await expect(page.locator('nav.rail')).toBeVisible();
		await page.waitForTimeout(600);

		await expect
			.poll(fits, `at ${size.width}px something in the rail sticks out of it`)
			.toMatchObject({ over: [] });
	}
});
