/*
 * Open in Theater over picked files: the picks go to the wall in the order picked, carried in memory,
 * never in the address; a picture and a locked tile stay out, and the pictures are counted first.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { session, type Viewer } from '$lib/shell/session.svelte';
import type { Actionable } from '$lib/grid/actions.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import Probe from './FileVerbsDoorsProbe.test.svelte';
import { Selection } from './selection.svelte';
import type { Verb } from './verbs';
import { handedFiles } from '$lib/theater/plays';

const handed = vi.fn();
const went = vi.fn();
const said = vi.spyOn(toasts, 'show');
vi.mock('$lib/theater/wall.svelte', () => ({ showing: { hand: (what: unknown) => handed(what) } }));
vi.mock('$app/navigation', () => ({ goto: (to: string) => went(to) }));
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

interface Doors {
	bar: (ids: string[]) => Verb[];
	menu: (ids: string[], subjectId?: string) => Verb[];
}

function doors(): Doors {
	let found: Doors | null = null;
	instance = mount(Probe, {
		target: document.body,
		props: {
			items: FILES,
			selection: new Selection(),
			ondoors: (drawn: Doors) => (found = drawn)
		}
	});
	flushSync();
	if (found === null) throw new Error('the host drew nothing');
	return found;
}

function bar(): (ids: string[]) => Verb[] {
	return doors().bar;
}

beforeEach(() => {
	session.viewer = { role: 'guest', can_save_to_device: false } as Viewer;
	handed.mockClear();
	went.mockClear();
	said.mockClear();
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
});

describe('Open in Theater on the selection bar', () => {
	it('hands the picks to the wall in their order, leaving out a picture and a locked tile', () => {
		const ids = ['f-gif', 'f-photo', 'f-clip', 'f-locked'];
		const theater = bar()(ids).find((verb) => verb.id === 'theater');
		expect(theater?.label).toBe('Open in Theater');
		expect(theater?.note).toBe('1 picture is left out, because Theater plays videos and GIFs only');

		theater?.run?.(ids);

		expect(handed).toHaveBeenCalledWith(handedFiles(['f-gif', 'f-clip']));
		expect(said).toHaveBeenCalledWith(
			'1 picture is left out, because Theater plays videos and GIFs only'
		);
		expect(went, 'the ids went into the address').toHaveBeenCalledWith('/theater');
	});
});

describe("Open in Theater on one file's menu", () => {
	it('hands a guest that one video to the wall', () => {
		const theater = doors()
			.menu(['f-clip'], 'f-clip')
			.find((verb) => verb.id === 'theater');
		expect(theater?.label).toBe('Open in Theater');

		theater?.run?.(['f-clip']);

		expect(handed).toHaveBeenCalledWith(handedFiles(['f-clip']));
		expect(went).toHaveBeenCalledWith('/theater');
	});

	it('is not drawn on a picture or on a locked tile', () => {
		const menu = doors().menu;
		expect(menu(['f-photo'], 'f-photo').map((verb) => verb.id)).not.toContain('theater');
		expect(menu(['f-locked'], 'f-locked').map((verb) => verb.id)).not.toContain('theater');
	});
});
