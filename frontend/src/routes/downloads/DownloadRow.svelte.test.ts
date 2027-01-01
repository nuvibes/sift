import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { exactly } from '$lib/shell/when';
import codepoints from '$lib/generated/icon-codepoints.json';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { noServerAt } from '../../test-setup';

import DownloadRow from './DownloadRowProbe.test.svelte';
import { downloadColumns } from './DownloadRow.svelte';
import rowSource from './DownloadRow.svelte?raw';
import type { DownloadItem } from './queue.svelte';

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

function takeDown() {
	if (instance) unmount(instance);
	instance = null;
	host?.remove();
	document.body.innerHTML = '';
}

afterEach(takeDown);

function item(status: string, known: Partial<DownloadItem> = {}): DownloadItem {
	return {
		position: null,
		job_id: null,
		sentence: null,
		waiting: null,
		username: null,
		asset_id: null,
		created_at: 0,
		creator_scope: null,
		dest_folder_id: null,
		folder: null,
		error: null,
		error_code: null,
		error_tier: null,
		filename: 'clip.mp4',
		files_offered: null,
		files_left_out: null,
		left_out_name: null,
		reads_refused: null,
		finished_at: null,
		id: 'one',
		person_id: null,
		site: null,
		site_id: null,
		progress: null,
		remembered_filename: null,
		shown_url: 'example.test/clip',
		site_key: null,
		site_name: null,
		size_bytes: null,
		status,
		url: 'https://example.test/clip',
		via: null,
		via_address: null,
		...known
	};
}

function progress(known: Partial<NonNullable<DownloadItem['progress']>> = {}) {
	return {
		bytes_per_second: null,
		done_bytes: 0,
		done_files: 0,
		seconds_left: null,
		total_bytes: null,
		total_files: null,
		total_is_estimated: false,
		...known
	};
}

const HANDLERS = {
	oncookies: vi.fn(),
	oncancel: vi.fn(),
	onpause: vi.fn(),
	onresume: vi.fn(),
	onretry: vi.fn(),
	onfirst: vi.fn(),
	onanyway: vi.fn(),
	onremove: vi.fn(),
	onopen: vi.fn(),
	onexpand: vi.fn(),
	onselect: vi.fn()
};

function render(one: DownloadItem, more: Record<string, unknown> = {}) {
	takeDown();
	host = document.createElement('div');
	document.body.append(host);
	instance = mount(DownloadRow, {
		target: host,
		props: { item: one, now: 600, ...HANDLERS, ...more }
	});
	flushSync();
}

function glyphs(): string[] {
	const actions = host.querySelector('.controls');
	return [...(actions?.querySelectorAll('button[aria-label]') ?? [])]
		.map((button) => button.getAttribute('aria-label') ?? '')
		.filter((name) => !name.startsWith('More for'));
}

function fix(): string | null {
	const button = host.querySelector('.fix button');
	return button ? words(button) : null;
}

