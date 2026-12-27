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

async function fail(page: Page, read: string | RegExp): Promise<void> {
	await page.route(read, (route) =>
		route.fulfill({
			status: 500,
			headers: { 'x-correlation-id': REFERENCE },
			contentType: 'application/json',
			body: JSON.stringify({ detail: 'Something went wrong in Sift.' })
		})
	);
}

const failThePerson = (page: Page) => fail(page, '**/api/people/fault-1');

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

/* A log longer than its box: one line a minute, the newest `count - 1`. */
const FIRST = Date.UTC(2026, 0, 2, 3, 0);
const lineAt = (at: number, level = 'info') => {
	const raw = JSON.stringify({ n: `n${at}`, note: 'made up for this test' });
	return { raw, at: new Date(FIRST + at * 60_000).toISOString(), level, event: `made.up.${at}` };
};

/** Answers the log with `count()` lines, or with only the fault's own among them when searched, each
 *  read once `ready` settles. */
async function serveTheLog(
	page: Page,
	count: () => number,
	ready: Promise<void> = Promise.resolve()
): Promise<void> {
	await page.route('**/api/logs?*', async (route) => {
		await ready;
		const search = new URL(route.request().url()).searchParams.get('search');
		const all = Array.from({ length: count() }, (_, at) => lineAt(at));
		const lines = all.slice(-200);
		const raw = JSON.stringify({ route: '/api/people/{person_id}', correlation_id: REFERENCE });
		const fault = { ...lineAt(20, 'error'), raw, event: 'http.error' };
		return route.fulfill({
			json: {
				lines: search === REFERENCE ? [fault] : lines,
				path: 'sift.log',
				size_bytes: 48_000,
				present: true,
				searched_bytes: 48_000,
				whole: true
			}
		});
	});
}

/** The log's answer held back until the page has gone to the log, which then fills in. */
function heldBack(page: Page): { ready: Promise<void>; arrive: () => Promise<void> } {
	let release = () => {};
	const ready = new Promise<void>((resolve) => (release = resolve));
	return {
		ready,
		arrive: async () => {
			await expect(page.locator('[id="activity.log.lines"]')).toHaveAttribute(
				'data-sift-found',
				''
			);
			release();
		}
	};
}

const theLines = (page: Page) => page.locator('[id="activity.log.lines"] .lines');
const lineOf = (page: Page, at: number) =>
	theLines(page)
		.locator('.line')
		.filter({ has: page.getByText(`made.up.${at}`, { exact: true }) });

/** How far a line stands below the top of the list's own box, in pixels. */
async function below(page: Page, at: number): Promise<number> {
	const line = await lineOf(page, at).boundingBox();
	const box = await theLines(page).boundingBox();
	return Math.round((line?.y ?? NaN) - (box?.y ?? NaN));
}

for (const viewport of [
	{ width: 1524, height: 900 },
	{ width: 375, height: 812 }
]) {
	test(`the log opens on its newest line at ${viewport.width} wide`, async ({ page }) => {
		await signInAsAdmin(page);
		await page.setViewportSize(viewport);
		const { ready, arrive } = heldBack(page);
		await serveTheLog(page, () => 120, ready);
		await page.goto('/settings/tasks?show=log#activity.log.lines');
		await arrive();

		await expect(theLines(page).locator('.line')).toHaveCount(120);
		await expect(lineOf(page, 119)).toBeInViewport({ ratio: 1 });
		await expect(lineOf(page, 0)).not.toBeInViewport();
	});

	test(`a fault opened from its link has its line in view at ${viewport.width} wide`, async ({
		page
	}) => {
		await signInAsAdmin(page);
		await page.setViewportSize(viewport);
		await failThePerson(page);
		const { ready, arrive } = heldBack(page);
		await serveTheLog(page, () => 120, ready);
		await page.goto(PERSON);
		await problem(page).getByRole('link', { name: 'Open the log' }).click();
		await arrive();

		await expect(theLines(page).locator('.line')).toHaveCount(1);
		await expect(theLines(page).locator('.line')).toContainText(REFERENCE);
		await expect(theLines(page).locator('.line')).toBeInViewport({ ratio: 1 });

		// The search cleared: the newest line is there without a scroll.
		await page.getByRole('searchbox', { name: 'Filter the log' }).fill('');
		await expect(theLines(page).locator('.line')).toHaveCount(120);
		await expect(lineOf(page, 119)).toBeInViewport({ ratio: 1 });
	});
}

test('Refresh shows the new lines at the newest end and keeps the place further back', async ({
	page
}) => {
	await signInAsAdmin(page);
	await page.setViewportSize({ width: 1524, height: 900 });
	let written = 190;
	await serveTheLog(page, () => written);
	await page.goto('/settings/tasks?show=log#activity.log.lines');
	const refresh = page.getByRole('button', { name: 'Refresh' });
	await expect(lineOf(page, 189)).toBeInViewport({ ratio: 1 });

	written = 195;
	await refresh.click();
	await expect(lineOf(page, 194)).toBeInViewport({ ratio: 1 });

	await lineOf(page, 100).evaluate((line) => line.scrollIntoView({ block: 'start' }));
	await expect(lineOf(page, 100)).toBeInViewport({ ratio: 1 });
	const before = await below(page, 100);

	// Past the 200 lines one read holds, so the oldest also leave the list.
	written = 230;
	await refresh.click();
	await expect(lineOf(page, 229)).toBeAttached();
	await expect(lineOf(page, 0)).toHaveCount(0);
	await expect(lineOf(page, 229)).not.toBeInViewport();
	await expect.poll(() => below(page, 100)).toBe(before);
});

test('a wall says the reference in place of its own sentence, inside the window at any width', async ({
	page
}) => {
	await signInAsAdmin(page);
	// The wall's own read, not one row's or the filter panel's.
	await fail(page, /\/api\/people(\?|$)/);

	for (const viewport of [
		{ width: 1524, height: 900 },
		{ width: 375, height: 812 }
	]) {
		await page.setViewportSize(viewport);
		await page.goto('/people');
		await expect(problem(page)).toContainText(SAID);
		await expect(problem(page)).not.toContainText("couldn't be loaded");
		await expect(problem(page).getByRole('link', { name: 'Open the log' })).toHaveAttribute(
			'href',
			new RegExp(`find=${REFERENCE}`)
		);
		await expect(problem(page)).toBeInViewport({ ratio: 1 });
	}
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
