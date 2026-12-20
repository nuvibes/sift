/* The beat a page sends while a person gives it input: after input only, at most every 20 seconds. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const sent = vi.hoisted(() => ({ paths: [] as string[] }));

vi.mock('$lib/api/client', () => ({
	api: {
		post: vi.fn(async (path: string) => {
			sent.paths.push(path);
		})
	}
}));

import { IN_USE_EVERY_MS, beatWhileInUse } from './in-use';

const TEN_MINUTES = 10 * 60_000;

let stop: (() => void) | undefined;

function beats(): number {
	return sent.paths.filter((path) => path === '/jobs/in-use').length;
}

function key(): void {
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'j' }));
}

beforeEach(() => {
	vi.useFakeTimers();
	sent.paths = [];
	stop = beatWhileInUse();
});

afterEach(() => {
	stop?.();
	vi.useRealTimers();
});

describe('the beat', () => {
	it('sends nothing from a page left open with nobody giving it input, for ten minutes', () => {
		vi.advanceTimersByTime(TEN_MINUTES);
		expect(beats()).toBe(0);
	});

	it('sends nothing when the tab is hidden and shown again without input', () => {
		Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
		document.dispatchEvent(new Event('visibilitychange'));
		vi.advanceTimersByTime(TEN_MINUTES);
		Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
		document.dispatchEvent(new Event('visibilitychange'));
		window.dispatchEvent(new Event('focus'));
		vi.advanceTimersByTime(TEN_MINUTES);
		expect(beats()).toBe(0);
	});

	it('beats on the first input, then at most once every 20 seconds while input goes on', () => {
		key();
		expect(beats()).toBe(1);
		for (let second = 1; second < 20; second += 1) {
			vi.advanceTimersByTime(1000);
			window.dispatchEvent(new PointerEvent('pointerdown'));
		}
		expect(beats()).toBe(1);
		vi.advanceTimersByTime(IN_USE_EVERY_MS - 19_000);
		expect(beats()).toBe(2);
		// Input stops: one rest passes with nothing heard, and nothing more is sent.
		vi.advanceTimersByTime(TEN_MINUTES);
		expect(beats()).toBe(2);
	});

	it('counts a key, a press or touch and a scroll, as the auto-lock does', () => {
		for (const input of [
			() => key(),
			() => window.dispatchEvent(new PointerEvent('pointerdown')),
			() => document.body.dispatchEvent(new Event('scroll'))
		]) {
			input();
			vi.advanceTimersByTime(IN_USE_EVERY_MS);
		}
		expect(beats()).toBe(3);
	});

	it('beats at once after a quiet spell, and never once stopped', () => {
		key();
		vi.advanceTimersByTime(TEN_MINUTES);
		key();
		expect(beats()).toBe(2);
		stop?.();
		stop = undefined;
		key();
		vi.advanceTimersByTime(TEN_MINUTES);
		expect(beats()).toBe(2);
	});
});
