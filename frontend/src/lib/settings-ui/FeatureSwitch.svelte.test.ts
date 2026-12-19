/* The switch first on a recognition feature's pane: the same setting Identify's page draws. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { toasts } from '$lib/shell/toasts.svelte';
import { hiddenWhile, revealSetting } from './settings-anchor.svelte';
import FeatureSwitch, { COPY } from './FeatureSwitch.svelte';

const SWITCH = { key: 'faces.enabled', value: false, default: false, label: 'Recognize faces' };
const HIDES = { 'faces.threshold': 'How sure a match must be' };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
let scrolled: typeof Element.prototype.scrollIntoView;

beforeEach(() => {
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	scrolled = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	Element.prototype.scrollIntoView = scrolled;
	vi.restoreAllMocks();
});

function draw(on: boolean, onchange: (on: boolean) => void = () => undefined): void {
	drawn = mount(FeatureSwitch, {
		target: host,
		props: { entry: SWITCH, on, onchange, hides: HIDES }
	}) as Record<string, unknown>;
	flushSync();
}

it('is the switch itself, under its own name and address, and saves through the pane', () => {
	const saved: boolean[] = [];
	draw(false, (on) => saved.push(on));
	const row = host.querySelector('[id="faces.enabled"]');
	expect(row?.textContent).toContain('Recognize faces');
	const control = row?.querySelector<HTMLButtonElement>('[role="switch"]');
	expect(control?.getAttribute('aria-checked')).toBe('false');
	control?.click();
	flushSync();
	expect(saved).toEqual([true]);
	// No way off the pane: the switch is here, not a link to another page.
	expect(row?.querySelector('a')).toBeNull();
});

it('answers a link to a row the switch hides by ringing the switch and saying why', async () => {
	draw(false);
	const show = vi.spyOn(toasts, 'show');
	await expect(revealSetting('faces.threshold')).resolves.toBe(true);
	expect(show).toHaveBeenCalledWith(
		hiddenWhile('How sure a match must be', 'Recognize faces', COPY.off)
	);
	await vi.waitFor(() =>
		expect(host.querySelector<HTMLElement>('[id="faces.enabled"]')?.dataset.siftFound).toBe('')
	);
});

it('explains nothing while the switch is on, nor a row it does not hide', async () => {
	draw(true);
	const show = vi.spyOn(toasts, 'show');
	vi.useFakeTimers();
	try {
		const threshold = revealSetting('faces.threshold');
		const other = revealSetting('faces.other');
		await vi.advanceTimersByTimeAsync(20_000);
		await expect(threshold).resolves.toBe(false);
		await expect(other).resolves.toBe(false);
	} finally {
		vi.useRealTimers();
	}
	expect(show).not.toHaveBeenCalledWith(expect.stringContaining('is hidden while'));
});
