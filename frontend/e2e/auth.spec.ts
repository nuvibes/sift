import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { ADMIN, PASSWORD, signInAsAdmin, signInByForm } from './admin';
import { reread } from './routes';
import { csrfOf, removeCollections } from './seed';

/* Signing in through the real form. The specs share a server, so the fresh-instance branch is not
 * tested; a second setup being refused is. */

test('a signed-out visitor is sent to sign in rather than to a screen that will not load', async ({
	page
}) => {
	await page.context().clearCookies();
	await page.goto('/browse');

	// Either screen, depending on whether an account exists yet; never the empty grid.
	await expect(page).toHaveURL(/\/(login|setup)$/);
	await expect(page.getByRole('button', { name: /Sign in|Create account/ })).toBeVisible();
});

test('the sign-in screen is not wrapped in the application', async ({ page }) => {
	// No shell around the form. A combobox, not a searchbox: it owns a listbox of suggestions.
	await page.context().clearCookies();
	await page.goto('/login');

	await expect(page.getByRole('navigation', { name: 'Main' })).toHaveCount(0);
	await expect(page.getByRole('combobox', { name: 'Search' })).toHaveCount(0);
});

test('signing in through the form lands on the grid', async ({ page }) => {
	await signInAsAdmin(page);
	await page.context().clearCookies();

	await page.goto('/login');
	// Pressed again while busy: every spec signs in as this account.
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

	// The window coming to the front asks who this is; the server's 401 is held until signed in.
	let release = (): void => {};
	const signedIn = new Promise<void>((done) => (release = done));
	let held = false;
	const refused = new Promise<number>((said) =>
		// Never `times: 1`: Playwright stops intercepting as the answer goes out, and the page's next
		// ask, sent at that moment, can be left unanswered.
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
	// Asked again with the new session, or the page leaves for the sign-in screen.
	const next = Promise.race([
		page.waitForResponse((answer) => answer.url().endsWith('/api/auth/me') && answer.ok()),
		page.waitForURL('**/login')
	]);
	release();
	await next;
	expect(wentTo).toEqual([]);
	await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
});

test('the shared sign-in leaves a browser that is already signed in alone', async ({ page }) => {
	/* A new sign-in ends the session before it, and a page still open on that one goes to /login
	   over whatever the test opens next. */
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
	// It must not reveal which usernames exist.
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

/* Two tabs of one browser share its session, and what one does to it refuses what the other sent
 * before or sends after. The write is one that shows if it happened twice. */

/** What another tab does to the session, and how the next write from the first tab is refused. */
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
				// As it left the page: its cookie and its token are those of that moment.
				const headers = await route.request().allHeaders();
				sent.resolve();
				if (first && held) await moved.promise;
				const answer = await route.fetch({ headers });
				answers.push(answer.status());
				await route.fulfill({ response: answer });
			});
			const leftFor: string[] = [];
			page.on('framenavigated', (frame) => leftFor.push(new URL(frame.url()).pathname));

			const name = `Two tabs ${does} ${held}`;
			await page.getByLabel('Name').fill(name);
			const save = page.getByRole('button', { name: 'Save' }).first();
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
