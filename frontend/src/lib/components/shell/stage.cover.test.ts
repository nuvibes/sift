/* Filling the window with the shell, leaving it, and the bar that comes and goes while it is full. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { stage } from './stage.svelte';

const HIDES_AFTER = 2500;

let hovers = true;
let filled: Element | null = null;
let element: HTMLElement;
let unwatch: (() => void) | null = null;

const enter = vi.fn();
const leave = vi.fn();

/** What the document says once the browser has filled the window with something, or stopped. */
function fills(now: Element | null): void {
	filled = now;
	document.dispatchEvent(new Event('fullscreenchange'));
}

beforeEach(() => {
	vi.useFakeTimers();
	hovers = true;
	filled = null;
	enter.mockReset().mockResolvedValue(undefined);
	leave.mockReset().mockResolvedValue(undefined);
	vi.stubGlobal('matchMedia', (query: string) => ({
		matches: query === '(hover: hover)' && hovers,
		addEventListener: () => {},
		removeEventListener: () => {}
	}));
	Object.defineProperty(document, 'fullscreenElement', { get: () => filled, configurable: true });
	Object.defineProperty(document, 'exitFullscreen', { value: leave, configurable: true });
	element = document.body.appendChild(document.createElement('div'));
	Object.defineProperty(element, 'requestFullscreen', { value: enter });
	stage.register(element);
});

afterEach(() => {
	fills(null);
	unwatch?.();
	unwatch = null;
	stage.register(null);
	stage.driven = false;
	Reflect.deleteProperty(document, 'fullscreenElement');
	Reflect.deleteProperty(document, 'exitFullscreen');
	vi.unstubAllGlobals();
	vi.useRealTimers();
	document.body.innerHTML = '';
});

describe('filling the window', () => {
	it('asks the browser to fill it with the bar and the screen together', () => {
		stage.toggle();
		expect(enter).toHaveBeenCalledOnce();
		expect(enter.mock.contexts[0]).toBe(element);
		expect(leave).not.toHaveBeenCalled();
	});

	it('gives the window back when something already fills it, whatever that is', () => {
		filled = document.createElement('video');
		stage.toggle();
		expect(leave).toHaveBeenCalledOnce();
		expect(enter).not.toHaveBeenCalled();
	});

	it('asks for nothing before there is anything to fill it with', () => {
		stage.register(null);
		expect(() => stage.toggle()).not.toThrow();
		expect(enter).not.toHaveBeenCalled();
	});
});

describe('the bar while the window is filled', () => {
	beforeEach(() => {
		unwatch = stage.watch();
		fills(element);
	});

	it('goes after a while with nothing touched, and comes back on a movement', () => {
		expect(stage.filling).toBe(true);
		vi.advanceTimersByTime(HIDES_AFTER - 1);
		expect(stage.barHidden).toBe(false);
		vi.advanceTimersByTime(1);
		expect(stage.barHidden).toBe(true);

		document.dispatchEvent(new Event('pointermove'));
		expect(stage.barHidden).toBe(false);
	});

	it('counts from the last movement or key, not the first', () => {
		vi.advanceTimersByTime(HIDES_AFTER - 100);
		document.dispatchEvent(new Event('pointermove'));
		vi.advanceTimersByTime(HIDES_AFTER - 100);
		document.dispatchEvent(new KeyboardEvent('keydown', { key: 'j' }));
		vi.advanceTimersByTime(HIDES_AFTER - 1);
		expect(stage.barHidden).toBe(false);
		vi.advanceTimersByTime(1);
		expect(stage.barHidden).toBe(true);
	});

	it('brought back by hand, goes again on its own', () => {
		stage.toggleBar();
		expect(stage.barHidden).toBe(true);
		stage.toggleBar();
		expect(stage.barHidden).toBe(false);
		vi.advanceTimersByTime(HIDES_AFTER);
		expect(stage.barHidden).toBe(true);
	});

	it('is there again as soon as the window is given back, and stays', () => {
		vi.advanceTimersByTime(HIDES_AFTER);
		fills(null);
		expect(stage.filling).toBe(false);
		expect(stage.barHidden).toBe(false);
		vi.advanceTimersByTime(HIDES_AFTER * 2);
		expect(stage.barHidden).toBe(false);
	});

	it('is left alone by a clock that was running when the shell went', () => {
		unwatch?.();
		unwatch = null;
		vi.advanceTimersByTime(HIDES_AFTER * 2);
		expect(stage.barHidden).toBe(false);
	});
});

describe('the bar where nothing can hover', () => {
	it('never goes by itself, since a finger could not bring it back', () => {
		hovers = false;
		unwatch = stage.watch();
		fills(element);
		vi.advanceTimersByTime(HIDES_AFTER * 4);
		expect(stage.barHidden).toBe(false);
	});
});
