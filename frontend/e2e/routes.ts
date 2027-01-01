import type { APIResponse, Route } from '@playwright/test';

const AGAIN = 2;

// quirk: Playwright's route.fetch does not ask again after a connection reset, as a browser does by itself
export async function reread(route: Route, url?: string): Promise<APIResponse> {
	const method = route.request().method();
	if (method !== 'GET') throw new Error(`reread is for a GET, and this is a ${method}`);
	return route.fetch({ url, maxRetries: AGAIN });
}

export async function forward(route: Route): Promise<APIResponse> {
	return route.fetch({ headers: await route.request().allHeaders(), maxRetries: 0 });
}

export async function rewrite<T>(route: Route, change: (body: T) => void): Promise<void> {
	let answer;
	let body: T;
	try {
		answer = await reread(route);
		body = (await answer.json()) as T;
	} catch {
		await route.fallback().catch(() => undefined);
		return;
	}
	change(body);
	await route.fulfill({ response: answer, json: body }).catch(() => undefined);
}
