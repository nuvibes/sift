import { type Page, type Request } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

const sentence = (page: Page) => page.getByRole('heading', { name: "Sift isn't responding" });
const again = (page: Page) => page.getByRole('button', { name: 'Try again' });
const box = (page: Page) => page.getByLabel('Paste a link');

const PAST_THE_WAIT = 20_000;

test('one lost answer to who is signed in is asked again by itself', async ({ page }) => {
	await signInAsAdmin(page);
	let lost = 0;
	await page.route('**/api/auth/me', (route) => {
		if (lost > 0) return route.continue();
		lost += 1;
		return route.abort('connectionreset');
	});
	await page.goto('/downloads');
	await expect(box(page)).toBeVisible();
	expect(lost).toBe(1);
});

test('a server that is gone is said, after it was asked again', async ({ page }) => {
	await signInAsAdmin(page);
	let asked = 0;
	await page.route('**/api/auth/me', (route) => {
		asked += 1;
		return route.abort('connectionrefused');
	});
	await page.goto('/downloads');
	await expect(sentence(page)).toBeVisible();
	expect(asked).toBe(3);
	const heading = (await sentence(page).boundingBox())!;
	const press = (await again(page).boundingBox())!;
	expect(press.y - (heading.y + heading.height)).toBeLessThan(120);
});

function asks(page: Page, method: 'GET' | 'POST', path: string): Promise<Request> {
	return page.waitForRequest(
		(one) => one.method() === method && new URL(one.url()).pathname === path
	);
}

for (const [what, method, path] of [
	['who is signed in', 'GET', '/api/auth/me'],
	['the settings', 'GET', '/api/settings'],
	['the lock at launch', 'POST', '/api/vault/lock']
] as const) {
	test(`${what} never answered is said, and Try again draws the page`, async ({ page }) => {
		await signInAsAdmin(page);
		await page.clock.install();
		const asked = asks(page, method, path);
		let answering = false;
		await page.route(`**${path}`, (route) => (answering ? route.continue() : undefined));
		await page.goto('/downloads');
		await asked;
		await expect(sentence(page)).toBeHidden();

		await page.clock.fastForward(PAST_THE_WAIT);
		await expect(sentence(page)).toBeVisible();
		await expect(box(page)).toBeHidden();

		answering = true;
		await again(page).click();
		await expect(box(page)).toBeVisible();
	});
}

test('an answer that comes late draws the page by itself', async ({ page }) => {
	await signInAsAdmin(page);
	await page.clock.install();
	let answer = (): void => {};
	const late = new Promise<void>((done) => (answer = done));
	const asked = asks(page, 'GET', '/api/settings');
	await page.route('**/api/settings', async (route) => {
		await late;
		await route.continue();
	});
	await page.goto('/downloads');
	await asked;
	await page.clock.fastForward(PAST_THE_WAIT);
	await expect(sentence(page)).toBeVisible();

	answer();
	await expect(box(page)).toBeVisible();
	await expect(sentence(page)).toBeHidden();
});

test('the sign-in form is drawn though its first question is never answered', async ({ page }) => {
	await page.clock.install();
	await page.route('**/api/auth/status', () => undefined);
	await page.goto('/login');
	await expect(async () => {
		await page.clock.fastForward(PAST_THE_WAIT);
		await expect(page.getByLabel('Username')).toBeVisible({ timeout: 500 });
	}).toPass();
});

const notLoaded = (page: Page) => page.getByRole('heading', { name: "Sift didn't load" });

for (const [what, files] of [
	['the file it starts from', /\/_app\/immutable\/entry\/start\./],
	['the app itself', /\/_app\/immutable\/entry\/app\./],
	['the root layout', /\/_app\/immutable\/nodes\/0\.[^/]*\.js/],
	['every script and stylesheet', /\/_app\/immutable\//]
] as const) {
	test(`${what} lost is said, and Try again draws the page`, async ({ page }) => {
		await signInAsAdmin(page);
		await page.route(files, (route) => route.abort('connectionreset'));
		await page.goto('/downloads');
		await expect(notLoaded(page)).toBeVisible();
		await expect(page.getByRole('heading')).toHaveCount(1);

		await page.unroute(files);
		await again(page).click();
		await expect(box(page)).toBeVisible();
		await expect(notLoaded(page)).toBeHidden();
	});
}

test('a script that comes late takes the message away and draws the page', async ({ page }) => {
	await signInAsAdmin(page);
	await page.clock.install();
	let send = (): void => {};
	const late = new Promise<void>((done) => (send = done));
	await page.route(/\/_app\/immutable\/entry\/app\./, async (route) => {
		await late;
		await route.continue();
	});
	await page.goto('/downloads', { waitUntil: 'commit' });
	await expect(page.locator('.app-root')).toBeAttached();
	await page.clock.fastForward(PAST_THE_WAIT);
	await expect(notLoaded(page)).toBeVisible();

	send();
	await expect(box(page)).toBeVisible();
	await expect(notLoaded(page)).toBeHidden();
});