async function menu(): Promise<string[]> {
	const more = host.querySelector('button.more') as HTMLButtonElement | null;
	more?.click();
	let rows: string[] = [];
	await vi.waitFor(() => {
		rows = [...document.querySelectorAll('[role="menuitem"]')].map((row) =>
			(row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim()
		);
		expect(rows.length).toBeGreaterThan(0);
	});
	return rows;
}

function word(status: string): string {
	render(item(status));
	return words(host.querySelector('.badge'));
}

describe('the states the row says for itself, because it knows more than the state does', () => {
	it.each([
		['blocked', 'Waiting for cookies'],
		['skipped', 'Skipped'],
		['duplicate', 'Already in library']
	])('%s reads "%s"', (status, said) => {
		expect(word(status)).toBe(said);
	});

	it('says nothing about a login anywhere on the row', () => {
		render(item('blocked', { site: 'example.test' }));
		expect(host.textContent?.toLowerCase()).not.toContain('login');
		expect(host.textContent).toContain('Add cookies');
	});
});

describe('the states whose word comes from Badge, so both screens say one thing', () => {
	it.each([
		['queued', 'Queued'],
		['running', 'In progress'],
		['paused', 'Paused'],
		['done', 'Done'],
		['canceled', 'Canceled'],
		['failed', 'Failed'],
		['quarantined', 'Quarantined']
	])('%s reads "%s"', (status, said) => {
		expect(word(status)).toBe(said);
	});
});

describe('a status this build has never heard of', () => {
	it('is drawn as queued rather than as nothing', () => {
		expect(word('some_status_from_a_later_build')).toBe('Queued');
	});
});

describe('the three marks this screen knows better than the state does', () => {
	function markOf(status: string): string | undefined {
		render(item(status));
		return host.querySelector('.badge .icon')?.textContent ?? undefined;
	}

	function glyph(name: keyof typeof codepoints): string {
		return String.fromCodePoint(parseInt(codepoints[name], 16));
	}

	it.each([
		['blocked', 'chronic'],
		['skipped', 'skip_next'],
		['duplicate', 'toll']
	] as const)('%s draws %s', (status, name) => {
		expect(markOf(status)).toBe(glyph(name));
	});

	it('leaves the rest to Badge rather than restating them', () => {
		expect(markOf('paused')).toBe(glyph('pause'));
		expect(markOf('canceled')).toBe(glyph('stop_circle'));
		expect(markOf('failed')).toBe(glyph('cancel'));
	});
});

describe('how much has come', () => {
	const running = (known: Record<string, unknown>) => {
		render(item('running', { progress: progress(known) }));
		return words(host.querySelector('.size'));
	};

	it('is said to a tenth beside its total, and as every size is where the total is a guess', () => {
		expect(running({ done_bytes: 23_400_000, total_bytes: 240_000_000 })).toBe(
			'23.4 MB of 240.0 MB'
		);
		expect(
			running({ done_bytes: 23_400_000, total_bytes: 240_300_000, total_is_estimated: true })
		).toBe('23 MB of about 240 MB');
		expect(running({ done_bytes: 23_400_000, total_bytes: null })).toBe('23 MB');
	});
});

noServerAt('/api/downloads/one/files');

describe('an album that landed without some of its files', () => {
	it('says how many landed of how many, and how many were left out', () => {
		render(item('done', { asset_id: 'a1', files_offered: 219, files_left_out: 1 }));
		expect(words(host.querySelector('.left-out'))).toBe('218 of 219 files, 1 left out');
	});

	const showWhich = () =>
		[...host.querySelectorAll('button')].find((one) => words(one) === 'Show which');

	it('names the one, and counts several with a press that opens which', () => {
		const onexpand = vi.fn();
		const lost = { asset_id: 'a1', files_offered: 219, left_out_name: 'clip.mp4' };
		render(item('done', { ...lost, files_left_out: 1 }), { onexpand });
		expect(words(host.querySelector('.left-out'))).toBe('218 of 219 files, clip.mp4 left out');
		expect(showWhich()).toBeUndefined();
		render(item('done', { ...lost, files_left_out: 4 }), { onexpand });
		expect(words(host.querySelector('.left-out'))).toBe('215 of 219 files, 4 left out');
		showWhich()?.click();
		expect(onexpand).toHaveBeenCalledExactlyOnceWith('one');
	});

	it('offers no list where the row kept only the count, or the list is open', () => {
		const four = { asset_id: 'a1', files_offered: 219, files_left_out: 4 };
		render(item('done', four), { onexpand: vi.fn() });
		expect(showWhich()).toBeUndefined();
		render(item('done', { ...four, left_out_name: 'clip.mp4' }), {
			onexpand: vi.fn(),
			expanded: true
		});
		expect(showWhich()).toBeUndefined();
	});

	it('says nothing of the kind for a row that lost none, or one still going', () => {
		render(item('done', { asset_id: 'a1', files_offered: null, files_left_out: null }));
		expect(host.querySelector('.left-out')).toBeNull();
		render(item('running', { files_offered: 219, files_left_out: 1 }));
		expect(host.querySelector('.left-out')).toBeNull();
	});
});

describe('a read after the file landed that its tunnel refused', () => {
	const drawn = () => host.innerHTML.replace(/bits-\w+/g, 'bits-n');
	const said =
		"Sift didn't read who posted the file. The tunnel Sweden is turned off, so nothing was sent. Turn the tunnel on in Settings > Sites and Tunnels, or choose another connection.";

	it('is said in one quiet line under a row that stays done', () => {
		render(item('done', { asset_id: 'a1', reads_refused: said }));
		expect(words(host.querySelector('.refused'))).toBe(said);
		expect(host.querySelector('.why')).toBeNull();
	});

	it('leaves a row whose reads all went through exactly as it was', () => {
		const earlier = Object.entries(item('done', { asset_id: 'a1' }));
		render(Object.fromEntries(earlier.filter(([key]) => key !== 'reads_refused')) as DownloadItem);
		const before = drawn();
		render(item('done', { asset_id: 'a1', reads_refused: null }));
		expect(drawn()).toBe(before);
		expect(host.querySelector('.refused')).toBeNull();
		render(item('running', { reads_refused: said }));
		expect(host.querySelector('.refused')).toBeNull();
	});
});

describe('a download held for room on a full disk', () => {
	const said =
		'The disk is nearly full, so Sift is moving finished files to another folder. This download continues after that.';

	it('says why in one quiet line under a row still to run', () => {
		render(item('queued', { waiting: said }));
		expect(words(host.querySelector('.held-why'))).toBe(said);
		render(item('running', { waiting: said }));
		expect(words(host.querySelector('.held-why'))).toBe(said);
	});

	it('is not said on a row that has ended', () => {
		render(item('done', { asset_id: 'a1', waiting: said }));
		expect(host.querySelector('.held-why')).toBeNull();
	});
});

describe('the name comes first, and it is cut in the middle', () => {
	it('leads with the filename rather than with the Site', () => {
		render(item('done', { site: 'example.test', asset_id: 'a1' }));
		expect(words(host.querySelector('.named'))).toBe('clip.mp4');
	});

	it('keeps the extension on a name too long for the row', () => {
		render(item('running', { filename: `${'a'.repeat(90)}.mp4` }));
		const drawn = words(host.querySelector('.named'));
		expect(drawn.endsWith('.mp4')).toBe(true);
		expect(drawn).toContain('\u2026');
		expect(drawn.length).toBeLessThan(50);
	});

	it('counts the files when a gallery has not produced one name yet', () => {
		render(
			item('running', {
				filename: null,
				progress: progress({ done_files: 3, total_files: 12 })
			})
		);
		expect(words(host.querySelector('.named'))).toBe('12 files');
	});

	it('falls back to the address when there is neither', () => {
		render(item('queued', { filename: null }));
		expect(words(host.querySelector('.named'))).toBe('example.test/clip');
	});
});

describe('every state draws the verbs that state has', () => {
	it.each([
		['queued', {}, null, ['Pause', 'Cancel']],
		['running', {}, null, ['Pause', 'Cancel']],
		['paused', {}, 'Resume', ['Cancel', 'Copy link']],
		['blocked', { site: 'example.test' }, 'Add cookies', ['Cancel', 'Copy link']],
		['failed', {}, 'Try again', ['Copy link']],
		['canceled', {}, 'Try again', ['Copy link']],
		['skipped', {}, 'Download anyway', ['Copy link']],
		['duplicate', { asset_id: 'a1' }, null, ['Copy link']],
		['done', { asset_id: 'a1' }, null, ['Copy link']],
		['quarantined', {}, 'Open quarantine', ['Copy link']]
	] as const)('%s', (status, known, fixWord, onRow) => {
		render(item(status, known));
		expect(fix()).toBe(fixWord);
		expect(glyphs()).toEqual([...onRow]);
	});

	it.each([
		['blocked', { site: 'example.test' }, ['Add cookies', 'Cancel', 'Copy link']],
		['queued', {}, ['Move to the front', 'Pause', 'Cancel', 'Copy link']],
		['running', {}, ['Pause', 'Cancel', 'Copy link']],
		['paused', {}, ['Resume', 'Cancel', 'Copy link']],
		['failed', {}, ['Try again', 'Copy link', 'Remove from the list']],
		[
			'duplicate',
			{ asset_id: 'a1' },
			['Open', 'Download anyway', 'Copy link', 'Remove from the list']
		],
		['skipped', {}, ['Download anyway', 'Copy link', 'Remove from the list']],
		['done', { asset_id: 'a1' }, ['Open', 'Copy link', 'Remove from the list']]
	] as const)('%s offers the same list behind the three dots', async (status, known, expected) => {
		render(item(status, known));
		expect([...(await menu())].sort()).toEqual([...expected].sort());
	});

	it('opens a finished download by its NAME, over the list', () => {
		render(item('done', { asset_id: 'a1', filename: 'clip.mp4' }));
		const name = host.querySelector('.named a');
		expect(name?.getAttribute('href')).toBe('/asset/a1');
		expect(words(name)).toBe('clip.mp4');
	});

	it('draws no Open button beside the name of a finished download', () => {
		for (const status of ['done', 'duplicate']) {
			render(item(status, { asset_id: 'a1', filename: 'clip.mp4' }));
			expect(fix(), status).toBeNull();
		}
	});

	it('leaves the name as text where there is no file to open', () => {
		render(item('failed'));
		expect(host.querySelector('.named a')).toBeNull();
	});

	it('draws the badge exactly as the gallery does, ground and all', () => {
		render(item('done', { asset_id: 'a1' }));
		const badge = host.querySelector('.status .badge');
		expect(badge).not.toBeNull();
		expect(badge?.classList.contains('plain')).toBe(false);
	});

	it('marks every row with its Site, from the pack by host, before anything has landed', () => {
		render(item('running', { url: 'https://www.example.test/watch/1', site: null }));
		const mark = host.querySelector('.mark img');
		expect(mark?.getAttribute('src')).toBe('/api/sites/icons/for?host=www.example.test');
	});

	it('asks for a mark the pack does not have once, and a row drawn after it does not ask', async () => {
		class Refused {
			onload: (() => void) | null = null;
			onerror: (() => void) | null = null;
			set src(_address: string) {
				setTimeout(() => this.onerror?.(), 0);
			}
		}
		vi.stubGlobal('Image', Refused);
		try {
			const url = 'https://nomark.example.test/watch/1';
			render(item('running', { url, site: null }));
			expect(host.querySelector('.mark img')).not.toBeNull();
			await new Promise((done) => setTimeout(done, 5));
			flushSync();
			render(item('running', { url, site: null }));
			expect(host.querySelector('.mark img')).toBeNull();
		} finally {
			vi.unstubAllGlobals();
		}
	});

	it("draws the Site's mark bare, with no plate behind it", () => {
		render(item('running', { url: 'https://www.example.test/watch/1', site: null }));
		expect(host.querySelector('.mark .avatar')?.classList.contains('bare')).toBe(true);
	});

	it("draws the Site's mark as a square as wide as its column", () => {
		render(item('running', { url: 'https://www.example.test/watch/1', site: null }));
		const mark = host.querySelector('.mark') as HTMLElement;
		applyStyles(rowSource, mark);
		const style = getComputedStyle(mark);
		expect(style.inlineSize).toBe('100%');
		expect(style.aspectRatio).toMatch(/^1( \/ 1)?$/);
		removeStyles();
	});

	it('never offers to take a running download off the list', async () => {
		render(item('running'));
		expect(await menu()).not.toContain('Remove from the list');
	});
});

describe('the fix on a narrow row', () => {
	it('stands after the facts on their line, not pushed to the far end', () => {
		render(item('failed'), { narrow: true });
		const fixCell = host.querySelector('.facts .fix') as HTMLElement;
		expect(fixCell).not.toBeNull();
		expect(fixCell.querySelector('button')).not.toBeNull();
		applyStyles(rowSource, fixCell);
		const style = getComputedStyle(fixCell);
		expect(style.marginInlineStart).not.toBe('auto');
		expect(style.justifyContent).toBe('flex-start');
		removeStyles();
	});
});

describe('the buttons and the menu cannot come apart', () => {
	it.each([
		'queued',
		'running',
		'paused',
		'blocked',
		'failed',
		'done',
		'skipped',
		'duplicate',
		'canceled'
	])('%s: everything on the row is behind the dots too', async (status) => {
		render(item(status, { site: 'example.test', asset_id: 'a1' }));
		const rows = await menu();
		for (const name of [...glyphs(), fix()].filter(Boolean)) {
			expect(rows, `${name} is on the row and not in the menu`).toContain(name);
		}
	});
});

describe('a download whose file has since been deleted', () => {
	const deleted = () =>
		item('done', {
			filename: null,
			asset_id: null,
			remembered_filename: 'clip.mp4',
			site: 'example.test',
			site_id: 's1',
			username: 'someone',
			person_id: 'p1'
		});

	it('keeps the name and strikes it through', () => {
		render(deleted());
		const name = host.querySelector('.named');
		expect(words(name)).toBe('clip.mp4');
		expect(name?.className).toContain('gone');
	});

	it('offers nothing that opens it, on either surface', async () => {
		render(deleted());
		expect(fix()).not.toBe('Open');
		expect(await menu()).not.toContain('Open');
	});

	it('draws the Site and the username as plain text rather than as links', () => {
		render(deleted());
		expect(host.querySelector('a.where')).toBeNull();
		expect(host.querySelector('a.whose')).toBeNull();
	});
});

describe('cancelling asks only where something is lost', () => {
	function pressCancel() {
		const button = [...host.querySelectorAll('button[aria-label]')].find(
			(one) => one.getAttribute('aria-label') === 'Cancel'
		) as HTMLButtonElement;
		button.click();
		flushSync();
	}

	it('asks on a running row, and does not cancel until the question is answered', async () => {
		HANDLERS.oncancel.mockClear();
		render(
			item('running', {
				progress: progress({ done_bytes: 148_000_000 })
			})
		);
		pressCancel();
		await vi.waitFor(() => {
			expect(document.body.textContent).toContain('Cancel this download?');
		});
		expect(document.body.textContent).toContain(
			'148 MB of clip.mp4 downloaded. Canceling deletes this, and Try again starts from the beginning.'
		);
		expect(HANDLERS.oncancel).not.toHaveBeenCalled();
	});

	it('asks on a held row too, because a pause is the promise that the bytes are kept', async () => {
		HANDLERS.oncancel.mockClear();
		render(item('paused', { progress: progress({ done_bytes: 148_000_000 }) }));
		pressCancel();
		await vi.waitFor(() => {
			expect(document.body.textContent).toContain('Cancel this download?');
		});
		expect(HANDLERS.oncancel).not.toHaveBeenCalled();
	});

	it('cancels a waiting row immediately, with no question', () => {
		HANDLERS.oncancel.mockClear();
		render(item('queued'));
		pressCancel();
		expect(HANDLERS.oncancel).toHaveBeenCalledWith('one');
		expect(document.body.textContent).not.toContain('Cancel this download?');
	});
});

describe('the tick', () => {
	it('reports the row it belongs to and which way it went', () => {
		HANDLERS.onselect.mockClear();
		render(item('done', { asset_id: 'a1' }));
		const box = host.querySelector('.tick button') as HTMLButtonElement;
		box.click();
		expect(HANDLERS.onselect).toHaveBeenCalledWith('one', true, expect.any(MouseEvent));
	});

	it('is not drawn at all where the list does not pick', () => {
		render(item('done', { asset_id: 'a1' }), { onselect: undefined });
		expect(host.querySelector('.tick')?.children.length).toBe(0);
	});
});

describe('a download held where it stands', () => {
	function paused(known: Partial<DownloadItem> = {}) {
		return item('paused', {
			progress: progress({ done_bytes: 148_000_000, total_bytes: 240_000_000 }),
			...known
		});
	}

	it('keeps the bar where it is, greyed, rather than emptying it or sweeping', () => {
		render(paused());
		const fill = host.querySelector('.fill');
		expect(host.querySelector('.track')?.className).toContain('paused');
		expect(fill?.className).not.toContain('indeterminate');
		expect((fill as HTMLElement)?.style.inlineSize).toBe('61.66666666666667%');
	});

	it('draws no bar at all where nothing says how big the file is', () => {
		render(paused({ progress: null }));
		expect(host.querySelector('.track')).toBeNull();
	});

	it('says how much is KEPT, which is the question a pause raises', () => {
		render(paused());
		expect(words(host.querySelector('.size'))).toBe('148.0 MB of 240.0 MB kept');
	});

	it('says what is kept after a restart, when only the disk knows and the total is gone', () => {
		render(paused({ progress: progress({ done_bytes: 148_000_000 }) }));
		expect(words(host.querySelector('.size'))).toBe('148 MB kept');
		expect(host.querySelector('.track')).toBeNull();
	});

	it('falls back to when it was added where there are no bytes to report', () => {
		render(paused({ progress: null }));
		expect(words(host.querySelector('.second'))).toBe('10 minutes ago');
	});
});

describe('where a waiting row is in the queue', () => {
	it('counts the rows in front of it, and names the first one', () => {
		const at = (position: number) => {
			render(item('queued', { position }));
			return words(host.querySelector('.second'));
		};
		expect(at(1)).toBe('next in line');
		expect(at(2)).toBe('1 ahead');
		expect(at(8)).toBe('7 ahead');
	});

	it('says nothing where the server has not counted it', () => {
		render(item('queued'));
		expect(host.querySelector('.second')).toBeNull();
	});
});

describe('P holds it, and lets it go again', () => {
	function press(key: string, held: KeyboardEventInit = {}) {
		const row = host.querySelector('div.row') as HTMLElement;
		row.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, ...held }));
		flushSync();
	}

	it('pauses a running row', () => {
		HANDLERS.onpause.mockClear();
		render(item('running'));
		press('p');
		expect(HANDLERS.onpause).toHaveBeenCalledWith('one');
	});

	it('resumes a held one, from the same key', () => {
		HANDLERS.onresume.mockClear();
		HANDLERS.onpause.mockClear();
		render(item('paused'));
		press('P');
		expect(HANDLERS.onresume).toHaveBeenCalledWith('one');
		expect(HANDLERS.onpause).not.toHaveBeenCalled();
	});

	it('does nothing at all on a row that can do neither', () => {
		HANDLERS.onpause.mockClear();
		HANDLERS.onresume.mockClear();
		render(item('done', { asset_id: 'a1' }));
		press('p');
		expect(HANDLERS.onpause).not.toHaveBeenCalled();
		expect(HANDLERS.onresume).not.toHaveBeenCalled();
	});

	it('leaves Ctrl+P to the browser, which means print by it', () => {
		HANDLERS.onpause.mockClear();
		render(item('running'));
		press('p', { ctrlKey: true });
		expect(HANDLERS.onpause).not.toHaveBeenCalled();
	});

	it('is heard from the tick as well, the other place the keyboard sits in a row', () => {
		HANDLERS.onpause.mockClear();
		render(item('running'));
		const tick = host.querySelector('span.tick button') as HTMLElement;
		tick.dispatchEvent(new KeyboardEvent('keydown', { key: 'p', bubbles: true }));
		flushSync();
		expect(HANDLERS.onpause).toHaveBeenCalledWith('one');
	});
});

