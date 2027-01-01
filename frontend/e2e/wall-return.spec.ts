import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import { removePeople, seedPeople } from './seed';
import { pressCrumb } from './trail';

test.describe.configure({ mode: 'serial' });

const STEM = `e2e-wall-${Date.now()}`;
let seeded: string[] = [];

const VIEW = { width: 1280, height: 640 };

test.beforeAll(async ({ browser }) => {
	const page = await browser.newPage();
	await signInAsAdmin(page);
	seeded = await seedPeople(page, STEM, 140);
	await page.close();
});

test.afterAll(async ({ browser }) => {
	const page = await browser.newPage();
	await signInAsAdmin(page);
	await removePeople(page, seeded);
	await page.close();
});

test.beforeEach(async ({ page }) => {
	await page.setViewportSize(VIEW);
	await signInAsAdmin(page);
});

async function range(page: Page): Promise<string> {
	const where = page.locator('.frame-footer button.where .range');
	await expect(where).toBeVisible();
	return (await where.innerText()).replace(/\s+/g, '');
}

async function scrollTop(page: Page): Promise<number> {
	return page.evaluate(() => Math.round(document.querySelector('.frame-body')!.scrollTop));
}

async function settledTop(page: Page): Promise<number> {
	let last = -1;
	for (let tries = 0; tries < 30; tries += 1) {
		const now = await scrollTop(page);
		if (now === last) return now;
		last = now;
		await page.waitForTimeout(200);
	}
	return last;
}

async function settledRange(page: Page): Promise<string> {
	let last = '';
	for (let tries = 0; tries < 30; tries += 1) {
		const now = await range(page);
		if (now === last) return now;
		last = now;
		await page.waitForTimeout(200);
	}
	return last;
}

async function scrollBodyTo(page: Page, y: number): Promise<number> {
	await page.evaluate((to) => {
		document.querySelector('.frame-body')!.scrollTop = to;
	}, y);
	return settledTop(page);
}

async function twoPagesForward(page: Page): Promise<string> {
	await page.goto('/people');
	await expect(page.locator('.frame-body a[href^="/people/"]').first()).toBeVisible();
	const first = await settledRange(page);
	const next = page.getByRole('button', { name: 'Next page' });
	await next.click();
	await expect.poll(() => range(page)).not.toBe(first);
	const second = await settledRange(page);
	await next.click();
	await expect.poll(() => range(page)).not.toBe(second);
	const third = await settledRange(page);

	const room = await page.evaluate(() => {
		const body = document.querySelector('.frame-body')!;
		return body.scrollHeight - body.clientHeight;
	});
	expect(
		room,
		'a page of people does not overflow the body, so there is no scroll to keep'
	).toBeGreaterThan(100);
	return third;
}

// quirk: Playwright's click scrolls an element into view before it presses
async function openVisiblePerson(page: Page): Promise<void> {
	const href = await page.evaluate(() => {
		const body = document.querySelector('.frame-body')!.getBoundingClientRect();
		const links = [
			...document.querySelectorAll<HTMLAnchorElement>('.frame-body a.name[href^="/people/"]')
		];
		const shown = links.find((link) => {
			const box = link.getBoundingClientRect();
			return box.height > 0 && box.top >= body.top && box.bottom <= body.bottom;
		});
		return shown ? shown.getAttribute('href') : null;
	});
	expect(href, 'no name of a person wholly inside the scrolled body').not.toBeNull();
	const box = (await page.locator(`.frame-body a.name[href="${href}"]`).first().boundingBox())!;
	await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
	await expect(page).toHaveURL(new RegExp(`${href}(\\?|$)`));
	await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).toBeVisible();
}

test("a wall's crumb brings back the page and the scroll, exactly as the browser's Back does", async ({
	page
}) => {
	const left = await twoPagesForward(page);
	const scrolled = await scrollBodyTo(page, 400);
	expect(scrolled, 'the body did not scroll').toBeGreaterThan(100);

	await openVisiblePerson(page);
	await page.goBack();
	await expect(page).toHaveURL(/\/people(\?|$)/);
	await expect
		.poll(() => range(page), { message: 'Back did not return to the page that was left' })
		.toBe(left);
	const backRange = await settledRange(page);
	const backTop = await settledTop(page);
	expect(backRange, 'Back did not return to the page that was left').toBe(left);
	expect(
		backTop,
		'Back did not keep the scroll either, so parity would prove nothing'
	).toBeGreaterThan(0);

	await scrollBodyTo(page, 400);
	await openVisiblePerson(page);
	await pressCrumb(page, 'People');
	await expect(page).toHaveURL(/\/people(\?|$)/);
	await expect
		.poll(() => range(page), { message: 'the crumb returned to a different page of the wall' })
		.toBe(backRange);
	const crumbRange = await settledRange(page);
	const crumbTop = await settledTop(page);

	expect(crumbRange, 'the crumb returned to a different page of the wall').toBe(backRange);
	expect(
		Math.abs(crumbTop - backTop),
		`the crumb restored the body to ${crumbTop}px where Back restored it to ${backTop}px`
	).toBeLessThanOrEqual(2);
});

test('a page turn from the foot pager lands at the top of the body', async ({ page }) => {
	await page.goto('/people');
	await expect(page.locator('.frame-body a[href^="/people/"]').first()).toBeVisible();
	const first = await settledRange(page);
	const scrolled = await scrollBodyTo(page, 400);
	expect(scrolled, 'the body did not scroll, so the turn has nothing to reset').toBeGreaterThan(
		100
	);

	await page.getByRole('button', { name: 'Next page' }).click();
	await expect.poll(() => range(page)).not.toBe(first);
	await settledRange(page);
	expect(await settledTop(page), 'the next page opened part-way down').toBe(0);
});

test('Back returns a page as long as the one left, at a height where the window fits a row more', async ({
	page
}) => {
	await page.goto('/people');
	const cards = page.locator('.frame-body .wall > *');
	await expect(cards.first()).toBeVisible();
	const seen = await page.evaluate(() => {
		const wall = document.querySelector('.frame-body .wall')!;
		const card = wall.firstElementChild!.getBoundingClientRect().height;
		const gap = parseFloat(getComputedStyle(wall).rowGap) || 0;
		const box = document.querySelector('.frame-body')!.getBoundingClientRect().height;
		return { row: card + gap, gap, around: window.innerHeight - box };
	});
	expect(
		seen.around,
		'the window is no taller than the box, so the two cannot differ'
	).toBeGreaterThan(8);
	const rows = Math.max(2, Math.ceil((seen.around + seen.gap) / seen.row) + 1);
	const tall = Math.ceil(rows * seen.row - seen.gap) + 2;
	await page.setViewportSize({ width: VIEW.width, height: tall });
	await page.goto('/people');
	await expect(cards.first()).toBeVisible();
	const first = await settledRange(page);
	await page.getByRole('button', { name: 'Next page' }).click();
	await expect.poll(() => range(page)).not.toBe(first);
	const left = await settledRange(page);
	const held = await cards.count();

	await openVisiblePerson(page);
	await page.goBack();
	await expect(page).toHaveURL(/\/people(\?|$)/);
	await expect.poll(() => range(page)).toBe(left);
	await page.waitForTimeout(1500);
	expect(await settledRange(page), 'the page grew after Back').toBe(left);
	expect(await cards.count(), 'the page holds more cards after Back').toBe(held);
});
