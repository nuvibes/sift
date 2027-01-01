import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { flushSync, mount, tick, unmount } from 'svelte';
import HiddenDialog from './HiddenDialog.svelte';
import type { ShareTarget, VaultSource } from '$lib/library/sharing';

const mocks = vi.hoisted(() => ({
	fetchVaultSources: vi.fn(),
	unhide: vi.fn(),
	changed: vi.fn(),
	show: vi.fn(),
	vaultState: { unlocked: false, generation: 0 },
	loadCounts: vi.fn(async (): Promise<Record<string, number>> => ({}))
}));

vi.mock('$lib/library/sharing', async () => {
	const actual =
		await vi.importActual<typeof import('$lib/library/sharing')>('$lib/library/sharing');
	return { ...actual, fetchVaultSources: mocks.fetchVaultSources, unhide: mocks.unhide };
});
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	libraryChanges: { changed: mocks.changed, subscribe: () => () => {} }
}));

vi.mock('$lib/shell/vault.svelte', () => ({ vault: mocks.vaultState }));
vi.mock('$lib/entity/related.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/entity/related.svelte')>(
		'$lib/entity/related.svelte'
	)),
	loadCounts: mocks.loadCounts
}));

const vaultState = mocks.vaultState;

const TARGET: ShareTarget = { type: 'item', id: 'a1', label: 'holiday.mp4' };

function source(overrides: Partial<VaultSource> = {}): VaultSource {
	return {
		source_type: 'person',
		source_id: 'p1',
		source_name: 'Elina Sorrel',
		here: false,
		...overrides
	};
}

let host: HTMLElement;
let panelInstance: Record<string, unknown> | null = null;

async function open(sources: VaultSource[], target: ShareTarget | null = TARGET) {
	mocks.fetchVaultSources.mockResolvedValue(sources);
	host = document.createElement('div');
	document.body.append(host);
	panelInstance = mount(HiddenDialog, { target: host, props: { open: true, target } });
	flushSync();
	await tick();
	await tick();
	flushSync();
}

function panel(): HTMLElement | null {
	return document.querySelector('.hidden-sheet');
}

function text(): string {
	return (panel()?.textContent ?? '').replace(/\s+/g, ' ').trim();
}

function lines(): string[] {
	return [...(panel()?.querySelectorAll('.by li .said') ?? [])].map((each) =>
		(each.textContent ?? '').replace(/\s+/g, ' ').trim()
	);
}

function button(label: string): HTMLButtonElement | undefined {
	return [...(panel()?.querySelectorAll('button') ?? [])].find((each) =>
		each.textContent?.includes(label)
	);
}

beforeEach(() => {
	vaultState.unlocked = false;
	vaultState.generation = 0;
	mocks.fetchVaultSources.mockReset();
	mocks.unhide.mockReset();
	mocks.unhide.mockResolvedValue(undefined);
	mocks.changed.mockReset();
	mocks.show.mockReset();
});