describe('Delete, from the row itself', () => {
	function press(key: string) {
		const row = host.querySelector('div.row') as HTMLElement;
		row.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
		flushSync();
	}

	it('stops a row that is still waiting', () => {
		HANDLERS.oncancel.mockClear();
		render(item('queued'));
		press('Delete');
		expect(HANDLERS.oncancel).toHaveBeenCalledWith('one');
	});

	it('takes a finished row off the list', () => {
		HANDLERS.onremove.mockClear();
		render(item('done', { asset_id: 'a1' }));
		press('Delete');
		expect(HANDLERS.onremove).toHaveBeenCalledWith('one');
	});

	it('does not open the row, which is what Enter is for', () => {
		HANDLERS.onexpand.mockClear();
		render(item('done', { asset_id: 'a1' }));
		press('Delete');
		expect(HANDLERS.onexpand).not.toHaveBeenCalled();
	});
});

describe('the bar', () => {
	it('sweeps rather than sitting at zero while nothing has moved yet', () => {
		render(item('running', { progress: null }));
		expect(host.querySelector('.fill')?.className).toContain('indeterminate');
	});

	it('is gone the moment the download has stopped', () => {
		render(item('done', { asset_id: 'a1', size_bytes: 38_000_000 }));
		expect(host.querySelector('.track')).toBeNull();
	});
});

