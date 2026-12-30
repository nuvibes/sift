// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the bar's own controls do when pressed: the sidebar, Hidden, a screen's panel and the size
   of the tiles. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Component } from 'svelte';

vi.mock('$lib/shell/session.svelte', () => ({
	session: {
		isAdmin: true,
		isSignedIn: true,
		viewer: { id: 'u1', username: 'wrenfield', role: 'admin' }
	}
}));

import { gridAutoplay } from '$lib/grid/autoplay.svelte';
import { gridSize } from '$lib/grid/grid.svelte';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
import { noServerAt } from '../../../test-setup';
import { rail } from './rail-state.svelte';
import { screenBar } from './screen-bar.svelte';
import TopBar, { nearestStep } from './TopBar.svelte';

/* Read on the way past, and not what these are about. */
noServerAt('/api/semantic/available', '/api/messages/unread');

type ScreenTools = Parameters<typeof screenBar.publish>[1];

const screen = Symbol('screen');
let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function draw(tools: ScreenTools = {}): void {
	screenBar.publish(screen, tools);
	drawn = mount(TopBar, { target: host }) as Record<string, unknown>;
	flushSync();
}

const named = (label: string) =>
	host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);

function press(label: string): void {
	const found = named(label);
	if (!found) throw new Error(`nothing on the bar is called ${label}`);
	found.click();
	flushSync();
}

async function hint(over: Element): Promise<string> {
	over.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	return vi.waitFor(() => {
		flushSync();
		const bubble = document.querySelector('[role="tooltip"]');
		if (!bubble) throw new Error('nothing is said yet');
		return bubble.textContent?.replace(/\s+/g, ' ').trim() ?? '';
	});
}

beforeEach(() => {
	vault.loaded = true;
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	screenBar.release(screen);
	vault.loaded = false;
	vault.unlocked = false;
	gridSize.step = null;
	gridAutoplay.mode = 'hover';
	document.body.innerHTML = '';
	localStorage.clear();
	vi.restoreAllMocks();
});

it('folds the sidebar and opens it again, saying which the press does', () => {
	draw();
	expect(named('Collapse the sidebar')?.getAttribute('aria-expanded')).toBe('true');
	press('Collapse the sidebar');
	expect(rail.collapsed).toBe(true);
	expect(named('Expand the sidebar')?.getAttribute('aria-expanded')).toBe('false');
	press('Expand the sidebar');
	expect(rail.collapsed).toBe(false);
});

describe('Hidden', () => {
	it('is asked for with the PIN while it is locked', () => {
		const ask = vi.spyOn(vaultPrompt, 'ask').mockImplementation(() => undefined);
		const lock = vi.spyOn(vault, 'lock').mockResolvedValue(true);
		draw();
		press('Unlock Hidden');
		expect(ask).toHaveBeenCalledTimes(1);
		expect(lock).not.toHaveBeenCalled();
	});

	it('is locked at once while it is open, with nothing asked', () => {
		const ask = vi.spyOn(vaultPrompt, 'ask').mockImplementation(() => undefined);
		const lock = vi.spyOn(vault, 'lock').mockResolvedValue(true);
		vault.unlocked = true;
		draw();
		press('Lock Hidden');
		expect(lock).toHaveBeenCalledTimes(1);
		expect(ask).not.toHaveBeenCalled();
	});
});

it("opens and shuts a screen's own panel from the bar, and only one put at the top", () => {
	const content = (() => undefined) as unknown as Component<Record<string, never>>;
	draw({
		panels: [
			{ id: 'keys', icon: 'settings', label: 'Shortcuts', content, atTheTop: true },
			{ id: 'marks', icon: 'shoppingmode', label: 'Markers', content }
		]
	});
	expect(named('Markers')).toBeNull();
	expect(named('Shortcuts')?.getAttribute('aria-expanded')).toBe('false');
	press('Shortcuts');
	expect(screenBar.open).toBe('keys');
	expect(named('Shortcuts')?.getAttribute('aria-expanded')).toBe('true');
	press('Shortcuts');
	expect(screenBar.open).toBeNull();
});

describe('the size of the tiles', () => {
	const slider = () => host.querySelector<HTMLInputElement>('input[type="range"]')!;

	it('is the notch dragged to, said out of how many there are', () => {
		draw({ resizable: true });
		expect(slider().getAttribute('aria-valuetext')).toBe('3 of 4');
		slider().value = '0';
		slider().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		expect(gridSize.step).toBe(120);
		expect(slider().getAttribute('aria-valuetext')).toBe('1 of 4');
	});

	it('gives its room to the search box where the bar is shortest and nothing is resized', () => {
		screenBar.tight = true;
		draw({});
		expect(slider()).toBeNull();
		screenBar.tight = false;
		flushSync();
		expect(slider().disabled).toBe(true);
	});

	it('stays on the shortest bar where there are tiles to resize', () => {
		screenBar.tight = true;
		draw({ resizable: true });
		expect(slider().disabled).toBe(false);
	});

	it('sits in the middle for a size no notch stands for', () => {
		expect(nearestStep(440)).toBe(3);
		expect(nearestStep(null)).toBe(2);
		expect(nearestStep(300 as never)).toBe(2);
	});
});

describe('the preview control, pointed at', () => {
	it('says how many are playing now where the grid answers it', async () => {
		gridAutoplay.mode = 'visible';
		draw({ playable: true });
		expect(await hint(named('Preview on hover')!)).toContain(
			'Preview on hover. No previews are playing now.'
		);
	});

	it("says only the screen's own words where the screen answers it", async () => {
		const onPlay = vi.fn();
		draw({ playable: true, playing: true, playLabel: 'Pause every player', onPlay });
		expect(await hint(named('Pause every player')!)).toBe('Pause every player');
		press('Pause every player');
		expect(onPlay).toHaveBeenCalledTimes(1);
		expect(gridAutoplay.mode).toBe('hover');
	});
});
