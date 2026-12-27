import type { APIResponse, Route } from '@playwright/test';

/** How many more times a read the server reset is asked. */
const AGAIN = 2;

/**
 * The server's own answer to an intercepted read, asked again when the connection was reset.
 *
 * The server closes a connection nobody has used for a few seconds, and the reads made here share
 * kept-open connections. One picked up as the server lets it go fails with ECONNRESET, under load
 * only. A browser asks again by itself; `route.fetch()` does when told to, and for that error
 * alone.
 *
 * Reads only: asking twice for something that writes would write twice.
 */
export async function reread(route: Route, url?: string): Promise<APIResponse> {
	const method = route.request().method();
	if (method !== 'GET') throw new Error(`reread is for a GET, and this is a ${method}`);
	return route.fetch({ url, maxRetries: AGAIN });
}

/** An intercepted write sent on once, as it left the page. */
export async function forward(route: Route): Promise<APIResponse> {
	return route.fetch({ headers: await route.request().allHeaders(), maxRetries: 0 });
}

/**
 * Answer an intercepted request with the server's own JSON, changed.
 *
 * Reading the real answer can lose a race, and losing it must not fail a test. `route.fetch()`
 * hands back a response tied to the request that made it. A page that navigates, or a test that
 * ends, retires that request while the answer is still on its way, and the read then rejects
 * ("Response has been disposed", "Test ended"). Nothing is waiting for that rejection, so it is
 * reported against whichever test the worker is running by then, which is a different test in a
 * different file, and it happens only under load.
 *
 * A request this could not stand in for is passed through, which is what the page would have got
 * without the interception. `change` runs outside the guard: a fault in it is the test's own and
 * is thrown.
 */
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
