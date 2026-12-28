/* The browser's offer to install Sift: kept, made once, and never where Sift is already installed. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { install } from './install.svelte';

let stop: () => void;

function offer(prompt: () => Promise<unknown> = async () => undefined) {
	const event = Object.assign(new Event('beforeinstallprompt', { cancelable: true }), {
		prompt: vi.fn(prompt)
	});
	window.dispatchEvent(event);
	return event;
}

beforeEach(() => {
	stop = install.watch();
});

afterEach(() => {
	stop();
	vi.unstubAllGlobals();
});

describe('the offer to install', () => {
	it('is nothing until the browser makes one, and asking then does nothing', async () => {
		expect(install.offered).toBe(false);
		await expect(install.ask()).resolves.toBeUndefined();
	});

	it("is kept from the browser's own strip, and made once", async () => {
		const event = offer();
		expect(event.defaultPrevented).toBe(true);
		expect(install.offered).toBe(true);

		await install.ask();
		await install.ask();

		expect(event.prompt).toHaveBeenCalledOnce();
		expect(install.offered).toBe(false);
	});

	it('comes back when the browser sends another after a refusal', async () => {
		offer();
		await install.ask();
		offer();
		expect(install.offered).toBe(true);
	});

	it('goes quietly when the browser takes it back', async () => {
		offer(() => Promise.reject(new Error('gone')));
		await expect(install.ask()).resolves.toBeUndefined();
		expect(install.offered).toBe(false);
	});

	it('goes once Sift is installed', () => {
		offer();
		window.dispatchEvent(new Event('appinstalled'));
		expect(install.offered).toBe(false);
	});

	it('is not made inside the installed app', () => {
		vi.stubGlobal(
			'matchMedia',
			vi.fn((query: string) => ({ matches: query === '(display-mode: standalone)' }))
		);
		offer();
		expect(install.offered).toBe(false);
	});

	it('is not heard once the page stops watching', () => {
		stop();
		offer();
		expect(install.offered).toBe(false);
	});
});
