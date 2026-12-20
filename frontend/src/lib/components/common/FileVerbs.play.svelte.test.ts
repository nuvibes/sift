/*
 * Play over picked files: the selection bar's press opens the first in the player with the picks
 * as its list, in the order handed, each marked whether it runs, a locked tile left out.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { session, type Viewer } from '$lib/shell/session.svelte';
import type { Actionable } from '$lib/grid/actions.svelte';
import Probe from './FileVerbsDoorsProbe.test.svelte';
import { Selection } from './selection.svelte';
import type { Verb } from './verbs';

const opened = vi.fn();
vi.mock('$lib/player/asset-view', () => ({
	openAsset: (...args: unknown[]) => opened(...args)
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({})),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {
		status = 0;
		detail: string | null = null;
	},
	setCsrfToken: vi.fn()
}));

function file(id: string, media_type: string, concealed = false): Actionable {
	return { id, media_type, favorite: false, rating: null, concealed, original_filename: id };
}

const FILES = [
	file('f-clip', 'video'),
	file('f-photo', 'image'),
	file('f-locked', 'video', true),
	file('f-gif', 'gif')
];

let instance: ReturnType<typeof mount> | null = null;

function bar(selection = new Selection()): (ids: string[]) => Verb[] {
	let handed: ((ids: string[]) => Verb[]) | null = null;
	instance = mount(Probe, {
		target: document.body,
		props: {
			items: FILES,
			selection,
			ondoors: (doors: { bar: (ids: string[]) => Verb[] }) => (handed = doors.bar)
		}
	});
	flushSync();
	if (handed === null) throw new Error('the host drew nothing');
	return handed;
}

beforeEach(() => {
	session.viewer = { role: 'guest', can_save_to_device: false } as Viewer;
	opened.mockClear();
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
});

describe('Play on the selection bar', () => {
	it('opens the first pick with every pick as the list, in order, a still marked as one', () => {
		const ids = ['f-photo', 'f-clip', 'f-locked', 'f-gif'];
		const play = bar()(ids).find((verb) => verb.id === 'play');
		expect(play?.label).toBe('Play');
		play?.run?.(ids);
		expect(opened).toHaveBeenCalledWith('f-photo', [
			{ id: 'f-photo', runs: false },
			{ id: 'f-clip', runs: true },
			{ id: 'f-gif', runs: true }
		]);
	});

	it('lets the selection go, as every other verb on the bar does', () => {
		const selection = new Selection();
		selection.toggle('f-clip');
		selection.toggle('f-gif');
		const play = bar(selection)(['f-clip', 'f-gif']).find((verb) => verb.id === 'play');
		play?.run?.(['f-clip', 'f-gif']);
		expect(opened).toHaveBeenCalled();
		expect(selection.isEmpty, 'the bar stayed up over the player').toBe(true);
	});

	it('opens nothing when every pick is a locked tile', () => {
		const play = bar()(['f-clip', 'f-gif']).find((verb) => verb.id === 'play');
		play?.run?.(['f-locked']);
		expect(opened).not.toHaveBeenCalled();
	});
});
