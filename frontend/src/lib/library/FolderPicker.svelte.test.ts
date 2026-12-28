/* The picker's own drawing, whose top level is not a folder. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import FolderPicker from './FolderPicker.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { PICK_A_FOLDER, chosenSays, type Picker } from './picker.svelte';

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
		highlighted: null,
		target: null,
		highlight: vi.fn(),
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

	it('lists the files a chooser of a file offers, and picks one by a click', () => {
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

/* As a file dialog: a click points at a folder, a double click or its arrow goes inside. */
describe('pointing at a folder', () => {
	const rows = () => [...host.querySelectorAll<HTMLButtonElement>('.entry:not(.up)')];

	it('points at a folder on a click, without going inside it', () => {
		const one = picker(TOP);
		render(one);

		rows()[0].click();

		expect(one.highlight).toHaveBeenCalledWith(TOP.entries[0]);
		expect(one.open).not.toHaveBeenCalled();
	});

	it('goes inside on a double click, and on the arrow named for the folder', () => {
		const one = picker(TOP);
		render(one);

		rows()[0].dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
		host.querySelector<HTMLButtonElement>('[aria-label="Open nas"]')!.click();

		expect(vi.mocked(one.open).mock.calls).toEqual([['D:\\media'], ['\\\\nas\\media']]);
	});

	it('draws the folder pointed at as picked', () => {
		render(picker({ ...TOP, highlighted: TOP.entries[1], target: TOP.entries[1] }));

		expect(rows().map((row) => row.getAttribute('aria-pressed'))).toEqual([null, 'true']);
	});

	it('goes inside on a click in a chooser of a file, where a folder is only a way through', () => {
		const one = picker({ ...TOP, names: ['*.sqlite'] });
		render(one);

		rows()[0].click();

		expect(one.open).toHaveBeenCalledWith('D:\\media');
		expect(one.highlight).not.toHaveBeenCalled();
	});

	it('says what a grey press waits for on the list, and not once a folder is pointed at', () => {
		expect(render(picker(TOP)).textContent).toContain(PICK_A_FOLDER);
		void unmount(mounted!);
		host.remove();
		expect(render(picker({ ...TOP, target: TOP.entries[0] })).textContent).not.toContain(
			PICK_A_FOLDER
		);
	});

	it('keeps that line once a folder is pointed at, naming it, so the rows stay under the pointer', () => {
		/* The sheet is centred: a line that went away at the first click of a double click moved the
		   rows, and the second click missed. */
		const line = () => host.querySelector('p.note[role="status"]');
		render(picker(TOP));
		expect(line()).not.toBeNull();
		void unmount(mounted!);
		host.remove();
		render(picker({ ...TOP, highlighted: TOP.entries[0], target: TOP.entries[0] }));
		expect(line()?.textContent).toBe(chosenSays(TOP.entries[0].name));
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
