// SPDX-License-Identifier: AGPL-3.0-or-later
/* Change location past the plan: the check as it runs and is stopped, a folder it refused, files
 * missing at the new place, the change itself, and undoing the last one. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import * as client from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { pieceOf, thing, wordsOf } from '$lib/components/common/toast-pieces';
import { COPY } from '$lib/settings-ui/Library.search';
import ChangeLocation from './ChangeLocation.svelte';
import { POLL_MS } from './change-location.svelte';

const { api, ApiError } = client;
const BASE = '/library/roots/change-location';
const LAST = { root_ids: ['films', 'clips'], from_start: 'D:\\Old', to_start: 'E:\\New' };

const planned = (id: string) => ({
	root_id: id,
	name: id,
	path: `E:\\New\\${id}`,
	new_path: `D:\\Old\\${id}`
});
const result = (id: string, over: object = {}) => ({
	root_id: id,
	state: 'done',
	verdict: 'good',
	said: `${id} is all there`,
	folders_listed: 2,
	files_found: 9,
	...over
});
const FILMS = { id: 'films', name: 'Films' };
const CLIPS = { id: 'clips', name: 'Clips' };
/* The library's own store, which knows each folder's name and the way to it. */
const library = {
	roots: [FILMS, CLIPS],
	named: (id: string, name: string) => thing('folder', `f-${id}`, name)
} as never;
const checked = (state: string, ...folders: object[]) => ({ id: 'c1', state, folders });

let drawn: Record<string, unknown> | undefined;
let check: object;
let props: {
	open: boolean;
	from: string;
	library?: never;
	onchanged: ReturnType<typeof vi.fn<() => void>>;
};

beforeEach(() => {
	vi.useFakeTimers();
	show.mockReset();
	check = checked('done', result('films'), result('clips'));
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === `${BASE}/last` ? LAST : check) as never);
	vi.spyOn(api, 'post').mockImplementation((async (path: string) =>
		path === `${BASE}/plan` ? { folders: [planned('films'), planned('clips')] } : check) as never);
	vi.spyOn(api, 'del').mockResolvedValue(undefined as never);
	vi.stubGlobal('fetch', vi.fn());
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

async function settle(ms = 0): Promise<void> {
	flushSync();
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

const text = () => words(document.body);
const button = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);
async function press(label: string): Promise<void> {
	const found = button(label);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	await settle();
}

/* The last change is undone, which names both places without pointing at either. */
async function planTheUndo(): Promise<void> {
	props = reactiveProps({ open: true, from: 'E:\\New', library, onchanged: vi.fn<() => void>() });
	drawn = mount(ChangeLocation, { target: document.body, props });
	await settle();
	await press(COPY.undo);
}

const box = (name: string) =>
	document.querySelector<HTMLButtonElement>(`[role="checkbox"][aria-label="${name}"]`)!;

describe('undoing the last change', () => {
	it('says what it was, and plans the same folders back', async () => {
		await planTheUndo();
		expect(api.post).toHaveBeenCalledWith(`${BASE}/plan`, {
			body: { old_start: 'E:\\New', new_start: 'D:\\Old' }
		});
		expect(document.querySelectorAll('.relocate-folder')).toHaveLength(2);
		expect(box('films').getAttribute('aria-checked')).toBe('true');
	});
});

describe('the last change', () => {
	const opened = async (ids: string[]) => {
		vi.mocked(api.get).mockResolvedValue({ ...LAST, root_ids: ids } as never);
		drawn = mount(ChangeLocation, {
			target: document.body,
			props: { open: true, from: 'E:\\New', library }
		});
		await settle();
		return document.querySelector<HTMLElement>('.last .line')!;
	};

	it('names its folder and links it', async () => {
		const line = await opened(['films']);
		expect(words(line)).toBe('The location of Films last changed from D:\\Old to E:\\New.');
		expect(line.querySelector('a')?.getAttribute('href')).toContain('f-films');
	});

	it('says of a folder removed since that it was removed, linked nowhere', async () => {
		const line = await opened(['films', 'gone']);
		expect(words(line)).toContain('The location of Films and a library folder you removed last');
		expect(line.querySelectorAll('a')).toHaveLength(1);
	});
});

