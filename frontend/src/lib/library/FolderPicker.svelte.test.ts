/* The picker's own drawing, whose top level is not a folder. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { api } from '$lib/api/client';

import FolderPicker from './FolderPicker.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { NO_FOLDERS_YET, PICK_A_FOLDER, Picker } from './picker.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	phoneWidth.yes = false;
});

/* A stand-in for the store: this file is about what gets drawn for a given state, and every state
 * below is one the real store reaches. The store's own transitions are its tests' business. */
function picker(over: Partial<Picker> = {}): Picker {
	return {
		entries: [],
		breadcrumb: [],
		path: '',
		fileCount: 0,
		nothingGranted: false,
		writable: false,
		readOnlyMount: false,
		loading: false,
		late: 'no',
		failed: null,
		chosen: [],
		scope: 'granted',
		names: [],
		files: [],
		file: null,
		canGoUp: false,
		atTopLevel: true,
		selected: null,
		open: vi.fn(),
		up: vi.fn(),
		isChosen: () => false,
		choose: vi.fn(),
		unchoose: vi.fn(),
		pick: vi.fn(),
		look: vi.fn(),
		...over
	} as unknown as Picker;
}

function render(
	one: Picker,
	selectable = false,
	device = false,
	explorer?: (path: string) => void,
	imports = false
) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(FolderPicker, {
		target: host,
		props: {
			picker: one,
			labelledBy: 'label',
			selectable,
			device,
			imports,
			...(explorer ? { explorer } : {})
		}
	});
	flushSync();
	return host;
}

const TOP = {
	entries: [
		{ name: 'media', path: 'D:\\media' },
		{ name: 'nas', path: '\\\\nas\\media' }
	],
	breadcrumb: [],
	path: '',
	atTopLevel: true,
	canGoUp: false
};

const INSIDE = {
	entries: [{ name: 'holidays', path: 'D:\\media\\holidays' }],
	breadcrumb: [{ name: 'media', path: 'D:\\media' }],
	path: 'D:\\media',
	atTopLevel: false,
	canGoUp: true,
	fileCount: 3
};

describe('the list of granted folders', () => {
	it('draws one row per folder somebody handed over', () => {
		const where = render(picker(TOP));

		expect([...where.querySelectorAll('.name')].map((one) => one.textContent)).toEqual([
			'media',
			'nas'
		]);
	});

	it('has no way back, because there is nothing above it', () => {
		const where = render(picker(TOP));

		expect(where.querySelector('.up')).toBeNull();
	});

	it('draws no breadcrumb band, since there is no place to name yet', () => {
		const where = render(picker(TOP));

		expect(where.querySelector('.crumbs')).toBeNull();
	});

	it('draws one box, not a box inside a box', () => {
		const where = render(picker(TOP));

		expect(where.querySelectorAll('.picker')).toHaveLength(1);
	});

	/* The footnote is about a FOLDER. */
	it('says nothing about file counts', () => {
		const where = render(picker({ ...TOP, fileCount: 0 }));

		expect(where.textContent).not.toContain('empty');
		expect(where.textContent).not.toContain('file');
	});
});

describe('inside a granted folder', () => {
	it('offers the way back', () => {
		const where = render(picker(INSIDE));

		expect(where.querySelector('.up')).not.toBeNull();
	});

	it('asks the store to go back rather than working out a path itself', () => {
		const one = picker(INSIDE);
		const where = render(one);

		(where.querySelector('.up') as HTMLElement).click();

		expect(one.up).toHaveBeenCalled();
	});

	it('says how many files are here, without naming any', () => {
		const where = render(picker(INSIDE));

		expect(where.textContent).toContain('3 files');
	});

	it('says what is imported only where the folder is being added', () => {
		const said = (fileCount: number, imports: boolean) => {
			const where = render(
				picker({ ...INSIDE, entries: [], fileCount }),
				false,
				false,
				undefined,
				imports
			);
			const words = where.querySelector('.note')?.textContent?.replace(/\s+/g, ' ').trim();
			if (mounted) void unmount(mounted);
			mounted = null;
			host.remove();
			return words;
		};
		expect(said(0, true)).toBe(
			'This folder is empty. You can still choose this folder, and Sift imports anything you put in it later.'
		);
		expect(said(0, false)).toBe('This folder is empty. You can still choose this folder.');
		expect(said(3, true)).toContain('Choose this folder and Sift imports the files.');
		expect(said(3, false)).toBe('3 files in this folder.');
	});

	it('draws the breadcrumb it was given', () => {
		const where = render(picker(INSIDE));

		expect(where.querySelector('.crumbs')?.textContent).toContain('media');
	});
});

