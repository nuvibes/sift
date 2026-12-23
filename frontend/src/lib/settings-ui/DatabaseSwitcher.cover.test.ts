/* The Database Switcher when an ask is refused, answers nothing or has ended: what is said, what
 * stays pressable, and what the keyboard does in the boxes. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { GREYED } from '$lib/tips/greyed';
import { COPY as PANE } from './Backup.search';
import DatabaseSwitcher from './DatabaseSwitcher.svelte';
import { abandonSwitches } from './follow-switch';

const COPY = PANE.switcher;

const canSwitchLibrary = vi.hoisted(() => vi.fn());
const libraries = vi.hoisted(() => vi.fn());
const forgetLibrary = vi.hoisted(() => vi.fn());
const get = vi.hoisted(() => vi.fn());
const post = vi.hoisted(() => vi.fn());
const put = vi.hoisted(() => vi.fn());

vi.mock('$lib/bridge', () => ({
	bridge: {
		canSwitchLibrary,
		libraries,
		forgetLibrary,
		machineName: async () => null,
		canChooseFolder: () => false
	}
}));
vi.mock('$lib/api/client', () => {
	class ApiError extends Error {
		constructor(
			readonly status: number,
			readonly detail: string | null
		) {
			super(detail ?? 'refused');
		}
	}
	return { ApiError, api: { get, post, put } };
});
vi.mock('$lib/shell/health', () => ({ serverBootId: async () => 'run-1' }));
/* Its own reads and its own test file; stood in for here. */
vi.mock('./FromStash.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const OPEN = {
	id: 'id-open',
	name: 'Sift',
	data_dir: 'C:\\Sift\\data',
	in_folder: false,
	current: true,
	opens_at_start: false,
	verdict: 'current',
	detail: ''
};
const WORK = {
	...OPEN,
	id: 'id-work',
	name: 'Work',
	data_dir: 'C:\\Sift\\libraries\\Work\\data',
	in_folder: true,
	current: false
};
/** Kept outside the libraries folder, so it is taken off the list rather than deleted. */
const AWAY = {
	...WORK,
	id: 'id-away',
	name: 'Away',
	data_dir: 'E:\\Away\\data',
	in_folder: false,
	opens_at_start: true
};
const SERVER = {
	folder: 'C:\\Sift\\libraries',
	can_switch: true,
	libraries: [OPEN, WORK, AWAY]
};
const PLAN = {
	folder: 'C:\\Sift\\libraries',
	records_bytes: 800_000_000,
	pictures_bytes: 12_400_000_000,
	free_bytes: 200_000_000_000,
	measuring: false,
	refusal: null
};

let host: HTMLDivElement;
let drawn: Record<string, unknown> | null = null;

/** Answer each read by its address: a value to hand back, or an error to refuse with. */
function answering(answers: Record<string, unknown> = {}) {
	const all: Record<string, unknown> = {
		'/libraries': SERVER,
		'/libraries/duplicate': PLAN,
		'/jobs': { jobs: [], total: 0 },
		...answers
	};
	get.mockImplementation(async (path: string) => {
		const answer = all[path];
		if (answer instanceof Error) throw answer;
		return structuredClone(answer);
	});
}

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await Promise.resolve();
	flushSync();
}

async function draw(part: 'libraries' | 'import' = 'libraries') {
	drawn = mount(DatabaseSwitcher, { target: host, props: { part } });
	await settle();
}

const said = () => (host.textContent ?? '').replace(/\s+/g, ' ').trim();
const alerts = () =>
	[...host.querySelectorAll('[role="alert"]')].map((one) => one.textContent?.trim());

/** A control's words, without the icon drawn inside it. */
function words(one: Element): string {
	const copy = one.cloneNode(true) as Element;
	for (const icon of copy.querySelectorAll('[aria-hidden="true"]')) icon.remove();
	return (copy.textContent ?? '').replace(/\s+/g, ' ').trim();
}

function button(named: string, index = 0): HTMLButtonElement {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].filter(
		(one) => words(one) === named || one.getAttribute('aria-label') === named
	)[index];
	if (!found) throw new Error(`no button ${named} in: ${said()}`);
	return found;
}

function box(id: string): HTMLInputElement {
	const found = document.querySelector<HTMLInputElement>(`#${id}`);
	if (!found) throw new Error(`no box ${id}`);
	return found;
}

function type(id: string, text: string) {
	box(id).value = text;
	box(id).dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

async function pressEnter(id: string) {
	box(id).dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
	);
	await settle();
}

