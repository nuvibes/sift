/* Adding a folder, from either screen that offers it. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const choose = vi.fn<() => Promise<string | null>>();
const inApp = vi.hoisted(() => ({ on: false }));
vi.mock('$lib/bridge', () => ({
	bridge: { chooseFolder: () => choose(), canChooseFolder: () => inApp.on }
}));

import AddFolder from './AddFolder.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { Library } from './library.svelte';
import type { Grants } from './grants-state.svelte';
import { PICK_A_FOLDER, type Picker } from './picker.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
	choose.mockReset();
	inApp.on = false;
	phoneWidth.yes = false;
});

function doubles(canAdd: boolean) {
	inApp.on = canAdd;
	const library = { busy: false, addRoot: vi.fn().mockResolvedValue(null) };
	const grants = { canAdd, ensure: vi.fn().mockResolvedValue(undefined) };
	const picker = {
		open: vi.fn().mockResolvedValue(undefined),
		look: vi.fn(),
		scope: 'granted',
		selected: null,
		target: null,
		highlighted: null,
		highlight: vi.fn(),
		atTopLevel: true,
		writable: true,
		readOnlyMount: false,
		entries: [],
		trail: [],
		loading: false,
		failed: null,
		canGoUp: false,
		names: [],
		files: [],
		file: null
	};
	return { library, grants, picker };
}

function render(canAdd: boolean, offer?: boolean) {
	const made = doubles(canAdd);
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AddFolder, {
		target: host,
		props: {
			library: made.library as unknown as Library,
			grants: made.grants as unknown as Grants,
			picker: made.picker as unknown as Picker,
			...(offer === undefined ? {} : { offer })
		}
	});
	flushSync();
	return made;
}

function press(label: string) {
	const found = [...document.querySelectorAll('button')].find((one) =>
		one.textContent?.includes(label)
	);
	expect(found, label).toBeDefined();
	found!.click();
}

async function settle() {
	for (let i = 0; i < 5; i += 1) await tick();
	flushSync();
}

/* In the app the one folder sheet opens too, with this computer's own dialog offered in it. */
describe('on the desktop', () => {
	async function throughExplorer() {
		press('Add a folder');
		await settle();
		press('Choose in Explorer');
		await settle();
	}

	it('hands the folder chosen in the dialog over and adds it, read immediately by default', async () => {
		choose.mockResolvedValue('D:\\media');
		const { library, grants, picker } = render(true);

		await throughExplorer();

		expect(picker.open).toHaveBeenCalled();
		expect(grants.ensure).toHaveBeenCalledWith('D:\\media');
		expect(library.addRoot).toHaveBeenCalledWith('D:\\media');
	});

	it('does nothing when the dialog is closed without choosing', async () => {
		choose.mockResolvedValue(null);
		const { library, grants } = render(true);

		await throughExplorer();

		expect(grants.ensure).not.toHaveBeenCalled();
		expect(library.addRoot).not.toHaveBeenCalled();
	});
});

describe('in a browser', () => {
	it('opens the picker instead of a dialog it cannot open', async () => {
		const { picker } = render(false);

		press('Add a folder');
		await settle();

		expect(choose).not.toHaveBeenCalled();
		expect(picker.open).toHaveBeenCalled();
		expect(document.body.textContent).toContain('Folders already in Sift');
	});

	it('names the list it opens on, with the way to the whole computer beside it', async () => {
		render(false);
		press('Add a folder');
		await settle();

		const head = document.querySelector('.list-head');
		expect(head?.querySelector('#picker-label')?.textContent).toBe('Folders already in Sift');
		expect(head?.querySelector('button')?.textContent?.trim()).toBe(
			'Browse the computer running Sift'
		);
	});

	it('keeps Add folder grey on the list, says what it waits for, and adds nothing', async () => {
		const { library, picker } = render(false);
		Object.assign(picker, { entries: [{ name: 'media', path: 'D:\\media' }] });
		press('Add a folder');
		await settle();

		const add = [...document.querySelectorAll<HTMLButtonElement>('button[type="submit"]')][0];
		expect(add.disabled).toBe(true);
		expect(document.body.textContent).toContain(PICK_A_FOLDER);
		add.form!.dispatchEvent(new SubmitEvent('submit', { cancelable: true, bubbles: true }));
		await settle();
		expect(library.addRoot).not.toHaveBeenCalled();
	});

	it('adds a folder pointed at in the list without going inside it', async () => {
		const { library, picker } = render(false);
		const media = { name: 'media', path: 'D:\\media' };
		Object.assign(picker, { entries: [media], highlighted: media, target: media });
		press('Add a folder');
		await settle();

		const add = [...document.querySelectorAll<HTMLButtonElement>('button[type="submit"]')][0];
		expect(add.disabled).toBe(false);
		add.form!.dispatchEvent(new SubmitEvent('submit', { cancelable: true, bubbles: true }));
		await settle();
		expect(library.addRoot).toHaveBeenCalledWith('D:\\media');
	});

	/* The picker stands where its last listing put it until the next one answers, so an Add
	   pressed while a folder is opening would add the folder above it. */
	const HOLIDAY = { name: 'Holiday', path: 'D:\\media\\Holiday' };
	const INSIDE = { atTopLevel: false, selected: HOLIDAY, target: HOLIDAY };

	async function submitWith(picker: Record<string, unknown>, state: Record<string, unknown>) {
		Object.assign(picker, INSIDE, state);
		press('Add a folder');
		await settle();
		const add = [...document.querySelectorAll<HTMLButtonElement>('button[type="submit"]')][0];
		const was = add.disabled;
		add.form!.dispatchEvent(new SubmitEvent('submit', { cancelable: true, bubbles: true }));
		await settle();
		return was;
	}

	it('adds the folder the picker stands in', async () => {
		const { library, picker } = render(false);

		const off = await submitWith(picker, { loading: false });

		expect(off).toBe(false);
		expect(library.addRoot).toHaveBeenCalledWith('D:\\media\\Holiday');
	});

	it('and adds nothing while a pressed folder is still opening', async () => {
		const { library, picker } = render(false);

		const off = await submitWith(picker, { loading: true });

		expect(off, 'Add folder is off until the folder has opened').toBe(true);
		expect(library.addRoot).not.toHaveBeenCalled();
	});
});

