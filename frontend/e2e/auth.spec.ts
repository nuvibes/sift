import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { ADMIN, PASSWORD, signInAsAdmin, signInByForm } from './admin';
import { forward, reread } from './routes';
import { csrfOf, removeCollections } from './seed';

test('a signed-out visitor is sent to sign in rather than to a screen that will not load', async ({
	page
}) => {
	await page.context().clearCookies();
	await page.goto('/browse');

	await expect(page).toHaveURL(/\/(login|setup)(?:[?#]|$)/);
	await expect(page.getByRole('button', { name: /Sign in|Create account/ })).toBeVisible();
});

test('the sign-in screen is not wrapped in the application', async ({ page }) => {
	await page.context().clearCookies();
	await page.goto('/login');

	await expect(page.getByRole('navigation', { name: 'Main' })).toHaveCount(0);
	await expect(page.getByRole('combobox', { name: 'Search' })).toHaveCount(0);
});

test('signing in through the form lands on the grid', async ({ page }) => {
	await signInAsAdmin(page);
	await page.context().clearCookies();

	await page.goto('/login');
	await signInByForm(page, ADMIN, PASSWORD);
	await expect(page).toHaveURL('/browse');
	await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
});

test('an answer from before the sign-in does not send the page back to sign in', async ({
	page
}) => {
	await signInAsAdmin(page);
	await page.context().clearCookies();
	await page.goto('/login');
	await expect(page.getByLabel('Username')).toBeVisible();

	let release = (): void => {};
	const signedIn = new Promise<void>((done) => (release = done));
	let held = false;
	const refused = new Promise<number>((said) =>
		// quirk: Playwright stops a route with a count as its last answer goes out, and the page's next ask can hang
		page.route('**/api/auth/me', async (route) => {
			if (held) return route.continue();
			held = true;
			const answer = await reread(route);
			said(answer.status());
			await signedIn;
			await route.fulfill({ response: answer });
		})
	);
	await page.evaluate(() => window.dispatchEvent(new Event('focus')));
	expect(await refused).toBe(401);

	await signInByForm(page, ADMIN, PASSWORD);
	await expect(page).toHaveURL('/browse');
	const wentTo: string[] = [];
	page.on('framenavigated', (frame) => wentTo.push(new URL(frame.url()).pathname));
	const next = Promise.race([
		page.waitForResponse(
			(answer) =>
				answer.request().method() === 'GET' && answer.url().endsWith('/api/auth/me') && answer.ok()
		),
		page.waitForURL('**/login')
	]);
	release();
	await next;
	expect(wentTo).toEqual([]);
	await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
});

test('the shared sign-in leaves a browser that is already signed in alone', async ({ page }) => {
	const session = async () =>
		(await page.context().cookies()).find((cookie) => cookie.name === 'sift_session')?.value;
	await signInAsAdmin(page);
	const first = await session();
	expect(first).toBeTruthy();
	await signInAsAdmin(page);
	expect((await session()) === first, 'the session was replaced').toBe(true);
});

test('a wrong password says so without saying which half was wrong', async ({ page }) => {
	await signInAsAdmin(page);
	await page.context().clearCookies();

	await page.goto('/login');
	await page.getByLabel('Username').fill(ADMIN);
	await page.getByLabel('Password', { exact: true }).fill('Not-The-Passphrase-9');
	await page.getByRole('button', { name: 'Sign in' }).click();

	const alert = page.getByRole('alert');
	await expect(alert).toBeVisible();
	await expect(alert).not.toContainText(/no such|unknown user|does not exist/i);
	await expect(page).toHaveURL('/login');
});

test('setup cannot be reached once the instance has its admin', async ({ page }) => {
	await signInAsAdmin(page);
	await page.context().clearCookies();

	await page.goto('/setup');

	await expect(page).toHaveURL('/login');
});

test('signing in is what makes the grid reachable', async ({ page }) => {
	await signInAsAdmin(page);

	await page.goto('/browse');

	await expect(page).toHaveURL('/browse');
	await expect(page.getByRole('heading', { name: 'Browse' })).toBeVisible();
});

const FROM_THE_OTHER_TAB = [
	{
		does: 'gives the password again',
		act: async (tab: Page) =>
			tab.request.post('/api/auth/again', {
				data: { password: PASSWORD },
				headers: { 'x-csrf-token': await csrfOf(tab) }
			}),
		next: 401
	},
	{
		does: 'signs in again',
		act: (tab: Page) =>
			tab.request.post('/api/auth/login', { data: { username: ADMIN, password: PASSWORD } }),
		next: 403
	}
] as const;

for (const { does, act, next } of FROM_THE_OTHER_TAB) {
	for (const held of [true, false]) {
		const when = held ? 'on its way as' : 'sent after';
		test(`a write ${when} another tab ${does} happens once, and the page stays`, async ({
			page
		}) => {
			await signInAsAdmin(page);
			const other = await page.context().newPage();
			await other.goto('/browse');
			await page.goto('/collections/new');

			const answers: number[] = [];
			const moved = Promise.withResolvers<void>();
			const sent = Promise.withResolvers<void>();
			await page.route('**/api/collections', async (route) => {
				if (route.request().method() !== 'POST') return route.fallback();
				const first = answers.length === 0;
				sent.resolve();
				if (first && held) await moved.promise;
				const answer = await forward(route);
				answers.push(answer.status());
				await route.fulfill({ response: answer });
			});
			const leftFor: string[] = [];
			page.on('framenavigated', (frame) => leftFor.push(new URL(frame.url()).pathname));

			const name = `Two tabs ${does} ${held}`;
			await page.getByLabel('Name').fill(name);
			const save = page.getByRole('main').getByRole('button', { name: 'Save' }).first();
			if (held) {
				await save.click();
				await sent.promise;
			}
			expect((await act(other)).ok()).toBe(true);
			moved.resolve();
			if (!held) await save.click();

			await expect(page).toHaveURL(/\/collections\/(?!new)|\/login|\/browse/);
			expect(leftFor).not.toContain('/login');
			expect(answers).toEqual([held ? 401 : next, 201]);
			const listed = await page.request.get('/api/collections?limit=200');
			const made = ((await listed.json()).items as { id: string; name: string }[]).filter(
				(one) => one.name === name
			);
			await removeCollections(
				page,
				made.map((one) => one.id)
			);
			expect(made).toHaveLength(1);
		});
	}
}