describe('gathering several folders together', () => {
	it('offers a tick per row only where a set is being gathered', () => {
		expect(render(picker(TOP), false).querySelectorAll('.tick')).toHaveLength(0);
		if (mounted) void unmount(mounted);
		mounted = null;
		host.remove();
		expect(render(picker(TOP), true).querySelectorAll('.tick')).toHaveLength(2);
	});

	it('ticking a folder chooses it without leaving where you are', () => {
		const one = picker(TOP);
		const where = render(one, true);

		// `Checkbox` draws a button inside the row's tick slot, not an input.
		(where.querySelector('.tick button.box') as HTMLButtonElement).click();

		expect(one.choose).toHaveBeenCalledWith(TOP.entries[0]);
		expect(one.open).not.toHaveBeenCalled();
	});
});

describe('when a request failed', () => {
	it('says it is reading once the wait is long enough to notice, and that a drive may be slow', () => {
		const top = { entries: [], loading: true };
		const said = () => host.querySelector('[role="status"]')?.textContent?.trim();

		render(picker(top));
		expect(said(), 'a quick answer draws no word').toBeUndefined();
		void unmount(mounted!);

		render(picker({ ...top, late: 'reading' }));
		expect(said()).toBe('Reading the folders\u2026');
		void unmount(mounted!);

		render(picker({ ...top, late: 'slow' }));
		expect(said()).toBe(
			'Still reading the folders. A drive that was asleep can take a while to answer.'
		);
		void unmount(mounted!);

		render(picker({ ...top, loading: false }));
		expect(said()).toBeUndefined();
	});

	it('says that Sift has no folders yet, never on the list of drives', () => {
		const none = { entries: [], nothingGranted: true };
		const said = () => host.querySelector('[role="status"]')?.textContent?.trim();

		render(picker(none), false, true);
		expect(said()).toBe(NO_FOLDERS_YET);
		void unmount(mounted!);

		render(picker({ ...none, loading: true }), false, true);
		expect(said(), 'not before the list has answered').toBeUndefined();
		void unmount(mounted!);

		render(picker({ ...none, scope: 'machine' }), false, true);
		expect(said()).toBeUndefined();
	});

	it('says so where the person is looking', () => {
		const where = render(picker({ ...INSIDE, failed: 'That folder is not one Sift was given.' }));

		expect(where.textContent).toContain('That folder is not one Sift was given.');
	});
});

describe('one chooser for every place', () => {
	it('offers the rest of this device beside the folders Sift has, only where asked', () => {
		const look = vi.fn();
		const offered = render(picker({ ...TOP, look }), false);
		expect(offered.textContent).not.toContain('Browse the computer running Sift');
		if (mounted) void unmount(mounted);
		host.remove();

		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(FolderPicker, {
			target: host,
			props: { picker: picker({ ...TOP, look }), labelledBy: 'label', device: true }
		});
		flushSync();
		expect(host.querySelector('#label')?.textContent).toBe('Folders already in Sift');
		const toggle = [...host.querySelectorAll('button')].find((one) =>
			one.textContent?.includes('Browse the computer running Sift')
		);
		toggle?.click();
		expect(look).toHaveBeenCalledWith('machine');
	});

	it('lists the files a chooser of a file offers, and picks one by a press', () => {
		const pick = vi.fn();
		const database = { name: 'stash-go.sqlite', path: 'D:\\stash\\stash-go.sqlite' };
		const drawn = render(
			picker({
				atTopLevel: false,
				canGoUp: true,
				breadcrumb: [{ name: 'stash', path: 'D:\\stash' }],
				names: ['stash-go.sqlite*'],
				files: [database],
				file: database,
				pick
			}),
			false,
			true
		);

		expect(drawn.querySelector('#label')?.textContent).toBe('Which file');
		const row = drawn.querySelector<HTMLButtonElement>('.file');
		expect(row?.textContent).toContain('stash-go.sqlite');
		expect(row?.getAttribute('aria-pressed')).toBe('true');
		row?.click();
		expect(pick).toHaveBeenCalledWith(database);
	});

	it('says when a folder holds no file it can choose', () => {
		const drawn = render(
			picker({ atTopLevel: false, canGoUp: true, names: ['stash-go.sqlite*'], files: [] })
		);
		expect(drawn.textContent).toContain("There's no file here you can choose");
	});
});

