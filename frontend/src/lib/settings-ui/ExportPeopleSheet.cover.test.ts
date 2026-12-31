import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import ExportPeopleSheet from './ExportPeopleSheet.svelte';
import { COPY } from './Faces.search';

const KNOWN = [
	{ id: 'p1', name: 'marram', faces: 30 },
	{ id: 'p2', name: 'thrift', faces: 40, keep_local: true },
	{ id: 'p3', name: 'no faces yet', faces: 0 }
];
const HELD = [
	{ entry_id: 'e1', name: 'sea holly', exportable: true },
	{ entry_id: 'e2', name: 'from a folder', exportable: false }
];

const onsend = vi.fn<(people: string[], entries: string[]) => void>();
const onproblem = vi.fn<(message: string | null) => void>();
let sheet: { choose: () => Promise<void> };

beforeEach(() => {
	onsend.mockReset();
	onproblem.mockReset();
	vi.spyOn(api, 'put').mockResolvedValue(undefined as never);
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/faces/known') return { items: KNOWN, total: 3 } as never;
		if (path === '/faces/fingerprints/waiting') return { items: HELD } as never;
		return { state: {} } as never;
	});
	sheet = mount(ExportPeopleSheet, {
		target: document.body,
		props: { onsend, onproblem }
	}) as typeof sheet;
	flushSync();
});

afterEach(async () => {
	await unmount(sheet, { outro: false });
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const rows = () => [...document.querySelectorAll<HTMLButtonElement>('.rows button')];
const row = (name: string) => rows().find((one) => words(one).includes(name))!;
const confirm = () => document.querySelector<HTMLButtonElement>('.confirm')!;

function press(button: HTMLElement): void {
	button.click();
	flushSync();
}

async function open(): Promise<void> {
	await sheet.choose();
	await vi.waitFor(() => {
		flushSync();
		expect(row('marram').getAttribute('aria-pressed')).toBe('true');
	});
}

describe('who goes in the file', () => {
	it('starts with everyone who can go, and sends all but the one unticked', async () => {
		await open();
		expect(rows()).toHaveLength(3);
		expect(words(document.body)).toContain(COPY.pack.pickSubject('except', 2));
		expect(row('thrift').getAttribute('aria-disabled')).toBe('true');

		press(row('marram'));
		press(confirm());

		expect(onsend).toHaveBeenCalledExactlyOnceWith([], ['e1']);
	});

	it('sends nothing and says so when everyone was left out', async () => {
		await open();
		press(row('marram'));
		press(row('sea holly'));
		press(confirm());

		expect(onsend).not.toHaveBeenCalled();
		expect(onproblem).toHaveBeenLastCalledWith(COPY.pack.nobodyLeft);
	});

	it('sends only the ones ticked once that way is chosen', async () => {
		await open();
		press(
			[...document.querySelectorAll<HTMLElement>('[role="radio"]')].find((one) =>
				(one.closest('label') ?? one).textContent?.includes(COPY.pack.ways.only)
			)!
		);
		await vi.waitFor(() => {
			flushSync();
			expect(row('marram').getAttribute('aria-pressed')).toBe('false');
		});
		press(row('marram'));
		press(confirm());

		expect(onsend).toHaveBeenCalledExactlyOnceWith(['p1'], []);
	});
});

it('says the list could not be read, and opens nothing', async () => {
	vi.mocked(api.get).mockImplementation(async (path: string) => {
		if (path.startsWith('/faces')) throw new Error('no answer');
		return { state: {} } as never;
	});

	await sheet.choose();
	flushSync();

	expect(onproblem).toHaveBeenLastCalledWith("Sift couldn't load the list of people. Try again.");
	expect(document.querySelector('[role="dialog"]')).toBeNull();
});