/* The empty Browse wall draws this under the glyph and the sentence `Empty` centres, so there it
   is one centred column (the name, the sentence, the button) and never a pane's two-column row,
   which stretches across the wall and puts the button a screen's width from its words. */
describe('where it stands', () => {
	it('is one column on the empty wall: the name, the sentence, then the button', () => {
		render(true, true);
		expect(host.querySelector('.row'), 'a pane row on the wall').toBeNull();
		const offer = host.querySelector('.offer');
		expect(offer).not.toBeNull();
		const parts = [...(offer?.children ?? [])].map((one) =>
			one.tagName === 'BUTTON' ? 'button' : one.textContent?.trim()
		);
		expect(parts).toEqual([
			'Add a folder',
			"Import a folder of photos and videos, and every new file that's added to the folder later.",
			'button'
		]);
	});

	it('is a pane row in Settings, the name beside the button', () => {
		render(true);
		expect(host.querySelector('.offer')).toBeNull();
		expect(host.querySelector('#library\\.add.row')).not.toBeNull();
	});
});

describe('a refusal under the picker', () => {
	const BEACH = { name: 'beach', path: 'D:\\media\\beach' };
	const HARBOUR = { name: 'harbour', path: 'D:\\media\\harbour' };

	it('stays while the picker stands in that folder and goes when it stands in another', async () => {
		const made = doubles(false);
		const stand = $state({ at: BEACH });
		Object.defineProperty(made.picker, 'target', { get: () => stand.at });
		Object.defineProperty(made.picker, 'selected', { get: () => stand.at });
		made.picker.atTopLevel = false;
		made.library.addRoot.mockResolvedValue('That folder is already in your library.');
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(AddFolder, {
			target: host,
			props: {
				library: made.library as unknown as Library,
				grants: made.grants as unknown as Grants,
				picker: made.picker as unknown as Picker
			}
		});
		flushSync();
		press('Add a folder');
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('form.add')).not.toBeNull();
		});
		document
			.querySelector('form.add')!
			.dispatchEvent(new SubmitEvent('submit', { cancelable: true, bubbles: true }));
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('#picker-error')).not.toBeNull();
		});
		await tick();
		flushSync();
		expect(document.querySelector('#picker-error'), 'still said of that folder').not.toBeNull();

		stand.at = HARBOUR;
		flushSync();
		expect(document.querySelector('#picker-error'), 'said of the folder left').toBeNull();

		stand.at = BEACH;
		flushSync();
		expect(document.querySelector('#picker-error'), 'said again on the way back').not.toBeNull();
	});
});

describe('on a phone', () => {
	const submit = () => document.querySelector<HTMLButtonElement>('button[type="submit"]')!;
	const HOLIDAY = { name: 'Holiday', path: 'D:\\media\\Holiday' };

	it('names the folder the press adds, and is grey while there is none to name', async () => {
		phoneWidth.yes = true;
		const { picker } = render(false);
		press('Add a folder');
		await settle();
		expect(submit().querySelector('.adds')?.textContent).toBe('Add folder');
		expect(submit().disabled).toBe(true);
		await unmount(mounted!);
		mounted = null;

		const open = render(false);
		Object.assign(open.picker, { atTopLevel: false, selected: HOLIDAY, target: HOLIDAY });
		press('Add a folder');
		await settle();
		expect(submit().querySelector('.adds')?.textContent).toBe('Add \u201cHoliday\u201d');
		expect(submit().disabled).toBe(false);
		expect(picker.open).toHaveBeenCalled();
	});

	it('reads a folder just opened from its first row', async () => {
		phoneWidth.yes = true;
		const made = doubles(false);
		const stand = $state({ path: '' });
		Object.defineProperty(made.picker, 'path', { get: () => stand.path });
		host = document.body.appendChild(document.createElement('div'));
		mounted = mount(AddFolder, {
			target: host,
			props: made as unknown as { library: Library; grants: Grants; picker: Picker }
		});
		flushSync();
		press('Add a folder');
		await settle();
		const list = document.querySelector<HTMLElement>('.add-scroll')!;
		list.scrollTop = 200;
		stand.path = HOLIDAY.path;
		flushSync();
		expect(list.scrollTop).toBe(0);
	});
});
