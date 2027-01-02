import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type ComponentProps } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { fields, type FieldDescription } from '$lib/entity/records.svelte';
import type { HistoryEvent } from './common/history';
import { FileHistory } from './file-history.svelte';
import FileRecordPanel from './FileRecordPanel.svelte';

const mocks = vi.hoisted(() => ({
	admin: true,
	get: vi.fn(),
	post: vi.fn(),
	show: vi.fn(),
	decided: vi.fn()
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));
vi.mock('$lib/shell/session.svelte', () => ({
	session: {
		get isAdmin() {
			return mocks.admin;
		}
	}
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/organize/organize.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/organize/organize.svelte')>()),
	decided: mocks.decided
}));

type Panel = ComponentProps<typeof FileRecordPanel>;

const MUSIC: FieldDescription = {
	key: 'music',
	subject: 'asset',
	label: 'Music',
	kind: 'text',
	shown: 'record',
	group: 'record',
	editable: true,
	links_to: null,
	help: null,
	imported: false,
	suggests: null,
	entry: null,
	ordered: false
};

function event(over: Partial<HistoryEvent> = {}): HistoryEvent {
	return {
		at: 1_757_000_000,
		actor: 'you',
		actor_name: 'Bryn Calloway',
		kind: 'moved',
		pieces: [],
		what: 'You moved this file',
		means: 'Moved by you',
		undo: null,
		reversed: false,
		detail: [],
		via: null,
		how: null,
		receipt: null,
		since: null,
		away: null,
		more: '',
		more_pieces: [],
		press: null,
		files: null,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
let copied: string[];
const onreload = vi.fn();

beforeEach(() => {
	mocks.admin = true;
	mocks.get.mockResolvedValue({ disagreements: [] });
	mocks.post.mockResolvedValue({});
	onreload.mockResolvedValue(undefined);
	vi.spyOn(fields, 'of').mockReturnValue([MUSIC]);
	copied = [];
	vi.stubGlobal('navigator', {
		clipboard: {
			writeText: async (text: string) => {
				copied.push(text);
			}
		}
	});
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	localStorage.clear();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw(tab: string, file: Partial<Panel['file']> = {}, events: HistoryEvent[] = []) {
	const thread = new FileHistory();
	thread.events = events;
	thread.total = events.length;
	host = document.body.appendChild(document.createElement('div'));
	const props = reactiveProps<Panel>({
		file: { filename: 'quillmoss.mp4', media_type: 'video', ...file } as Panel['file'],
		shownId: 'a1',
		onlySite: null,
		tab,
		editing: false,
		adding: null,
		formId: 'record',
		values: { music: 'the tide song' },
		thread,
		current: () => 'a1',
		onchoose: () => {},
		onedit: () => {},
		onclose: () => {},
		onsave: async () => {},
		onreload
	});
	drawn = mount(FileRecordPanel, { target: host, props }) as Record<string, unknown>;
	await settle();
	return thread;
}

const buttons = (label: string) =>
	[...host.querySelectorAll<HTMLButtonElement>('button')].filter((one) => words(one) === label);

async function press(label: string) {
	const found = buttons(label);
	expect(found).toHaveLength(1);
	found[0].click();
	await settle();
}

describe('where the file is', () => {
	it('is written out whole at the top of About, and copies itself when pressed', async () => {
		await draw('about', { where: 'D:/library/quillmoss.mp4' });

		expect(words(host.querySelector('.location')!)).toContain('Location');
		await press('D:/library/quillmoss.mp4');

		expect(copied).toEqual(['D:/library/quillmoss.mp4']);
		expect(mocks.show).not.toHaveBeenCalled();
	});

	it('is not drawn for somebody who is not told it', async () => {
		await draw('about', { where: null });

		expect(words(host)).toContain('the tide song');
		expect(words(host)).not.toContain('Location');
	});
});

describe('a file with nothing under Media', () => {
	afterEach(() => (fields.loaded = false));

	it.each([
		[false, false],
		[true, true]
	])('is not processed yet only once its fields are known (%s)', async (known, said) => {
		fields.loaded = known;
		await draw('media');

		expect(words(host).includes("hasn't processed this file yet")).toBe(said);
	});
});

describe('a song name another file shared', () => {
	const shared = { music_source: 'shared', music_from: null };

	it('is taken back through its own undo, and the file is read again after', async () => {
		await draw('about', { ...shared, music_undo: { id: 'm/1', kind: 'move' } });
		mocks.post.mockImplementation(async () => {
			expect(onreload).not.toHaveBeenCalled();
			return {};
		});

		await press('Undo');

		expect(mocks.post.mock.calls).toEqual([['/moves/m%2F1/undo', {}]]);
		expect(wordsOf(mocks.show.mock.calls[0][0])).toBe('Undone: Shared with another file');
		expect(onreload).toHaveBeenCalledTimes(1);
	});

	it('says it could not be taken back, and reads nothing again', async () => {
		mocks.post.mockRejectedValue(new Error('no'));
		await draw('about', { ...shared, music_undo: { id: 'm1', kind: 'move' } });

		await press('Undo');

		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't undo the change", { tone: 'error', failure: expect.anything() }]
		]);
		expect(onreload).not.toHaveBeenCalled();
	});

	it('offers no undo where the server gives none', async () => {
		await draw('about', { ...shared, music_undo: null });

		expect(words(host)).toContain('Shared with another file');
		expect(buttons('Undo')).toHaveLength(0);
	});
});

describe('the history of the file', () => {
	it('undoes the act whose row was pressed, then reads the file again', async () => {
		await draw('history', {}, [
			event({ undo: { id: 'move-1', kind: 'move' } }),
			event({ at: 1_757_000_100 })
		]);

		await press('Undo');

		expect(mocks.post.mock.calls).toEqual([['/moves/move-1/undo', {}]]);
		expect(wordsOf(mocks.show.mock.calls[0][0])).toBe('Undone: You moved this file');
		expect(onreload).toHaveBeenCalledTimes(1);
	});
});

describe('a stash-box that disagrees', () => {
	const row = {
		subject: 'asset',
		local_id: 'a1',
		name: 'quillmoss.mp4',
		box_id: 'b1',
		box_name: 'StashDB',
		key: 'music',
		mine: 'the tide song',
		theirs: 'the other song',
		mine_said: null,
		theirs_said: null
	};

	beforeEach(() => {
		mocks.get.mockImplementation(async (path: string) => {
			expect(path).toBe('/stash-boxes/disagreements/asset/a1');
			return { disagreements: mocks.post.mock.calls.length > 0 ? [] : [row] };
		});
	});

	it('has its answer taken from History, and the file is read again for it', async () => {
		mocks.post.mockResolvedValue({ fields: 1, said: 'done', decision_id: 'd1' });
		await draw('history');
		expect(words(host)).toContain('One field StashDB disagrees with');

		await press('Use theirs');

		expect(mocks.post.mock.calls).toEqual([
			[
				'/stash-boxes/disagreements/settle',
				{
					body: { subject: 'asset', local_id: 'a1', box_id: 'b1', key: 'music', take_theirs: true }
				}
			]
		]);
		expect(onreload).toHaveBeenCalledTimes(1);
		expect(words(host)).not.toContain('disagrees');
	});

	it('leaves the file as it was read when the value here is kept', async () => {
		mocks.post.mockResolvedValue({ fields: 0, said: 'kept', decision_id: 'd1' });
		await draw('history');

		await press('Keep yours');

		expect(mocks.post).toHaveBeenCalledTimes(1);
		expect(onreload).not.toHaveBeenCalled();
	});

	it('is not asked about for somebody who could not answer it', async () => {
		mocks.admin = false;

		await draw('history');

		expect(mocks.get).not.toHaveBeenCalled();
		expect(buttons('Use theirs')).toHaveLength(0);
	});
});

describe('the record in the Info sheet on a phone', () => {
	const scrollers = () => host.querySelectorAll('[data-scroll-area-viewport]');

	it('has no box of its own that scrolls, on any of its panes', async () => {
		phoneWidth.yes = true;
		await draw('history', { where: 'D:/library/quillmoss.mp4' }, [event()]);
		expect(scrollers()).toHaveLength(0);
		expect(host.querySelector('.pane.bounded')).toBeNull();
		expect(words(host)).toContain('You moved this file');
		expect(words(host)).toContain('Location');
	});

	it('keeps each pane its own scroll on a wide window', async () => {
		await draw('about');
		expect(scrollers()).toHaveLength(3);
		expect(host.querySelector('.pane.bounded')).not.toBeNull();
	});
});
