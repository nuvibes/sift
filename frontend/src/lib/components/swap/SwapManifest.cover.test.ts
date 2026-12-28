// SPDX-License-Identifier: AGPL-3.0-or-later
/* A manifest on a phone, where a group's files open as a sheet, and what a landed swap opens. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';
import { SvelteSet } from 'svelte/reactivity';

const held = vi.hoisted(() => ({ groupFiles: vi.fn() }));
vi.mock('./swap', async (real) => ({
	...(await real<typeof import('./swap')>()),
	groupFiles: held.groupFiles
}));

import { goto } from '$app/navigation';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import SwapManifest from './SwapManifest.svelte';
import type { ManifestFile, ManifestGroup } from './wire';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function file(key: string, more: Partial<ManifestFile> = {}): ManifestFile {
	return {
		key,
		title: `${key}.mp4`,
		kind: 'video',
		size: 2_000_000,
		duration_ms: 60_000,
		width: 1920,
		height: 1080,
		held: null,
		...more
	};
}

function group(more: Partial<ManifestGroup> = {}): ManifestGroup {
	return {
		key: 'person:0',
		kind: 'person',
		index: 0,
		name: 'Bryn Calloway',
		match_name: null,
		matched_by: null,
		local_id: null,
		usernames: 0,
		faces: 0,
		files: 3,
		bytes: 6_000_000,
		have: null,
		to_take: 3,
		held_same: 0,
		held_look: 0,
		state: 'offered',
		done: 0,
		failed: 0,
		crossing: 0,
		left_out: null,
		sample: [],
		more: 0,
		...more
	};
}

const SITE = group({ key: 'site:0', kind: 'site', index: null, name: 'Northlight Media' });

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function draw(props: Omit<ComponentProps<typeof SwapManifest>, 'label'>): Promise<void> {
	drawn = mount(SwapManifest, {
		target: host,
		props: { label: 'What is offered', ...props }
	}) as Record<string, unknown>;
	flushSync();
	await settle();
}

const sheet = () => document.querySelector<HTMLElement>('[role="dialog"]');
const files = () => [...(sheet()?.querySelectorAll('.files > li') ?? [])].map(words);

async function openFilesOf(name: string): Promise<void> {
	const button = host.querySelector<HTMLElement>(`[aria-label*="the files of ${name}"]`);
	if (!button) throw new Error(`nothing opens ${name}: ${host.innerHTML.slice(0, 2000)}`);
	button.click();
	await settle();
}

function named(within: ParentNode, label: string): HTMLButtonElement[] {
	return [...within.querySelectorAll('button')].filter((one) => words(one) === label);
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	phoneWidth.yes = false;
	held.groupFiles.mockReset();
	vi.mocked(goto).mockClear();
});

describe("a group's files on a phone", () => {
	beforeEach(() => {
		phoneWidth.yes = true;
	});

	it('open as a sheet under the name and weight of the group, and shut again', async () => {
		await draw({
			groups: [group({ sample: [file('dune'), file('reed', { held: 'same' })], more: 1 }), SITE]
		});
		expect(sheet()).toBeNull();
		await openFilesOf('Bryn Calloway');
		expect(words(sheet())).toContain('Bryn Calloway');
		expect(words(sheet())).toContain('3 files');
		expect(sheet()?.querySelector('.files')?.getAttribute('aria-label')).toBe(
			'The files of Bryn Calloway'
		);
		const said = files();
		expect(said).toHaveLength(2);
		expect(said[0]).toMatch(/^dune\.mp4 ?video/);
		expect(said[1]).toMatch(/^reed\.mp4 ?You already have this file$/);
		expect(words(sheet()), 'a file past the sample went unsaid').toContain('And 1 more.');

		document.activeElement?.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
		);
		await vi.waitFor(() => {
			flushSync();
			expect(sheet()).toBeNull();
		});
		await openFilesOf('Bryn Calloway');
		expect(files()).toHaveLength(2);
	});

	it('are read on past the sample from the session', async () => {
		const sample = Array.from({ length: 5 }, (_, at) => file(`f${at}`));
		held.groupFiles.mockResolvedValue({ files: [file('f5')], total: 6 });
		await draw({ groups: [group({ files: 6, sample, more: 1 }), SITE], sessionId: 's1' });
		await openFilesOf('Bryn Calloway');
		sheet()!.querySelector<HTMLElement>('[data-step="more"]')!.click();
		await settle();
		expect(held.groupFiles.mock.calls[0].slice(0, 3)).toEqual(['s1', 'person:0', 5]);
		expect(files()).toHaveLength(6);
		expect(files()[5]).toContain('f5.mp4');
	});

	it('are ticked off one at a time in the sheet', async () => {
		const choose = { skipped: new SvelteSet<string>(), unticked: new SvelteSet<string>() };
		await draw({ groups: [group({ sample: [file('dune'), file('reed')] }), SITE], choose });
		await openFilesOf('Bryn Calloway');
		sheet()!.querySelector<HTMLElement>('[aria-label="Take reed.mp4"]')!.click();
		await settle();
		expect([...choose.unticked]).toEqual(['reed']);
		expect(choose.skipped.size).toBe(0);
	});
});

describe('an offer on a phone', () => {
	const choosing = () => ({ skipped: new SvelteSet<string>(), unticked: new SvelteSet<string>() });
	const states = () => document.querySelectorAll('.badge').length;

	it('gives the words the whole row, the tick being the state', async () => {
		phoneWidth.yes = true;
		await draw({ groups: [group(), SITE], choose: choosing() });
		expect(states()).toBe(0);
	});

	it('still draws the state of each group once the files are moving', async () => {
		phoneWidth.yes = true;
		await draw({ groups: [group(), SITE] });
		expect(states()).toBe(2);
	});

	it('takes a press on the picture as a press on the tick', async () => {
		phoneWidth.yes = true;
		const choose = choosing();
		await draw({ groups: [group(), SITE], choose });
		const tick = document.querySelector<HTMLElement>('[aria-label="Take Bryn Calloway"]')!;
		tick.closest('label')!.querySelector<HTMLElement>('.face')!.click();
		await settle();
		expect([...choose.skipped]).toEqual([group().key]);
	});

	it('keeps the state beside the tick on a wide window', async () => {
		await draw({ groups: [group(), SITE], choose: choosing() });
		expect(states()).toBe(2);
		expect(document.querySelector('label.take')).toBeNull();
	});
});

describe('a group that has landed', () => {
	const landed = group({ state: 'landed', local_id: 'p1' });

	for (const phone of [false, true]) {
		it(`opens its own page ${phone ? 'under its name on a phone' : 'from the end of its row'}`, async () => {
			phoneWidth.yes = phone;
			await draw({ groups: [landed, SITE] });
			const doors = named(host, 'Open what you received');
			expect(doors, 'only the landed group has a page to open').toHaveLength(1);
			expect(doors[0].closest('.open') !== null).toBe(phone);
			doors[0].click();
			expect(goto).toHaveBeenCalledExactlyOnceWith('/people/p1');
		});
	}

	it('says how many of its files could not be imported', async () => {
		await draw({ groups: [group({ ...landed, failed: 2 }), SITE] });
		expect([...host.querySelectorAll('.context.reason')].map(words)).toEqual([
			"2 couldn't be imported"
		]);
	});
});

describe('a swap of one thing', () => {
	it('says what the one thing is and which of its files is crossing', async () => {
		await draw({
			groups: [group({ kind: 'site', name: 'Northlight Media', usernames: 6 })],
			now: { group: 'person:0', title: 'dune.mp4', size: 2_000_000 }
		});
		expect(words(host.querySelector('.sentence'))).toMatch(
			/^Northlight Media ?, Site \S 6 Usernames ?: 3 files/
		);
		expect(words(host.querySelector('.now'))).toMatch(/^Now: dune\.mp4, 2(\.0)? MB$/);
	});

	it('says nothing of a file crossing for another thing', async () => {
		await draw({
			groups: [group()],
			now: { group: 'site:0', title: 'dune.mp4', size: 2_000_000 }
		});
		expect(host.querySelector('.now')).toBeNull();
	});
});