afterEach(() => {
	if (panelInstance) void unmount(panelInstance, { outro: false });
	panelInstance = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe('what the panel is about', () => {
	it('says what hiding IS, because a crossed-out eye reads as the opposite', async () => {
		await open([source()]);

		expect(text()).toContain('Hidden files are only hidden from you.');
		expect(text()).toContain('Other users can still see what you share with them');
	});

	it('names the thing it was opened on', async () => {
		await open([source()]);

		expect(text()).toContain('holiday.mp4');
	});

	it('carries no sharing vocabulary at all', async () => {
		await open([source()]);

		for (const word of ['Shared', 'Restricted', 'Not shared', 'Apply']) {
			expect(text()).not.toContain(word);
		}
	});

	it('asks nothing at all while it is shut', async () => {
		mocks.fetchVaultSources.mockResolvedValue([source()]);
		host = document.createElement('div');
		document.body.append(host);
		panelInstance = mount(HiddenDialog, {
			target: host,
			props: { open: false, target: TARGET }
		});
		flushSync();
		await tick();

		expect(mocks.fetchVaultSources).not.toHaveBeenCalled();
	});

	it('asks nothing when it has nothing to be about', async () => {
		await open([source()], null);

		expect(mocks.fetchVaultSources).not.toHaveBeenCalled();
	});
});

describe('an empty answer', () => {
	it('reads as "not telling you" while Hidden is shut', async () => {
		vaultState.unlocked = false;
		await open([]);

		expect(text()).toContain('Unlock Hidden to see why this file is hidden');
		expect(text()).not.toContain('None of your hidden items');
	});

	it('reads as "nothing is" once Hidden is open', async () => {
		vaultState.unlocked = true;
		await open([]);

		expect(text()).toContain('None of your hidden items are hiding this file');
		expect(text()).not.toContain('Unlock Hidden');
	});
});

describe('the list of what is doing it', () => {
	it('says what each one is, with the name apart from the sentence', async () => {
		await open([source()]);

		expect(lines()).toEqual(['Hidden by the Person Elina Sorrel']);
	});

	it('says so differently when the switch is on the thing itself', async () => {
		await open([source({ source_type: 'item', source_id: 'a1', source_name: null, here: true })]);

		expect(lines()).toEqual(['Hidden on this file itself']);
	});

	it('draws the glyph solid only where the switch is on the thing itself', async () => {
		await open([
			source({ source_id: 'p1', here: false }),
			source({ source_type: 'item', source_id: 'a1', source_name: null, here: true })
		]);

		// quirk: jsdom applies no scoped stylesheet, so getComputedStyle answers an empty string
		const filled = [...(panel()?.querySelectorAll('.by li > .icon') ?? [])].map((glyph) =>
			glyph.classList.contains('filled')
		);
		expect(filled).toEqual([false, true]);
	});

	it('says it could not be read rather than showing an empty list', async () => {
		mocks.fetchVaultSources.mockRejectedValue(new Error('offline'));
		host = document.createElement('div');
		document.body.append(host);
		panelInstance = mount(HiddenDialog, { target: host, props: { open: true, target: TARGET } });
		flushSync();
		await tick();
		await tick();
		flushSync();

		expect(text()).toContain("Sift couldn't load why this file is hidden");
	});
});

describe('taking one back out', () => {
	it('takes only the line that was pressed', async () => {
		await open([
			source({ source_id: 'p1', source_name: 'Elina Sorrel' }),
			source({ source_type: 'tag', source_id: 't1', source_name: 'private' })
		]);
		expect(lines()).toHaveLength(2);

		button('Unhide')?.click();
		await tick();
		await tick();
		flushSync();

		expect(mocks.unhide).toHaveBeenCalledTimes(1);
		expect(mocks.unhide.mock.calls[0][0]).toMatchObject({ source_id: 'p1' });
		expect(lines()).toHaveLength(1);
	});

	it('says how many files that left a folder stay hidden once the folder is not', async () => {
		mocks.unhide.mockResolvedValue({ still_hidden: 3 });
		await open([source({ source_type: 'folder', source_id: 'd1', source_name: 'harbor' })]);

		button('Unhide')?.click();
		await tick();
		await tick();

		expect(wordsOf(mocks.show.mock.calls[0][0])).toBe(
			'Unhid harbor. 3 files that left harbor are still in Hidden.'
		);
	});

	it('says the same of a library folder, named in words', async () => {
		mocks.unhide.mockResolvedValue({ still_hidden: 1 });
		await open([source({ source_type: 'root', source_id: 'r1', source_name: 'films' })]);

		button('Unhide')?.click();
		await tick();
		await tick();

		const said = mocks.show.mock.calls[0][0];
		expect(wordsOf(said)).toBe('Unhid films. 1 file that left films is still in Hidden.');
		expect(said[1]).toBe('films');
	});

	it('tells the rest of the app the library moved', async () => {
		await open([source(), source({ source_type: 'tag', source_id: 't1', source_name: 'p' })]);

		button('Unhide')?.click();
		await tick();
		await tick();
		flushSync();

		expect(mocks.changed).toHaveBeenCalled();
	});

	it('says so rather than dropping the line when the write fails', async () => {
		mocks.unhide.mockRejectedValue(new Error('refused'));
		await open([source(), source({ source_type: 'tag', source_id: 't1', source_name: 'p' })]);

		button('Unhide')?.click();
		await tick();
		await tick();
		flushSync();

		expect(mocks.show).toHaveBeenCalled();
		expect(lines()).toHaveLength(2);
	});
});

describe('a network', () => {
	it('says how far hiding it reaches, in the words its card says', async () => {
		mocks.loadCounts.mockResolvedValueOnce({ files: 0, sites_within: 2 });
		await open([], { type: 'site', id: 's1', label: 'Northlight Media' });

		expect(mocks.loadCounts).toHaveBeenCalledWith('site', 's1');
		expect(text()).toContain('Includes the 2 Sites within it');
	});
});
