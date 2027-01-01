// quirk: jsdom has no Element.animate, and Svelte's transitions throw without it

import { afterAll, afterEach, vi } from 'vitest';

import { clearThePage } from './test-svelte';

const EVENTUALLY_MS = 5000;
const waitForOnce = vi.waitFor;
vi.waitFor = ((callback, options) =>
	waitForOnce(
		callback,
		typeof options === 'number' ? options : { timeout: EVENTUALLY_MS, ...options }
	)) as typeof vi.waitFor;

vi.mock('$app/state', () => ({
	page: { url: new URL('http://localhost/'), state: {}, params: {} },
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(async () => {}),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	invalidateAll: vi.fn(async () => {}),
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn()
}));

class FinishedAnimation implements Partial<Animation> {
	currentTime: number | null = 0;
	startTime: number | null = 0;
	playbackRate = 1;
	playState: AnimationPlayState = 'finished';
	pending = false;
	readonly finished: Promise<Animation>;
	onfinish: ((this: Animation, event: AnimationPlaybackEvent) => unknown) | null = null;
	oncancel: ((this: Animation, event: AnimationPlaybackEvent) => unknown) | null = null;
	effect: AnimationEffect | null = null;

	constructor() {
		this.finished = Promise.resolve(this as unknown as Animation);
		queueMicrotask(() => this.onfinish?.call(this as unknown as Animation, undefined!));
	}

	cancel(): void {
		this.playState = 'idle';
	}
	play(): void {}
	pause(): void {}
	finish(): void {}
	reverse(): void {}
	commitStyles(): void {}
	persist(): void {}
	updatePlaybackRate(rate: number): void {
		this.playbackRate = rate;
	}
	addEventListener(): void {}
	removeEventListener(): void {}
}

if (typeof Element !== 'undefined' && typeof Element.prototype.animate !== 'function') {
	Element.prototype.animate = function animate(): Animation {
		return new FinishedAnimation() as unknown as Animation;
	};
}

if (typeof Element !== 'undefined' && typeof Element.prototype.getAnimations !== 'function') {
	Element.prototype.getAnimations = function getAnimations(): Animation[] {
		return [];
	};
}

if (typeof globalThis.ResizeObserver === 'undefined') {
	globalThis.ResizeObserver = class {
		observe(): void {}
		unobserve(): void {}
		disconnect(): void {}
	} as unknown as typeof ResizeObserver;
}

// quirk: jsdom turns no pointer events into a click, and element.click() carries detail 0, not 1
export function pressWithMouse(element: Element | null | undefined): void {
	if (!element) return;
	for (const type of ['pointerdown', 'pointerup'] as const) {
		element.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0 }));
	}
	element.dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, detail: 1 })
	);
}

export const NETWORK_REFUSED = 'A unit test reached the network';

const strays: string[] = [];

const absent = new Set<string>();

export function noServerAt(...paths: string[]): void {
	for (const path of paths) absent.add(path);
}

export function requestWords(input: RequestInfo | URL, init?: RequestInit): string {
	const address = addressOf(input);
	const method = init?.method ?? (input instanceof Request ? input.method : 'GET');
	return `${method.toUpperCase()} ${address}`;
}

function addressOf(input: RequestInfo | URL): string {
	return typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
}

export async function refuseTheNetwork(
	input: RequestInfo | URL,
	init?: RequestInit
): Promise<Response> {
	const said = requestWords(input, init);
	if (absent.has(new URL(addressOf(input), 'http://localhost').pathname)) {
		throw new TypeError(`Nothing is listening in this test: ${said}`);
	}
	strays.push(said);
	throw new Error(`${NETWORK_REFUSED}: ${said}. Answer it in the test.`);
}

export function refuseStrays(): void {
	const reached = strays.splice(0);
	if (reached.length === 0) return;
	throw new Error(
		`${NETWORK_REFUSED}, and nothing in the test answered:\n  ${reached.join('\n  ')}\n` +
			'Mock `$lib/api/client`, stub `fetch`, or name a read the file is not about in `noServerAt`.'
	);
}

globalThis.fetch = refuseTheNetwork as typeof fetch;

afterEach(() => {
	clearThePage();
	refuseStrays();
});

const started = new Set<ReturnType<typeof setTimeout>>();

function kept<Start extends typeof setTimeout | typeof setInterval>(start: Start): Start {
	return new Proxy(start, {
		apply(target, self, given) {
			const timer = Reflect.apply(target, self, given) as ReturnType<typeof setTimeout>;
			started.add(timer);
			return timer;
		}
	});
}

const stopTimer = globalThis.clearTimeout;
globalThis.setTimeout = kept(globalThis.setTimeout);
globalThis.setInterval = kept(globalThis.setInterval);

export function stopTimers(): void {
	for (const timer of started) stopTimer(timer);
	started.clear();
}

const SCROLL_LOCK_CLEANUP_MS = 40;

afterAll(async () => {
	await new Promise((done) => setTimeout(done, SCROLL_LOCK_CLEANUP_MS));
	stopTimers();
	refuseStrays();
	absent.clear();
});

// quirk: A bits-ui timer reads its own derived after the component is gone, and Svelte warns every time
const LIBRARY_TEARDOWN = /node_modules[/\\](bits-ui|svelte-toolbelt)[/\\]/;
const OUR_OWN_CODE = /[/\\]frontend[/\\]src[/\\]/;

const THIS_FILE = 'test-setup';

export function isLibraryTeardownDerivedRead(message: unknown, stack: string): boolean {
	if (typeof message !== 'string' || !message.includes('derived_inert')) return false;
	const raised = stack
		.split('\n')
		.filter((frame) => !frame.includes(THIS_FILE))
		.join('\n');
	return LIBRARY_TEARDOWN.test(raised) && !OUR_OWN_CODE.test(raised);
}

const warnAnyway = console.warn.bind(console);
console.warn = (...args: unknown[]) => {
	if (isLibraryTeardownDerivedRead(args[0], new Error().stack ?? '')) return;
	warnAnyway(...args);
};
