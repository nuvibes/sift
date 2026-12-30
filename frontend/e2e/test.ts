import {
	test as base,
	expect,
	type LaunchOptions,
	type Page,
	type Request
} from '@playwright/test';
import { PORTS_IN_ORDER } from './launch';
import { ORIGIN } from './own';

export { expect };

/** A request still waiting as the test ended: what it asked, by the names in its query and never
    their values, and for how long. */
function unanswered(request: Request, since: number): string {
	const { pathname, searchParams } = new URL(request.url());
	const names = [...new Set(searchParams.keys())].join('&');
	const waited = ((Date.now() - since) / 1000).toFixed(1);
	return `unanswered: ${request.method()} ${pathname}${names && `?${names}`} after ${waited} s`;
}

/** The page's own word on a failure: console errors, uncaught errors, requests that failed, were
    refused or were never answered. Attached beside the photograph only when the test did not end as expected, so
    a blank page on a runner says why. */
export const test = base.extend<{ page: Page }, { launchOptions: LaunchOptions }>({
	launchOptions: [PORTS_IN_ORDER, { scope: 'worker' }],
	/* This worker's own Sift, in place of the one address the configuration names. */
	baseURL: ORIGIN,
	page: async ({ page }, use, testInfo) => {
		const said: string[] = [];
		page.on('console', (message) => {
			if (message.type() === 'error' || message.type() === 'warning') {
				said.push(`console.${message.type()}: ${message.text()}`);
			}
		});
		page.on('pageerror', (error) => said.push(`pageerror: ${error.message}`));
		const waiting = new Map<Request, number>();
		page.on('request', (request) => waiting.set(request, Date.now()));
		page.on('requestfinished', (request) => waiting.delete(request));
		page.on('requestfailed', (request) => {
			waiting.delete(request);
			said.push(
				`requestfailed: ${request.method()} ${request.url()} ${request.failure()?.errorText}`
			);
		});
		page.on('response', (response) => {
			if (response.status() >= 400) {
				said.push(`http ${response.status()}: ${response.request().method()} ${response.url()}`);
			}
		});
		await use(page);
		for (const [request, since] of waiting) said.push(unanswered(request, since));
		if (testInfo.status !== testInfo.expectedStatus && said.length > 0) {
			await testInfo.attach('page-said.txt', {
				body: said.join('\n'),
				contentType: 'text/plain'
			});
		}
	}
});
