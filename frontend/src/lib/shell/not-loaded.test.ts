/**
 * What the page says when Sift's own scripts never start: drawn by the boot script, which has
 * already run by then and needs nothing else to have arrived.
 */

import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { DRAW_WAIT_MS } from './unreachable';

const HERE = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(resolve(HERE, '../../../static/theme-boot.js'), 'utf8');

/** The script, run as the browser runs it: a plain script against this document. */
const boot = () => new Function(source)();
const lost = () => window.dispatchEvent(new Event('unhandledrejection'));
const started = () => document.dispatchEvent(new Event('sift:started'));

const heading = () => document.querySelector('h1')?.textContent;

beforeEach(() => {
	vi.useFakeTimers();
	localStorage.clear();
	document.body.innerHTML = '<div class="app-root"></div>';
	boot();
});

afterEach(() => {
	started();
	vi.useRealTimers();
	document.body.innerHTML = '';
});

it('says Sift did not load the moment one of its files is refused, with a press to try again', () => {
	expect(document.querySelector('main')).toBeNull();
	lost();
	lost();

	expect([...document.querySelectorAll('main h1')].map((one) => one.textContent)).toEqual([
		"Sift didn't load"
	]);
	expect(document.querySelector('main p')?.textContent).toContain("haven't arrived");
	expect(document.querySelector('main button')?.textContent).toBe('Try again');
});

it('takes the place of the bare error page the framework draws', () => {
	document.body.innerHTML = '<div class="error"><h1>Internal Error</h1></div>';
	lost();
	expect(document.querySelectorAll('h1')).toHaveLength(1);
	expect(heading()).toBe("Sift didn't load");
});

it('says so when a file never comes, after as long as the app waits for an answer', () => {
	vi.advanceTimersByTime(DRAW_WAIT_MS - 1);
	expect(heading()).toBeUndefined();
	vi.advanceTimersByTime(1);
	expect(heading()).toBe("Sift didn't load");
});

it('goes when a slow start gets there after all, leaving the box the app draws into', () => {
	vi.advanceTimersByTime(DRAW_WAIT_MS);
	started();
	expect(document.querySelector('main')).toBeNull();
	expect(document.querySelector('.app-root')).not.toBeNull();
});

it('says nothing once Sift has started, whatever fails later', () => {
	started();
	lost();
	vi.advanceTimersByTime(DRAW_WAIT_MS * 2);
	expect(document.querySelector('main')).toBeNull();
});
