import { expect, test } from './test';
import { signInAsAdmin } from './admin';

const ONE_SOCKET_WITHIN_MS = 20_000;

test('the application opens exactly one connection, whatever screen is on', async ({ page }) => {
	await signInAsAdmin(page);

	const sockets: string[] = [];
	const open = new Set<object>();
	page.on('websocket', (socket) => {
		sockets.push(socket.url());
		if (!socket.url().includes('/api/live/stream')) return;
		open.add(socket);
		socket.on('close', () => open.delete(socket));
	});
	let documentAsked = false;
	page.on('request', (request) => {
		if (
			request.isNavigationRequest() &&
			request.frame() === page.mainFrame() &&
			request.resourceType() === 'document'
		) {
			documentAsked = true;
			open.clear();
		}
	});
	page.on('framenavigated', (frame) => {
		if (frame !== page.mainFrame() || !documentAsked) return;
		documentAsked = false;
		open.clear();
	});

	await page.goto('/settings/tasks?show=now');
	await expect(page.getByRole('heading', { name: 'Tasks and Activity' })).toBeVisible();
	await expect.poll(() => open.size).toBe(1);
	await page.goto('/downloads');
	await expect(page).toHaveURL(/\/downloads/);
	await expect.poll(() => open.size, { timeout: ONE_SOCKET_WITHIN_MS }).toBe(1);
	expect(sockets.filter((url) => url.includes('/api/jobs/stream'))).toHaveLength(0);
});

test('it says where the account stands before the connection is open', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/browse');

	const state = await page.request.get('/api/live');

	expect(state.status()).toBe(200);
	const body = await state.json();
	expect(body).toHaveProperty('marker');
	expect(body).toHaveProperty('about');
	expect(body).toHaveProperty('opinions');
});

test.describe('who is turned away', () => {
	test('somebody signed out gets nothing from the plain read', async ({ request }) => {
		const state = await request.get('/api/live');

		expect(state.status()).toBe(401);
	});

	test('and the connection refuses them too', async ({ page }) => {
		await page.goto('/login');

		const closed = await page.evaluate(async () => {
			const url = new URL('/api/live/stream', window.location.href);
			url.protocol = 'ws:';
			return await new Promise<string>((resolve) => {
				const socket = new WebSocket(url);
				socket.onmessage = () => resolve('it told us something');
				socket.onclose = (event) => resolve(`closed ${event.code}`);
			});
		});

		expect(closed).toBe('closed 1006');
	});
});

test('a person created in one browser appears on a wall open in another', async ({ browser }) => {
	const watching = await browser.newContext();
	const writing = await browser.newContext();
	const name = `Live Check ${Date.now()}`;
	let created: string | null = null;

	try {
		const watcher = await watching.newPage();
		const writer = await writing.newPage();
		await signInAsAdmin(watcher);
		await signInAsAdmin(writer);

		await watcher.goto('/people');
		await expect(watcher.getByRole('heading', { name: 'People' }).first()).toBeVisible();

		await watcher.getByRole('searchbox', { name: 'Search People' }).fill('Live Check');
		await expect(watcher.getByText(name)).toHaveCount(0);

		const me = await writer.request.get('/api/auth/me');
		const token = (await me.json()).csrf_token as string;
		const made = await writer.request.post('/api/people', {
			data: { name, vault: false },
			headers: { 'x-csrf-token': token }
		});
		expect(made.ok(), await made.text()).toBeTruthy();
		created = ((await made.json()) as { id: string }).id;

		await expect(watcher.getByText(name)).toBeVisible({ timeout: 20_000 });
	} finally {
		if (created !== null) {
			const page = await writing.newPage();
			const me = await page.request.get('/api/auth/me');
			const token = (await me.json()).csrf_token as string;
			await page.request.delete(`/api/people/${created}`, {
				headers: { 'x-csrf-token': token }
			});
		}
		await watching.close();
		await writing.close();
	}
});