describe('the line under the badge gives its moment on hover, like every other moment', () => {
	async function hoverUnder(): Promise<string | null> {
		const line = host.querySelector<HTMLElement>('.when .second');
		const wrap = line?.closest<HTMLElement>('.wrap');
		if (!wrap) return null;
		wrap.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('[role="tooltip"]')) throw new Error('no label yet');
		});
		return document.querySelector('[role="tooltip"]')?.textContent?.trim() ?? null;
	}

	it('says the exact moment a finished download landed', async () => {
		render(item('done', { created_at: 100, finished_at: 400, size_bytes: 1_000_000 }));
		expect(await hoverUnder()).toBe(exactly(400));
	});

	it('says when a failed one stopped, falling back to when it was asked for', async () => {
		render(item('failed', { created_at: 100 }));
		expect(await hoverUnder()).toBe(exactly(100));
	});

	it('wears none where the line says a speed or a place rather than a moment', async () => {
		render(item('running', { progress: progress({ bytes_per_second: 2048 }) }));
		expect(await hoverUnder()).toBeNull();
		render(item('queued', { position: 2 }));
		expect(await hoverUnder()).toBeNull();
	});
});

describe("a row at a phone's width", () => {
	it('leaves its glyphs to the three dots, which list the same verbs, so the name has the room', () => {
		render(item('failed'));
		expect(glyphs()).toEqual(['Copy link']);
		render(item('failed'), { phone: true });
		expect(glyphs()).toEqual([]);
		expect(fix()).toBe('Try again');
	});
});

