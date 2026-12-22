// SPDX-License-Identifier: AGPL-3.0-or-later
/* The player's table of verbs: what a key does, what the phone's command does, and which presses
 * are left for somebody else. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const shuffled = vi.hoisted(() => [] as string[]);

vi.mock('$lib/player/asset-view', () => ({
	toggleShuffle: (id: string) => shuffled.push(id)
}));
vi.mock('$lib/settings-ui/settings', async (importActual) => ({
	...(await importActual<typeof import('$lib/settings-ui/settings')>()),
	saveSettings: vi.fn(async () => ({}))
}));

import { PlayerKeys } from './player-keys';
import { dwell } from '$lib/player/dwell.svelte';
import { loudness } from '$lib/player/loudness.svelte';
import { run } from '$lib/player/run.svelte';
import { commanded, pressed } from '$lib/shell/shortcuts';
import type { Echo } from '$lib/theater/echoes';

type Parts = ConstructorParameters<typeof PlayerKeys>[0];

let echoes: Echo[];
let wakes: number;

function video(over: Partial<HTMLVideoElement> = {}): HTMLVideoElement {
	return {
		paused: false,
		muted: false,
		currentTime: 10,
		play: vi.fn(async () => undefined),
		pause: vi.fn(),
		...over
	} as unknown as HTMLVideoElement;
}

function player(over: Partial<Parts> = {}) {
	const parts = {
		video: () => null,
		frame: () => null,
		watching: () => 'f1',
		loop: () => 'once',
		muted: () => true,
		plan: () => null,
		choosable: () => false,
		savable: () => false,
		canOpen: () => false,
		previous: () => undefined,
		next: () => undefined,
		toggle: vi.fn(),
		seekBy: vi.fn(),
		toggleMute: vi.fn(),
		resetZoom: vi.fn(),
		setLoop: vi.fn(),
		saveLoop: vi.fn(),
		clipTheLast: vi.fn(),
		randomize: vi.fn(),
		pickQuality: vi.fn(),
		markPoint: vi.fn(),
		toMini: vi.fn(),
		audioOffered: () => false,
		echo: (what: Echo) => echoes.push(what),
		pressed: vi.fn(),
		...over
	} as Parts;
	return { parts, keys: new PlayerKeys(parts) };
}

function frame(isFullscreen = false) {
	return {
		isFullscreen,
		wake: () => (wakes += 1),
		toggleFullscreen: vi.fn()
	} as unknown as NonNullable<ReturnType<Parts['frame']>>;
}

/** A key pressed on a page, with whatever is focused as its target. */
function key(name: string, init: KeyboardEventInit = {}, on = 'div'): KeyboardEvent {
	const target = document.createElement(on);
	document.body.append(target);
	const event = new KeyboardEvent('keydown', { key: name, bubbles: true, ...init });
	target.dispatchEvent(event);
	return event;
}

beforeEach(() => {
	vi.useFakeTimers();
	echoes = [];
	wakes = 0;
	shuffled.length = 0;
	run.shuffle = false;
	loudness.level = 50;
});

afterEach(() => {
	vi.clearAllTimers();
	vi.useRealTimers();
	document.body.innerHTML = '';
});

describe('play and pause', () => {
	it('answers Space, and says what the press left', () => {
		const { parts, keys } = player({ video: () => video({ paused: true }) });

		expect(pressed(key(' '), keys.actions)).toBe(true);

		expect(parts.toggle).toHaveBeenCalledTimes(1);
		expect(echoes[0].label).toBe('Stopped');
	});

	it.each(['button', 'a'])('leaves Space to a focused %s, which it presses', (tag) => {
		const { parts, keys } = player({ video: () => video() });

		expect(pressed(key(' ', {}, tag), keys.actions)).toBe(false);
		expect(parts.toggle).not.toHaveBeenCalled();
	});

	it('moves only to the state the phone asked for', () => {
		const playing = video({ paused: false });
		const stopped = video({ paused: true });

		expect(commanded(player({ video: () => playing }).keys.actions, 'player.playPause', 1)).toBe(
			true
		);
		expect(playing.play).not.toHaveBeenCalled();
		expect(playing.pause).not.toHaveBeenCalled();

		commanded(player({ video: () => playing }).keys.actions, 'player.playPause', 0);
		expect(playing.pause).toHaveBeenCalledTimes(1);

		commanded(player({ video: () => stopped }).keys.actions, 'player.playPause', 1);
		expect(stopped.play).toHaveBeenCalledTimes(1);

		expect(commanded(player().keys.actions, 'player.playPause', 1)).toBe(false);
	});
});