/* One press goes inside, and the folder the list stands in is the one taken. */
describe('going into a folder', () => {
	const rows = () => [...host.querySelectorAll<HTMLButtonElement>('.entry:not(.up)')];
	const click = (on: Element, detail: number) =>
		on.dispatchEvent(new MouseEvent('click', { bubbles: true, detail }));

	it('takes one press on the folder, the only press its row has', () => {
		const one = picker(TOP);
		render(one);

		expect(host.querySelectorAll('.row button')).toHaveLength(TOP.entries.length);
		click(rows()[1], 1);

		expect(vi.mocked(one.open).mock.calls).toEqual([['\\\\nas\\media']]);
	});

	it('takes one press in a chooser of a file too', () => {
		const one = picker({ ...TOP, names: ['*.sqlite'] });
		render(one);

		click(rows()[0], 1);

		expect(one.open).toHaveBeenCalledWith('D:\\media');
	});

	it('takes a double click as one press, whatever its second click lands on', () => {
		const pick = vi.fn();
		const file = { name: 'notes.txt', path: 'D:\\media\\notes.txt' };
		const one = picker({ ...INSIDE, names: ['*.txt'], files: [file], pick });
		render(one);

		click(rows()[0], 1);
		click(rows()[0], 2);
		click(host.querySelector('.up')!, 2);
		click(host.querySelector('.file')!, 2);
		expect(one.open).toHaveBeenCalledTimes(1);
		expect(one.up).not.toHaveBeenCalled();
		expect(pick).not.toHaveBeenCalled();

		click(host.querySelector('.file')!, 1);
		expect(pick).toHaveBeenCalledWith(file);
	});

	it('goes up twice for two quick presses on Back', () => {
		const one = picker(INSIDE);
		render(one);

		click(host.querySelector('.up')!, 1);
		click(host.querySelector('.up')!, 2);

		expect(one.up).toHaveBeenCalledTimes(2);
	});

	it('says on the list of folders what a grey press waits for, and not inside one', () => {
		expect(render(picker(TOP)).textContent).toContain(PICK_A_FOLDER);
		void unmount(mounted!);
		host.remove();
		expect(render(picker(INSIDE)).textContent).not.toContain(PICK_A_FOLDER);
	});

	it('keeps the keyboard in the list, on its first row, once the folder has opened', async () => {
		const get = vi.spyOn(api, 'get').mockImplementation(async (_path, init) => {
			const at = (init as { query: { path?: string } }).query.path;
			return { ...(at ? INSIDE : TOP), file_count: 0, files: [], nothing_granted: false };
		});
		const real = new Picker();
		await real.open();
		render(real);
		rows()[0].focus();

		rows()[0].click();

		await vi.waitFor(() => {
			flushSync();
			expect(document.activeElement).toBe(host.querySelector('.up'));
		});
		(document.activeElement as HTMLElement).click();
		await vi.waitFor(() => {
			flushSync();
			expect(document.activeElement).toBe(rows()[0]);
			expect(rows()).toHaveLength(2);
		});
		get.mockRestore();
	});

	it('leaves the keyboard where it was moved to while the folder was opening', async () => {
		let opened = () => {};
		const open = vi.fn(() => new Promise<void>((done) => (opened = done)));
		render(picker({ ...TOP, open }));
		const elsewhere = host.appendChild(document.createElement('button'));

		rows()[0].focus();
		rows()[0].click();
		expect(document.activeElement, 'on a row about to leave').toBe(host.querySelector('.entries'));
		elsewhere.focus();
		opened();
		await tick();
		await tick();

		expect(document.activeElement).toBe(elsewhere);
	});
});

describe("this computer's own folder dialog", () => {
	afterEach(() => {
		delete (window as { sift?: unknown }).sift;
	});

	const press = () =>
		[...host.querySelectorAll('button')].find((one) =>
			one.textContent?.includes('Choose in Explorer')
		);

	it('is offered in the app and hands the folder chosen there to the chooser', async () => {
		(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('E:\\copy') };
		const explorer = vi.fn();
		render(picker(TOP), false, true, explorer);

		press()!.click();

		await vi.waitFor(() => expect(explorer).toHaveBeenCalledWith('E:\\copy'));
	});

	it('changes nothing when that dialog is closed without choosing', async () => {
		const chooseFolder = vi.fn().mockResolvedValue(null);
		(window as { sift?: unknown }).sift = { chooseFolder };
		const explorer = vi.fn();
		render(picker(TOP), false, false, explorer);

		press()!.click();

		await vi.waitFor(() => expect(chooseFolder).toHaveBeenCalled());
		expect(explorer).not.toHaveBeenCalled();
	});

	it('is not offered in a browser, nor where no chooser takes it', () => {
		render(picker(TOP), false, true, vi.fn());
		expect(press()).toBeUndefined();
		void unmount(mounted!);
		host.remove();
		(window as { sift?: unknown }).sift = { chooseFolder: vi.fn() };
		render(picker(TOP), false, true);
		expect(press()).toBeUndefined();
	});
});

it("keeps a phone's trail on one line, stood at the open folder", () => {
	phoneWidth.yes = true;
	const breadcrumb = ['D:', 'media', 'Holiday'].map((name) => ({ name, path: name }));
	const wide = vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockReturnValue(640);
	const where = render(picker({ breadcrumb, atTopLevel: false, canGoUp: true }));
	wide.mockRestore();
	const line = where.querySelector('.one-line-trail')!;
	expect(line.querySelectorAll('.crumb')).toHaveLength(3);
	expect(line.closest('[data-scroll-area-viewport]')?.scrollLeft).toBe(640);
});