describe('the check', () => {
	it('names the file that is missing, and opens a list of several', async () => {
		await planTheUndo();
		const file = (n: number) => ({ kind: 'asset', id: `a${n}`, name: `f${n}.mp4` });
		check = checked(
			'done',
			result('films', {
				verdict: 'some_missing',
				said: 'f1.mp4 is not there.',
				said_pieces: [pieceOf(thing('asset', 'a1', 'f1.mp4')), pieceOf(' is not there.')]
			}),
			result('clips', {
				verdict: 'some_missing',
				said: '2 files are not there.',
				which: [{ kind: 'failed', words: '2 files missing', entries: [file(2), file(3)] }]
			})
		);
		await press(COPY.check);
		const [films, clips] = [...document.querySelectorAll('.relocate-folder .said')];
		expect(words(films.querySelector('a')!)).toBe('f1.mp4');
		expect(words(clips.querySelector('summary')!)).toBe('Show which');
		expect([...clips.querySelectorAll('li')].map((one) => words(one))).toEqual([
			'f2.mp4',
			'f3.mp4'
		]);
	});

	it('is of the folders ticked, says how far it is, and can be stopped', async () => {
		await planTheUndo();
		box('clips').click();
		check = checked('running', result('films', { state: 'listing', verdict: null }));
		await press(COPY.check);
		expect(api.post).toHaveBeenLastCalledWith(`${BASE}/check`, {
			body: { old_start: 'E:\\New', new_start: 'D:\\Old', root_ids: ['films'] }
		});
		expect(text()).toContain(COPY.listed(2, 9));
		check = checked('running', result('films', { state: 'opening', verdict: null }));
		await settle(POLL_MS);
		expect(text()).toContain(COPY.opening);

		check = checked('canceled');
		await press(COPY.cancel);
		expect(api.del).toHaveBeenCalledWith(`${BASE}/check/c1`);
		expect(button(COPY.check)).toBeDefined();
		expect(button(COPY.change)?.disabled).toBe(true);
	});

	it('leaves out a folder it refused, with the reason, so the rest can change', async () => {
		await planTheUndo();
		check = checked(
			'done',
			result('films'),
			result('clips', { verdict: 'refused', said: 'It is empty' })
		);
		await press(COPY.check);
		expect(text()).toContain('It is empty');
		expect(box('clips').getAttribute('aria-checked')).toBe('false');
		expect(box('clips').disabled).toBe(true);
		expect(button(COPY.change)?.disabled).toBe(false);
	});

	it('waits for a yes where files are missing', async () => {
		await planTheUndo();
		check = checked('done', result('films', { verdict: 'some_missing' }), result('clips'));
		await press(COPY.check);
		expect(button(COPY.change)?.disabled).toBe(true);
		box(COPY.goOn).click();
		await settle();
		expect(button(COPY.change)?.disabled).toBe(false);
	});

	it('says why it could not start', async () => {
		await planTheUndo();
		vi.mocked(api.post).mockRejectedValue(new ApiError(409, 'busy', 'A scan is running'));
		await press(COPY.check);
		expect(text()).toContain('A scan is running');
	});
});

describe('the change', () => {
	const answer = (body: object, status = 200) =>
		vi.mocked(fetch).mockResolvedValue(
			new Response(JSON.stringify(body), {
				status,
				headers: { 'content-type': 'application/json' }
			})
		);

	it('is made for the folders checked, shuts the sheet, and says what the server said', async () => {
		await planTheUndo();
		await press(COPY.check);
		answer({ moved: [FILMS, CLIPS], notes: ['Sift is scanning them now.'] });
		await press(COPY.change);
		await vi.waitFor(() => expect(show).toHaveBeenCalled());
		const sent = vi.mocked(fetch).mock.calls[0][1];
		expect(JSON.parse(String(sent?.body))).toEqual({
			check_id: 'c1',
			root_ids: ['films', 'clips'],
			go_on: false
		});
		expect(wordsOf(show.mock.calls[0][0])).toBe(
			'Sift is scanning Films and Clips at their new locations. Sift is scanning them now.'
		);
		expect(show.mock.calls[0][0]).toContainEqual({ text: 'Films', kind: 'folder', id: 'f-films' });
		expect(props.open).toBe(false);
		expect(props.onchanged).toHaveBeenCalledTimes(1);
	});

	it('refused says why, and leaves the sheet as it was', async () => {
		await planTheUndo();
		await press(COPY.check);
		answer({ detail: 'A folder moved since the check' }, 409);
		await press(COPY.change);
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="alert"]')).not.toBeNull();
		});
		expect(props.open).toBe(true);
		expect(props.onchanged).not.toHaveBeenCalled();
		expect(show).not.toHaveBeenCalled();
	});
});

it('says when no library folder is in that place', async () => {
	vi.mocked(api.post).mockResolvedValue({ folders: [] } as never);
	await planTheUndo();
	expect(text()).toContain(COPY.none);
	expect(button(COPY.check)).toBeUndefined();
});