describe('the volume, while M is held', () => {
	it('moves ten with up and down, two with the arrows beside them, and does not mute', () => {
		const { parts, keys } = player({ frame: () => frame() });

		pressed(key('m'), keys.actions);
		pressed(key('ArrowUp'), keys.actions);
		expect(loudness.level).toBe(60);
		expect(echoes.at(-1)?.detail).toBe('+10 (60)');
		pressed(key('ArrowDown'), keys.actions);
		pressed(key('ArrowRight'), keys.actions);
		expect(loudness.level).toBe(52);
		pressed(key('ArrowLeft'), keys.actions);
		expect(loudness.level).toBe(50);
		expect(wakes).toBe(4);

		keys.keyup(new KeyboardEvent('keyup', { key: 'm' }));
		expect(parts.toggleMute).not.toHaveBeenCalled();
		expect(parts.seekBy).not.toHaveBeenCalled();
	});

	it('mutes when M is let go with no arrow used, and says so', () => {
		const { parts, keys } = player();

		pressed(key('m'), keys.actions);
		expect(parts.toggleMute).not.toHaveBeenCalled();
		keys.keyup(new KeyboardEvent('keyup', { key: 'm' }));

		expect(parts.toggleMute).toHaveBeenCalledTimes(1);
		expect(echoes[0].label).toBe('Muted');
	});

	it('gives the arrows back once M is let go, however it was let go', () => {
		const { parts, keys } = player();

		pressed(key('m'), keys.actions);
		keys.keyup(new KeyboardEvent('keyup', { key: 'm', ctrlKey: true }));
		expect(parts.toggleMute).not.toHaveBeenCalled();

		pressed(key('ArrowRight'), keys.actions);
		expect(parts.seekBy).toHaveBeenCalledWith(5);
		expect(loudness.level).toBe(50);
	});

	it('keeps an arrow used under a held, repeating M from becoming a mute', () => {
		const { parts, keys } = player();

		pressed(key('m'), keys.actions);
		pressed(key('ArrowUp'), keys.actions);
		pressed(key('m', { repeat: true }), keys.actions);
		keys.keyup(new KeyboardEvent('keyup', { key: 'm' }));

		expect(parts.toggleMute).not.toHaveBeenCalled();
	});

	it('does nothing for another key let go', () => {
		const { parts, keys } = player();
		pressed(key('m'), keys.actions);
		keys.keyup(new KeyboardEvent('keyup', { key: 'x' }));
		expect(parts.toggleMute).not.toHaveBeenCalled();
	});
});

describe('the sound, from the phone', () => {
	it('sets a level, and refuses a command with none', () => {
		const { keys } = player({ frame: () => frame() });

		expect(commanded(keys.actions, 'player.volumeTo', 35)).toBe(true);
		expect(loudness.level).toBe(35);
		expect(wakes).toBe(1);
		expect(commanded(keys.actions, 'player.volumeTo', null)).toBe(false);
		expect(commanded(keys.actions, 'player.louder', null)).toBe(false);
		expect(loudness.level).toBe(35);
	});

	it('mutes only where the sound is not already as asked', () => {
		const { parts, keys } = player({ video: () => video({ muted: true }) });

		expect(commanded(keys.actions, 'player.mute', 1)).toBe(true);
		expect(parts.toggleMute).not.toHaveBeenCalled();
		commanded(keys.actions, 'player.mute', 0);
		expect(parts.toggleMute).toHaveBeenCalledTimes(1);
		expect(commanded(player().keys.actions, 'player.mute', 1)).toBe(false);
	});
});

describe('moving through the file and the list', () => {
	it('steps five seconds with a bare arrow and says it', () => {
		const { parts, keys } = player();

		pressed(key('ArrowLeft'), keys.actions);
		pressed(key('ArrowRight'), keys.actions);

		expect(vi.mocked(parts.seekBy).mock.calls).toEqual([[-5], [5]]);
		expect(echoes.map((one) => one.detail)).toEqual(['-5s', '+5s']);
	});

	it('steps as far as the phone says, with nothing said in the corner', () => {
		const { parts, keys } = player({ video: () => video({ currentTime: 10 }) });

		commanded(keys.actions, 'player.back', 30);
		commanded(keys.actions, 'player.forward', 15);
		commanded(keys.actions, 'player.seekTo', 45);

		expect(vi.mocked(parts.seekBy).mock.calls).toEqual([[-30], [15], [35]]);
		expect(echoes).toEqual([]);
		expect(commanded(keys.actions, 'player.seekTo', null)).toBe(false);
		expect(commanded(player().keys.actions, 'player.seekTo', 45)).toBe(false);
	});

	it('opens the file either side with Ctrl and an arrow, only where there is one', () => {
		const next = vi.fn();
		const { parts, keys } = player({ next: () => next });

		expect(pressed(key('ArrowRight', { ctrlKey: true }), keys.actions)).toBe(true);
		expect(next).toHaveBeenCalledTimes(1);
		expect(pressed(key('ArrowLeft', { ctrlKey: true }), keys.actions)).toBe(false);
		expect(parts.seekBy).not.toHaveBeenCalled();
	});
});

