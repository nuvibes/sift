// SPDX-License-Identifier: AGPL-3.0-or-later
/* The corner panel's keys: which presses it answers, and which it leaves alone. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { panelKeys } from './mini-keys';
import { taken } from '$lib/player/keys';
import { mini } from '$lib/player/mini.svelte';
import { pressed } from '$lib/shell/shortcuts';
import type { Echo } from '$lib/theater/echoes';

type Panel = Parameters<typeof panelKeys>[0];

let echoes: Echo[];

function panel(over: Partial<Panel> = {}) {
	const player = {
		togglePlayback: vi.fn(),
		isPaused: vi.fn(() => true),
		toggleSound: vi.fn(),
		isMuted: vi.fn(() => true),
		jumpBy: vi.fn()
	};
	const parts = {
		isClip: () => true,
		player: () => player,
		assetId: () => 'f1',
		docked: () => false,
		save: vi.fn(),
		expand: vi.fn(),
		echo: (what: Echo) => echoes.push(what),
		flash: vi.fn(),
		...over
	} as Panel;
	return { player, parts, table: panelKeys(parts) };
}

function key(name: string, init: KeyboardEventInit = {}, on = 'div'): KeyboardEvent {
	const target = document.createElement(on);
	document.body.append(target);
	const event = new KeyboardEvent('keydown', { key: name, bubbles: true, ...init });
	target.dispatchEvent(event);
	return event;
}

beforeEach(() => {
	echoes = [];
	mini.close();
	mini.open({ id: 'f1', mediaType: 'video' }, { width: 1280, height: 800 });
});

afterEach(() => {
	mini.close();
	document.body.innerHTML = '';
});

describe('a clip in the corner', () => {
	it('steps with the arrows, taking the press from any other player', () => {
		const { player, parts, table } = panel();
		const press = key('ArrowLeft');

		expect(pressed(press, table)).toBe(true);
		pressed(key('ArrowRight'), table);

		expect(player.jumpBy.mock.calls).toEqual([[-5], [5]]);
		expect(taken(press)).toBe(true);
		expect(echoes.map((one) => one.detail)).toEqual(['-5s', '+5s']);
		expect(parts.flash).toHaveBeenCalledTimes(2);
	});

	it('plays and pauses with Space, except on a focused button', () => {
		const { player, table } = panel();

		expect(pressed(key(' ', {}, 'button'), table)).toBe(false);
		expect(player.togglePlayback).not.toHaveBeenCalled();
		expect(pressed(key(' '), table)).toBe(true);
		expect(player.togglePlayback).toHaveBeenCalledTimes(1);
		expect(echoes[0].label).toBe('Stopped');
	});

	it('mutes once for a held M', () => {
		const { player, table } = panel();

		pressed(key('m'), table);
		expect(pressed(key('m', { repeat: true }), table)).toBe(true);

		expect(player.toggleSound).toHaveBeenCalledTimes(1);
		expect(echoes.map((one) => one.label)).toEqual(['Muted']);
	});

	it('fills the screen on its way back to full size', () => {
		const { parts, table } = panel();
		pressed(key('f'), table);
		expect(parts.expand).toHaveBeenCalledWith(true);
	});
});

describe('a picture in the corner', () => {
	it('leaves every transport key alone', () => {
		const { parts, player, table } = panel({ isClip: () => false });

		for (const name of [' ', 'ArrowLeft', 'ArrowRight', 'm', 'f', 'a']) {
			const press = key(name);
			expect(pressed(press, table), name).toBe(false);
			expect(taken(press), name).toBe(false);
		}
		expect(player.jumpBy).not.toHaveBeenCalled();
		expect(parts.expand).not.toHaveBeenCalled();
	});
});

describe('Ctrl and S', () => {
	it('saves the file the panel holds, and keeps the browser from saving the page', () => {
		const { parts, table } = panel();
		const press = key('s', { ctrlKey: true, cancelable: true });

		expect(pressed(press, table)).toBe(true);

		expect(parts.save).toHaveBeenCalledWith('f1');
		expect(press.defaultPrevented).toBe(true);
	});

	it('is left alone where the panel holds nothing', () => {
		const { parts, table } = panel({ assetId: () => null });
		expect(pressed(key('s', { ctrlKey: true }), table)).toBe(false);
		expect(parts.save).not.toHaveBeenCalled();
	});
});

describe('one size up, one size down', () => {
	const run = (table: ReturnType<typeof panelKeys>, id: 'player.corner' | 'player.audioOnly') =>
		table[id]!({ key: key('i'), value: null });

	it('goes from the strip to the panel, and from the panel to full size', () => {
		const { parts, table } = panel();
		mini.toBar();

		run(table, 'player.corner');
		expect(mini.bar).toBe(false);
		expect(parts.expand).not.toHaveBeenCalled();

		run(table, 'player.corner');
		expect(parts.expand).toHaveBeenCalledTimes(1);
	});

	it('goes from the panel to the strip and back with the audio key', () => {
		const { table } = panel();

		run(table, 'player.audioOnly');
		expect(mini.bar).toBe(true);
		run(table, 'player.audioOnly');
		expect(mini.bar).toBe(false);
	});

	it('goes straight to full size from the strip docked on a phone', () => {
		const { parts, table } = panel({ docked: () => true });
		mini.toBar();

		run(table, 'player.audioOnly');
		run(table, 'player.corner');

		expect(parts.expand).toHaveBeenCalledTimes(2);
		expect(mini.bar).toBe(true);
	});
});
