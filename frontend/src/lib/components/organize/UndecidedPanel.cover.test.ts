/* The names to choose an entry for: a list or a record that could not be read, and a name that
 * leaves once its entry is chosen. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import UndecidedPanel from './UndecidedPanel.svelte';

interface Sheet {
	open: boolean;
	subject: string;
	id: string;
	name: string;
	values: Record<string, unknown>;
	onlinked: () => void;
}

const mocks = vi.hoisted(() => ({ get: vi.fn(), sheet: null as unknown }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
/* The chooser has tests of its own; what it is handed, and what it says back, is this list's. */
vi.mock('$lib/components/record/LinkToStashBox.svelte', () => ({
	default: (_at: unknown, props: unknown) => {
		mocks.sheet = props;
		return {};
	}
}));

const sheet = () => mocks.sheet as Sheet | null;

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
/** The names the server holds, and what a read of the list or of a record throws. */
let names: string[];
let listFails: boolean;
let recordFails: boolean;

beforeEach(() => {
	mocks.sheet = null;
	names = ['quillmoss', 'beach'];
	listFails = recordFails = false;
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/stash-boxes/undecided') {
			if (listFails) throw new Error('no');
			const items = names.map((name) => ({ subject: 'tag', id: name, name, candidates: 2 }));
			return { items, total: items.length, offset: 0 };
		}
		if (recordFails) throw new Error('no');
		return { values: { notes: `held for ${path.split('/').at(-1)}` } };
	});
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(UndecidedPanel, { target: host }) as Record<string, unknown>;
	await settle();
}

async function press(name: string) {
	host.querySelector<HTMLButtonElement>(`button[aria-label="Choose ${name}'s entry"]`)!.click();
	await settle();
}

const problem = () => host.querySelector('[role="alert"]')?.textContent?.trim();

describe('a list that could not be read', () => {
	it('says so rather than that nothing is waiting, until it can be', async () => {
		listFails = true;
		await draw();

		expect(problem()).toBe(
			"Sift couldn't load the names to decide on. Reload the page to try again."
		);
		expect(words(host)).not.toContain('Nothing to choose');

		listFails = false;
		libraryChanges.changed();

		await vi.waitFor(() => {
			flushSync();
			expect(words(host)).toContain('quillmoss');
		});
		expect(problem()).toBeUndefined();
	});
});

describe('a name whose record could not be read', () => {
	it('is named, and opens no chooser that would draw its fields empty', async () => {
		recordFails = true;
		await draw();

		await press('quillmoss');

		expect(problem()).toBe("Sift couldn't load the details for quillmoss. Try again.");
		expect(sheet()).toBeNull();
		expect(words(host)).toContain('beach');

		recordFails = false;
		await press('quillmoss');

		expect(problem()).toBeUndefined();
		expect(sheet()).toMatchObject({ open: true, id: 'quillmoss' });
	});
});

describe('the chooser', () => {
	it('is aimed at the name pressed, with what Sift holds for it', async () => {
		await draw();

		await press('beach');

		expect(sheet()).toMatchObject({
			open: true,
			subject: 'tag',
			id: 'beach',
			name: 'beach',
			values: { notes: 'held for beach' }
		});
	});

	it('takes the name off the list once its entry is chosen', async () => {
		await draw();
		await press('quillmoss');
		names = ['beach'];

		sheet()!.onlinked();
		await settle();

		expect(words(host)).not.toContain('quillmoss');
		expect(words(host)).toContain('beach');
	});
});