describe('the detail under an opened row', () => {
	it.each([false, true])('runs from the name to the end of the row (narrow %s)', (narrow) => {
		render(item('failed', { url: 'https://cdn.example.test/attachments/1/2/clip.mp4' }), {
			expanded: true,
			narrow
		});
		const opened = host.querySelector('.opened') as HTMLElement;
		expect(opened).not.toBeNull();
		const name = downloadColumns(narrow).findIndex((column) => column.id === 'name') + 1;
		expect(opened.style.gridColumn).toBe(`${name} / -1`);
		expect(opened.querySelector('.detail')).not.toBeNull();
	});
});

describe('a failed row, opened', () => {
	const SAID = 'The Site stopped answering partway through.';

	function sentences(): number {
		return (host.textContent ?? '').split(SAID).length - 1;
	}

	function tryAgains(): number {
		return [...host.querySelectorAll('button')].filter((one) => words(one) === 'Try again').length;
	}

	it('says the failure and offers Try again once, in the detail', () => {
		render(item('failed', { sentence: SAID, site: 'Harbor' }), { expanded: true });
		expect(sentences()).toBe(1);
		expect(tryAgains()).toBe(1);
		expect(host.querySelector('.opened')?.textContent).toContain(SAID);
		expect(host.querySelector('.fix button')).toBeNull();
		expect(host.querySelector('.under .where')?.textContent).toContain('Harbor');
	});

	it('says both on the row while it is shut', () => {
		render(item('failed', { sentence: SAID }), { expanded: false });
		expect(sentences()).toBe(1);
		expect(fix()).toBe('Try again');
	});
});
