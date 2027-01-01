import { afterEach, beforeEach, expect } from 'vitest';
import { flushSync, mount, unmount, type Component } from 'svelte';
import { forgetMeasurements } from '$lib/grid/cards.svelte';
import { measuring } from '$lib/grid/measuring';

export const CARD = { width: 600, height: 300 };
export const MEASURED = 8;
export const WHOLE = 2 * MEASURED + 1;
export const LAST_PAGE = 2 * MEASURED;
export const SHORT = 12;

export function arrival(path: string, prefix: string, position: number): string {
	return `${path}?from=${prefix}${position}&near=${position}`;
}

interface WallServer {
	asks: Record<string, unknown>[];
	whole: number;
}

interface HeldRows {
	forget(): void;
	loading: boolean;
	at: number;
}

interface WallStandIns {
	server: WallServer;
	router: { replaced: string[] };
	at: { url: URL };
}

export function wallHarness(Wall: Component, standIns: WallStandIns, rows: HeldRows | null) {
	const { server, router, at } = standIns;
	let host: HTMLElement | null = null;
	let mounted: Record<string, unknown> | null = null;
	let browser: ReturnType<typeof measuring> | null = null;

	function forgetRows() {
		if (!rows) return;
		rows.forget();
		rows.loading = false;
		rows.at = 0;
	}

	beforeEach(() => {
		server.asks = [];
		server.whole = WHOLE;
		router.replaced = [];
		forgetMeasurements();
		forgetRows();
		Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
			configurable: true,
			get: () => 1200
		});
		Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
			configurable: true,
			get: () => 900
		});
	});

	function unmountWall() {
		if (mounted) void unmount(mounted);
		mounted = null;
		host?.remove();
		host = null;
	}

	afterEach(() => {
		unmountWall();
		browser?.done();
		browser = null;
		window.history.replaceState({}, '', '/');
	});

	async function settle() {
		for (let round = 0; round < 6; round += 1) {
			flushSync();
			await Promise.resolve();
		}
		flushSync();
	}

	async function wall(address: string): Promise<HTMLElement> {
		window.history.replaceState({}, '', address);
		at.url = new URL(`${window.location.origin}${address}`);
		const drawn = document.createElement('div');
		host = drawn;
		document.body.append(drawn);
		mounted = mount(Wall, { target: drawn, props: {} });
		await settle();
		await settle();
		return drawn;
	}

	async function measuredWall(address: string, card = CARD): Promise<HTMLElement> {
		browser = measuring(card);
		const drawn = await wall(address);
		browser.deliver();
		await settle();
		await settle();
		return drawn;
	}

	function leave() {
		unmountWall();
		forgetRows();
		server.asks = [];
	}

	function pager(named: string): HTMLButtonElement {
		const found = [...(host?.querySelectorAll('button') ?? [])].find((one) =>
			`${one.getAttribute('aria-label') ?? ''} ${one.textContent ?? ''}`
				.toLowerCase()
				.includes(named)
		);
		expect(found, `no ${named} control on the wall`).toBeTruthy();
		return found as HTMLButtonElement;
	}

	async function press(named: string) {
		pager(named).click();
		await settle();
		await settle();
	}

	return { wall, measuredWall, leave, press, settle };
}
