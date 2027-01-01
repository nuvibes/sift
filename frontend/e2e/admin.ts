import {
	expect,
	type APIRequestContext,
	type APIResponse,
	type BrowserContext,
	type Cookie,
	type Page
} from '@playwright/test';
import type { TourId } from '../src/lib/tips/tours';
import { writeInterfaceState } from './seed';

export const ADMIN = 'e2e-admin';

export const PASSWORD = 'An-e2e-Passphrase-9';

const SIGN_IN_DEADLINE_MS = 30_000;

const pool: Cookie[][] = [];

const POOL_LIMIT = 4;

export async function signInAsAdmin(page: Page): Promise<void> {
	const context = page.context();
	if ((await context.cookies()).length > 0 && (await signedInAfresh(page))) return;
	while (pool.length > 0) {
		const session = pool.pop()!;
		if (await resumed(page, session)) {
			lend(context, session);
			return;
		}
	}

	const setup = await page.request.post('/api/auth/setup', {
		data: { username: ADMIN, password: PASSWORD }
	});
	if (setup.status() === 409) {
		await logIn(page);
	} else {
		expect(setup.ok(), 'could not create the admin').toBeTruthy();
	}
	await writeInterfaceState(page, await tipsSeen(page));
	lend(context, await context.cookies());
}

const TOURS: Record<TourId, true> = {
	'tour.first_run': true,
	'tour.guest': true,
	'tour.first_swap': true,
	'tour.theater': true
};

export async function tipsSeen(page: Page): Promise<Record<string, string>> {
	const update = await page.request.get('/api/update/check');
	expect(update.ok(), `could not read the running version: ${update.status()}`).toBeTruthy();
	const { current_version } = (await update.json()) as { current_version: string };
	const seen = Object.keys(TOURS).map((tour) => [`seen.${tour}`, 'seen']);
	return { ...Object.fromEntries(seen), 'seen.notice.updated': current_version };
}

function lend(context: BrowserContext, session: Cookie[]): void {
	context.once('close', () => {
		if (pool.length < POOL_LIMIT) pool.push(session);
	});
}

async function resumed(page: Page, session: Cookie[]): Promise<boolean> {
	const context = page.context();
	await context.addCookies(session);
	if (await signedInAfresh(page)) return true;
	await context.clearCookies();
	return false;
}

async function signedInAfresh(page: Page): Promise<boolean> {
	const me = await page.request.get('/api/auth/me');
	if (!me.ok()) return false;
	const viewer = (await me.json()) as { username: string; role: string; locked: boolean };
	if (viewer.username !== ADMIN || viewer.role !== 'admin' || viewer.locked) return false;
	const vault = await page.request.get('/api/vault');
	return vault.ok() && !((await vault.json()) as { unlocked: boolean }).unlocked;
}

async function logIn(page: Page): Promise<void> {
	const login = await signIn(page.request, ADMIN, PASSWORD);
	expect(login.status(), `could not sign the admin in (answered ${login.status()})`).toBe(200);
}

export async function signIn(
	request: APIRequestContext,
	username: string,
	password: string,
	deadlineMs = SIGN_IN_DEADLINE_MS
): Promise<APIResponse> {
	const deadline = Date.now() + deadlineMs;
	for (;;) {
		const login = await request.post('/api/auth/login', { data: { username, password } });
		const left = deadline - Date.now();
		if (login.status() !== 429 || left <= 0) return login;
		const named = Number(login.headers()['retry-after']);
		const wait = (Number.isFinite(named) && named > 0 ? named : 1) * 1000;
		await new Promise((done) => setTimeout(done, Math.min(wait + Math.random() * 250, left)));
	}
}

export async function signInByForm(
	page: Page,
	username: string,
	password: string,
	deadlineMs = SIGN_IN_DEADLINE_MS
): Promise<void> {
	await page.getByLabel('Username').fill(username);
	await page.getByLabel('Password', { exact: true }).fill(password);
	const deadline = Date.now() + deadlineMs;
	for (;;) {
		const answered = page.waitForResponse(
			(response) =>
				response.url().endsWith('/api/auth/login') && response.request().method() === 'POST'
		);
		await page.getByRole('button', { name: 'Sign in' }).click();
		const login = await answered;
		const left = deadline - Date.now();
		if (login.status() !== 429 || left <= 0) return;
		const named = Number(login.headers()['retry-after']);
		const wait = (Number.isFinite(named) && named > 0 ? named : 1) * 1000;
		await page.waitForTimeout(Math.min(wait + Math.random() * 250, left));
	}
}