describe('filling the screen', () => {
	it('lets go of the zoom and says what the press asked for', () => {
		const stage = frame(false);
		const { parts, keys } = player({ frame: () => stage });

		expect(pressed(key('f'), keys.actions)).toBe(true);

		expect(parts.resetZoom).toHaveBeenCalled();
		expect(stage.toggleFullscreen).toHaveBeenCalled();
		expect(echoes[0].icon).toBe('fullscreen');
	});

	it('is not answered by a player with no stage', () => {
		expect(pressed(key('f'), player().keys.actions)).toBe(false);
	});
});

describe('repeat and shuffle', () => {
	it('goes to the next answer with R', () => {
		const { parts, keys } = player({ loop: () => 'once' });

		pressed(key('r'), keys.actions);

		expect(parts.setLoop).toHaveBeenCalledWith('loop_all');
		expect(parts.pressed).toHaveBeenCalledWith('repeat');
	});

	it('takes the answer the phone names, and refuses one that is no answer', () => {
		const chosen = vi.spyOn(dwell, 'choose').mockResolvedValue(undefined as never);
		dwell.mode = 'loop_all';
		const { parts, keys } = player();

		expect(commanded(keys.actions, 'player.repeat', 2)).toBe(true);
		expect(chosen).toHaveBeenCalledWith('loop_one');
		expect(commanded(keys.actions, 'player.repeat', 9)).toBe(false);
		expect(parts.setLoop).not.toHaveBeenCalled();
	});

	it('shuffles from the file being watched, once per change', () => {
		const { parts, keys } = player();

		pressed(key('s'), keys.actions);
		expect(shuffled).toEqual(['f1']);
		expect(parts.pressed).toHaveBeenCalledWith('shuffle');

		run.shuffle = true;
		expect(commanded(keys.actions, 'player.shuffle', 1)).toBe(true);
		expect(shuffled).toEqual(['f1']);
		commanded(keys.actions, 'player.shuffle', 0);
		expect(shuffled).toEqual(['f1', 'f1']);
	});
});

describe("the drawer's presses, reached by the phone", () => {
	it('answers false for each one that is dimmed', () => {
		const { parts, keys } = player();

		for (const action of ['player.saveLoop', 'player.random', 'player.audioOnly']) {
			expect(commanded(keys.actions, action, null), action).toBe(false);
		}
		expect(commanded(keys.actions, 'player.clip', 15)).toBe(false);
		expect(commanded(keys.actions, 'player.quality', 0)).toBe(false);
		for (const verb of [parts.saveLoop, parts.randomize, parts.toMini, parts.clipTheLast]) {
			expect(verb).not.toHaveBeenCalled();
		}
	});

	it('runs each one that is not', () => {
		const high = { name: '1080p' };
		const low = { name: '480p' };
		const { parts, keys } = player({
			video: () => video(),
			savable: () => true,
			canOpen: () => true,
			choosable: () => true,
			audioOffered: () => true,
			plan: () => ({ qualities: [high, low] }) as unknown as ReturnType<Parts['plan']>
		});

		expect(commanded(keys.actions, 'player.saveLoop', null)).toBe(true);
		expect(commanded(keys.actions, 'player.random', null)).toBe(true);
		expect(commanded(keys.actions, 'player.clip', 15)).toBe(true);
		expect(commanded(keys.actions, 'player.quality', 1)).toBe(true);
		expect(commanded(keys.actions, 'player.quality', 7)).toBe(false);
		expect(commanded(keys.actions, 'player.audioOnly', null)).toBe(true);
		expect(commanded(keys.actions, 'player.corner', null)).toBe(true);
		expect(commanded(keys.actions, 'player.loop', null)).toBe(true);

		expect(parts.saveLoop).toHaveBeenCalled();
		expect(parts.randomize).toHaveBeenCalled();
		expect(parts.clipTheLast).toHaveBeenCalledWith(15);
		expect(vi.mocked(parts.pickQuality).mock.calls).toEqual([[low]]);
		expect(vi.mocked(parts.toMini).mock.calls).toEqual([[true], []]);
		expect(parts.markPoint).toHaveBeenCalled();
		expect(parts.pressed).toHaveBeenCalledWith('loop');
	});
});