async function doorOf(name: string): Promise<HTMLElement[]> {
	button(COPY.more(name)).click();
	await vi.waitFor(() => {
		flushSync();
		if (!document.querySelector('[role="menu"]')) throw new Error('the menu has not opened');
	});
	return [...document.querySelectorAll<HTMLElement>('[role="menu"] [role="menuitem"]')];
}

async function choose(library: string, act: string) {
	const row = (await doorOf(library)).find((one) => words(one) === act);
	if (!row) throw new Error(`${library} offers no ${act}`);
	row.click();
	await settle();
}

/** What a greyed press says when the pointer rests on it. */
async function reasonFor(press: HTMLElement): Promise<string> {
	press.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await vi.advanceTimersByTimeAsync(500);
	flushSync();
	return (document.querySelector('[role="tooltip"]')?.textContent ?? '')
		.replace(/\s+/g, ' ')
		.trim();
}

beforeEach(() => {
	vi.useFakeTimers();
	canSwitchLibrary.mockReturnValue(true);
	libraries.mockResolvedValue({ current: OPEN.data_dir, libraries: [] });
	forgetLibrary.mockResolvedValue({ current: OPEN.data_dir, libraries: [] });
	answering();
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	abandonSwitches();
	vi.clearAllTimers();
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('the list of libraries', () => {
	it('says it could not be loaded, and draws no library', async () => {
		answering({ '/libraries': new Error('down') });
		await draw();

		expect(alerts()).toEqual([COPY.cannotList]);
		expect(host.querySelector('[id="general.new_library"]')).toBeNull();
	});

	it('says there is no other library while the open one is alone', async () => {
		answering({ '/libraries': { ...SERVER, libraries: [OPEN] } });
		await draw();

		expect(host.querySelector('.empty')?.textContent?.trim()).toBe(COPY.none);
	});

	it('says there is no last copy when the queue cannot be read, and still lists them', async () => {
		answering({ '/jobs': new Error('down') });
		await draw();

		expect(button(COPY.more('Work'))).toBeDefined();
		expect(said()).not.toContain('The last copy');
		expect(alerts()).toEqual([]);
	});
});

describe('opening another library', () => {
	it('lets go of the row when the server answers that it is not switching', async () => {
		post.mockResolvedValue({ switching: false, library: 'id-work', checking: false });
		await draw();

		button(COPY.open, 1).click();
		await settle();

		expect(post).toHaveBeenCalledOnce();
		expect(said()).not.toContain(COPY.starting('Work'));
		expect(button(COPY.open, 1).disabled).toBe(false);
	});
});

describe('the menu beside a library', () => {
	it('goes back to opening the last used library at start', async () => {
		put.mockResolvedValue({ ...SERVER, libraries: [OPEN, WORK] });
		await draw();
		expect(said()).toContain(COPY.opensAtStart);

		await choose('Away', COPY.openLastAtStart);

		expect(put).toHaveBeenCalledExactlyOnceWith('/libraries/opens-at-start', {
			body: { library: null }
		});
		expect(said()).not.toContain(COPY.opensAtStart);
	});

	it('says when the choice of which opens at start was not saved', async () => {
		put.mockRejectedValue(new Error('down'));
		await draw();

		await choose('Work', COPY.openAtStart);

		expect(alerts()).toEqual([COPY.cannotChoose]);
	});

	it('takes a library kept elsewhere off the list, by its id', async () => {
		post.mockResolvedValue({ ...SERVER, libraries: [OPEN, WORK] });
		await draw();

		await choose('Away', COPY.forget);

		expect(post).toHaveBeenCalledExactlyOnceWith('/libraries/forget', {
			body: { library: 'id-away' }
		});
		expect(said()).not.toContain('Away');
	});

	it('keeps the library listed and says so when it could not be taken off', async () => {
		post.mockRejectedValue(new Error('down'));
		await draw();

		await choose('Away', COPY.forget);

		expect(alerts()).toEqual([COPY.cannotForget]);
		expect(said()).toContain('Away');
	});

	it('says a library could not be deleted, and claims no Recycle Bin', async () => {
		post.mockRejectedValue(new Error('down'));
		await draw();

		await choose('Work', COPY.remove.begin);
		type('switcher-delete-name', 'Work');
		await settle();
		button(COPY.remove.confirm).click();
		await settle();

		expect(alerts()).toContain(COPY.remove.failed);
		expect(said()).not.toContain(COPY.remove.done('Work'));
		expect(forgetLibrary).not.toHaveBeenCalled();
		expect(button(COPY.open, 1).disabled).toBe(false);
	});
});

describe('a new library', () => {
	it('is created by Enter in the name box, and not by Enter in an empty one', async () => {
		post.mockResolvedValue({ switching: false, library: 'id-new', checking: false });
		await draw();

		await pressEnter('switcher-new-name');
		expect(post).not.toHaveBeenCalled();

		type('switcher-new-name', 'Evenings');
		await pressEnter('switcher-new-name');
		expect(post).toHaveBeenCalledExactlyOnceWith('/libraries', { body: { name: 'Evenings' } });
	});

	it('says on the greyed press that a name is missing', async () => {
		await draw();

		expect(await reasonFor(button(COPY.create))).toBe(`${COPY.create}${GREYED.noName}`);
	});
});

describe('duplicating this library', () => {
	async function openForm() {
		await draw();
		button(COPY.duplicate.begin).click();
		await settle();
	}

	/** Start a copy called Trial and let the queue's next answer say it has gone from the line. */
	async function copyThenEnd(listed: object[]) {
		post.mockResolvedValue({ job_id: 'job-1' });
		await openForm();
		type('switcher-duplicate-name', 'Trial');
		await pressEnter('switcher-duplicate-name');
		answering({ '/libraries': { ...SERVER, libraries: listed } });
		await vi.advanceTimersByTimeAsync(2_000);
		await settle();
	}

	it('starts on Enter, and says the copy is ready once it is on the list', async () => {
		await copyThenEnd([OPEN, WORK, { ...WORK, id: 'id-trial', name: 'Trial' }]);

		expect(post).toHaveBeenCalledExactlyOnceWith('/libraries/duplicate', {
			body: { name: 'Trial', pictures: true }
		});
		expect(said()).toContain(COPY.duplicate.ready('Trial'));
	});

	it('says the copy did not finish when it never came onto the list', async () => {
		await copyThenEnd([OPEN, WORK]);

		expect(said()).toContain(COPY.duplicate.notFinished);
		expect(said()).not.toContain(COPY.duplicate.ready('Trial'));
	});

	it('says when the room it needs could not be worked out', async () => {
		answering({ '/libraries/duplicate': new Error('down') });
		await openForm();

		expect(alerts()).toEqual([COPY.duplicate.cannotMeasure]);
		expect(said()).not.toContain('free on the drive');
	});

	it('keeps the form and the name when the copy could not start', async () => {
		post.mockRejectedValue(new Error('down'));
		await openForm();
		type('switcher-duplicate-name', 'Trial');

		button(COPY.duplicate.start).click();
		await settle();

		expect(alerts()).toEqual([COPY.duplicate.cannotStart]);
		expect(box('switcher-duplicate-name').value).toBe('Trial');
		expect(button(COPY.duplicate.start).disabled).toBe(false);
	});

	it('says on the greyed press that a name is missing', async () => {
		await openForm();

		expect(await reasonFor(button(COPY.duplicate.start))).toBe(
			`${COPY.duplicate.start}${GREYED.noName}`
		);
	});
});

describe('importing a database file', () => {
	async function pickFile() {
		canSwitchLibrary.mockReturnValue(false);
		answering({ '/desktop': null });
		await draw('import');
		const input = host.querySelector<HTMLInputElement>('input[type="file"]')!;
		Object.defineProperty(input, 'files', {
			value: [new File(['PK'], 'evenings.zip')],
			configurable: true
		});
		input.dispatchEvent(new Event('change', { bubbles: true }));
		await settle();
	}

	it('uploads on Enter in the name box, under the name it shows', async () => {
		post.mockResolvedValue({ switching: false, library: 'id-new', checking: false });
		await pickFile();

		await pressEnter('switcher-import-name');

		const [path, options] = post.mock.calls[0] as [string, { body: FormData }];
		expect(path).toBe('/libraries/import');
		expect(options.body.get('name')).toBe('evenings');
	});

	it('uploads nothing without a name, and says so on the greyed press', async () => {
		await pickFile();
		type('switcher-import-name', '  ');

		await pressEnter('switcher-import-name');

		expect(post).not.toHaveBeenCalled();
		expect(await reasonFor(button(COPY.importOpen))).toBe(`${COPY.importOpen}${GREYED.noName}`);
	});
});

describe('away from home, where the server says no folder', () => {
	it('names each library and draws no line about where it is', async () => {
		answering({
			'/libraries': {
				...SERVER,
				folder: '',
				libraries: SERVER.libraries.map((one) => ({ ...one, data_dir: '' }))
			}
		});
		await draw();

		expect(said()).toContain('Work');
		expect(host.querySelector('.path')).toBeNull();
		expect(said()).not.toContain(COPY.createdIn.trim());
	});

	it('says both at home', async () => {
		answering();
		await draw();

		expect(host.querySelector('.path')).not.toBeNull();
		expect(said()).toContain(COPY.createdIn.trim());
	});
});
