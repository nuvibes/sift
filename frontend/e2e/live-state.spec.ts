import { type Browser, type BrowserContext, type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';

const SEEN_WITHIN_MS = 15_000;

async function csrf(page: Page): Promise<string> {
	const me = await page.request.get('/api/auth/me');
	return (await me.json()).csrf_token as string;
}

async function write(
	page: Page,
	method: 'post' | 'put' | 'delete',
	path: string,
	data?: object
): Promise<Record<string, unknown>> {
	const answer = await page.request[method](path, {
		data,
		headers: { 'x-csrf-token': await csrf(page) }
	});
	expect(answer.ok(), await answer.text()).toBeTruthy();
	return answer.status() === 204 ? {} : ((await answer.json()) as Record<string, unknown>);
}

// quirk: Playwright leaves a context made from the browser open until the worker ends, not the test
const opened: BrowserContext[] = [];

test.afterEach(async () => {
	for (const context of opened.splice(0)) await context.close();
});

async function twoWindows(browser: Browser) {
	const first = await browser.newContext();
	opened.push(first);
	const second = await browser.newContext();
	opened.push(second);
	const one = await first.newPage();
	const other = await second.newPage();
	await signInAsAdmin(one);
	await signInAsAdmin(other);
	return { one, other };
}

const KINDS = [
	{ wall: '/tags', api: '/api/tags', named: 'Aaa live tag' },
	{ wall: '/collections', api: '/api/collections', named: 'Aaa live collection' },
	{ wall: '/people', api: '/api/people', named: 'Aaa live person' },
	{ wall: '/sites', api: '/api/sites', named: 'Aaa live Site' }
];

for (const kind of KINDS) {
	test(`a rename in one window reaches ${kind.wall} and its page in the other`, async ({
		browser
	}) => {
		const { one, other } = await twoWindows(browser);
		const made = await write(one, 'post', kind.api, { name: kind.named });
		const id = String(made.id);
		try {
			await other.goto(`${kind.wall}/${id}`, { waitUntil: 'load' });
			await expect(other.getByText(kind.named).first()).toBeVisible();

			await write(one, 'put', `${kind.api}/${id}`, { name: `${kind.named} renamed` });

			await expect(other.getByText(`${kind.named} renamed`).first()).toBeVisible({
				timeout: SEEN_WITHIN_MS
			});
		} finally {
			await write(one, 'delete', `${kind.api}/${id}`).catch(() => undefined);
		}
	});
}

test('a saved filter saved in one window is on the other without a reload', async ({ browser }) => {
	const { one, other } = await twoWindows(browser);
	await other.goto('/browse', { waitUntil: 'load' });

	await write(one, 'post', '/api/search/saved', {
		name: 'Aaa live filter',
		query: 'filetype=mp4',
		kind: 'asset'
	});

	const saved = await other.request.get('/api/search/saved');
	const items = (await saved.json()).items as { id: string; name: string }[];
	const kept = items.find((one) => one.name === 'Aaa live filter');
	expect(kept).toBeTruthy();
	await write(one, 'delete', `/api/search/saved/${kept!.id}`);
});

test('a tunnel list open in one window follows a route chosen in the other', async ({
	browser
}) => {
	const { one, other } = await twoWindows(browser);
	await other.goto('/settings/sites', { waitUntil: 'load' });
	const reads: string[] = [];
	other.on('request', (asked) => {
		if (asked.method() === 'GET' && asked.url().includes('/api/download-routes')) {
			reads.push(asked.url());
		}
	});

	await write(one, 'put', '/api/download-routes/reddit', { route: 'direct' });

	await expect.poll(() => reads.length, { timeout: SEEN_WITHIN_MS }).toBeGreaterThan(0);
	await write(one, 'delete', '/api/download-routes/reddit');
});
