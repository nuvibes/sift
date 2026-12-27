import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signIn, signInAsAdmin } from './admin';
import { csrfOf } from './seed';

/* A fault in Sift itself is said with the reference its log line carries: an admin gets a press
 * that opens Logs already searched for it, a guest the reference alone. The failing read is
 * answered here, and so is the log: the server these tests run writes no such line. */

const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;
const PERSON = '/people/fault-1';

async function failThePerson(page: Page): Promise<void> {
	await page.route('**/api/people/fault-1', (route) =>
		route.fulfill({
			status: 500,
			headers: { 'x-correlation-id': REFERENCE },
			contentType: 'application/json',
			body: JSON.stringify({ detail: 'Something went wrong in Sift.' })
		})
	);
}

const problem = (page: Page) => page.getByRole('alert').filter({ hasText: REFERENCE });

test('an admin goes from the problem line to its line in the log', async ({ page }) => {
	await signInAsAdmin(page);
	await failThePerson(page);
	const searched: string[] = [];
	await page.route('**/api/logs?*', (route) => {
		const asked = new URL(route.request().url()).searchParams;
		const search = asked.get('search');
		searched.push(`${asked.get('level')} ${search}`);
		const raw = JSON.stringify({ route: '/api/people/{person_id}', correlation_id: REFERENCE });
		const line = { raw, at: '2026-01-02T03:04:05Z', level: 'error', event: 'http.error' };
		return route.fulfill({
			json: {
				lines: search === REFERENCE ? [line] : [],
				path: 'sift.log',
				size_bytes: raw.length,
				present: true,
				searched_bytes: raw.length,
				whole: true
			}
		});
	});

	await page.goto(PERSON);
	await expect(problem(page)).toContainText(SAID);
	await expect(problem(page)).not.toContainText('Try again');
	await problem(page).getByRole('link', { name: 'Open the log' }).click();

	const log = page.locator('[id="activity.log.lines"]');
	await expect(page.getByRole('searchbox', { name: 'Filter the log' })).toHaveValue(REFERENCE);
	await expect(log.locator('.line')).toHaveCount(1);
	await expect(log.locator('.line')).toContainText('http.error');
	await expect(log.locator('.line')).toBeInViewport();
	expect(new Set(searched)).toEqual(new Set([`error ${REFERENCE}`]));

	// The address alone lands there too: a refresh, or a link sent to another admin.
	await page.reload();
	await expect(page.getByRole('searchbox', { name: 'Filter the log' })).toHaveValue(REFERENCE);
	await expect(log.locator('.line')).toBeInViewport();
});

test('a guest is given the reference and no press', async ({ page, browser }) => {
	await signInAsAdmin(page);
	const username = `e2e-fault-${Date.now()}`;
	const password = 'A-Guest-Passphrase-9';
	const headers = { 'x-csrf-token': await csrfOf(page) };
	const made = await page.request.post('/api/auth/users', {
		headers,
		data: { username, password }
	});
	expect(made.ok(), `could not create the guest: ${made.status()}`).toBeTruthy();
	const { id } = (await made.json()) as { id: string };

	const theirs = await browser.newContext();
	try {
		const guest = await theirs.newPage();
		expect((await signIn(guest.request, username, password)).status()).toBe(200);
		await failThePerson(guest);
		await guest.goto(PERSON);

		await expect(problem(guest)).toContainText(SAID);
		await expect(problem(guest).getByRole('link')).toHaveCount(0);
	} finally {
		await theirs.close();
		await page.request.delete(`/api/auth/users/${id}`, { headers });
	}
});
