import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { reactiveProps, words as wordsOn } from '$lib/design/testing.svelte';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { Match, Missing } from '$lib/entity/tagger.svelte';
import type { StashBox } from '$lib/settings-ui/stash-boxes.svelte';

const mocks = vi.hoisted(() => ({
	waitingFor: vi.fn(),
	answeredFor: vi.fn(),
	apply: vi.fn(),
	refuse: vi.fn(),
	enrichFiles: vi.fn(),
	shown: vi.fn(),
	undoDecision: vi.fn(),
	boxes: [] as unknown[],
	holder: null as { items: unknown[] } | null,
	labels: [] as { subject: string; key: string; label: string }[]
}));

vi.mock('$lib/entity/tagger.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/tagger.svelte')>()),
	waitingFor: mocks.waitingFor,
	answeredFor: mocks.answeredFor,
	apply: mocks.apply,
	refuse: mocks.refuse
}));

vi.mock('$lib/entity/enrich-many.svelte', () => ({ enrichFiles: mocks.enrichFiles }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.shown } }));
vi.mock('$lib/api/history', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/history')>()),
	undoDecision: mocks.undoDecision
}));

vi.mock('$lib/settings-ui/stash-boxes.svelte', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const holder = reactiveProps({ items: [] as unknown[] });
	mocks.holder = holder;
	return {
		StashBoxes: class {
			get items(): unknown[] {
				return holder.items;
			}
			async load(): Promise<void> {
				holder.items = mocks.boxes;
			}
			follow(): void {}
		}
	};
});

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	class Standing extends real.Fields {
		override of(subject: string): never[] {
			return mocks.labels.filter((one) => one.subject === subject) as never[];
		}
	}
	return { ...real, fields: new Standing() };
});

import FileMatches from './FileMatches.svelte';

const jane: Missing = { name: 'Jane', kind: 'person' };
const neve: Missing = { name: 'Neve', kind: 'tag' };

function box(over: Partial<StashBox> = {}): StashBox {
	return {
		id: 'box-1',
		name: 'StashDB',
		endpoint: 'https://example.invalid/graphql',
		enabled: true,
		has_key: true,
		key_ready: true,
		route: null,
		sites_are: 'site',
		slug: 'stashdb',
		requests_per_minute: 60,
		...over
	};
}

function match(over: Partial<Match> = {}): Match {
	return {
		asset_id: 'a-1',
		box_id: 'box-1',
		box_name: 'StashDB',
		remote_id: 'r-1',
		grade: 'certain',
		state: 'waiting',
		found_at: 1,
		decided_at: null,
		art: null,
		record: {
			source_id: 'box-1',
			source_name: 'StashDB',
			remote_id: 'r-1',
			subject: 'asset',
			name: 'A Clip',
			disambiguation: null,
			image_url: null,
			file_count: 1,
			fields: {},
			confidence: 1
		} as Match['record'],
		changes: [
			{ key: 'title', outcome: 'write', mine: null, theirs: 'A Clip', needs: [], stands: true }
		],
		creates: [],
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
let applied = 0;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.labels = [];
	mocks.boxes = [box()];
	if (mocks.holder) mocks.holder.items = [];
	mocks.waitingFor.mockResolvedValue({ matches: [], total: 0 });
	mocks.answeredFor.mockResolvedValue({ matches: [], total: 0 });
	mocks.apply.mockResolvedValue({ files: 1, fields: 1, created: 0, decision_id: 'd-1' });
	mocks.refuse.mockResolvedValue({ files: 1, fields: 0, created: 0, decision_id: 'd-2' });
	mocks.enrichFiles.mockResolvedValue(null);
	applied = 0;
	vi.useFakeTimers();
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	document.body.innerHTML = '';
	vi.useRealTimers();
});

async function draw(assetId = 'a-1'): Promise<void> {
	drawn = mount(FileMatches, {
		target: host,
		props: { open: true, assetId, onapplied: () => (applied += 1) } as never
	}) as Record<string, unknown>;
	flushSync();
	await vi.advanceTimersByTimeAsync(20_000);
	flushSync();
}

function said(): string {
	return document.body.textContent ?? '';
}

function all(): HTMLButtonElement[] {
	return [...document.body.querySelectorAll('button')];
}

function button(startsWith: string): HTMLButtonElement {
	const found = all().find((one) => wordsOn(one).startsWith(startsWith));
	if (!found) throw new Error(`no button opening "${startsWith}"`);
	return found;
}

function named(startsWith: string): HTMLButtonElement {
	const found = all().find((one) => (one.getAttribute('aria-label') ?? '').startsWith(startsWith));
	if (!found) throw new Error(`no control labelled "${startsWith}"`);
	return found;
}

it('shows what is already waiting without asking a stash-box again', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [match()], total: 1 });

	await draw();

	expect(said()).toContain('A Clip');
	expect(mocks.enrichFiles).not.toHaveBeenCalled();
});

it('queues the per-file job when nothing is waiting yet', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [], total: 0 });

	await draw();

	expect(mocks.enrichFiles).toHaveBeenCalledWith(['a-1'], { quiet: true });
});

it('puts a refusal on the sheet rather than in a toast that slides over it', async () => {
	mocks.enrichFiles.mockResolvedValue('Matching is switched off.');

	await draw();

	expect(said()).toContain('Matching is switched off.');
	expect(mocks.shown).not.toHaveBeenCalled();
});

it('gives up after six looks rather than spinning on a box that is down', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [], total: 0 });

	await draw();

	expect(mocks.waitingFor).toHaveBeenCalledTimes(7);
});

it('stops looking the moment something arrives', async () => {
	mocks.waitingFor
		.mockResolvedValueOnce({ matches: [], total: 0 })
		.mockResolvedValueOnce({ matches: [], total: 0 })
		.mockResolvedValue({ matches: [match()], total: 1 });

	await draw();

	expect(mocks.waitingFor).toHaveBeenCalledTimes(3);
	expect(said()).toContain('A Clip');
});

it('tells a finished question with no answer from one still in flight', async () => {
	await draw();

	expect(said()).toContain('None of your stash-boxes recognized this file');
});

it('says no stash-box is set up at all, which is not a fact about the file', async () => {
	mocks.boxes = [];

	await draw();

	expect(said()).toContain('Stash-box');
});

it('says every box is turned off before it blames the file', async () => {
	mocks.boxes = [box({ enabled: false }), box({ id: 'box-2', enabled: false })];

	await draw();

	expect(said()).toContain('Stash-box');
});

it('names the locked key first, because a key that will not open is not a box switched off', async () => {
	mocks.boxes = [box({ has_key: true, key_ready: false })];

	await draw();

	expect(said()).toContain('locked when Sift restarted');
	expect(said()).toContain('Enter your password in Settings > Stash-boxes');
});

it('counts the locked boxes rather than saying "the one" when there are several', async () => {
	mocks.boxes = [
		box({ has_key: true, key_ready: false }),
		box({ id: 'box-2', has_key: true, key_ready: false })
	];

	await draw();

	expect(said()).toContain('the keys for your 2 stash-boxes locked');
});

it('says a key is missing only when no box that is on has one', async () => {
	mocks.boxes = [box({ has_key: false, key_ready: false })];

	await draw();

	expect(said()).toContain('None of your stash-boxes that are turned on have a key');
});

it('blames nothing when a box could have been asked and simply did not know the file', async () => {
	mocks.boxes = [box()];

	await draw();

	expect(said()).toContain('None of your stash-boxes recognized this file');
	expect(said()).not.toContain('in Settings');
});

it('counts the fields it would write and leaves the disagreements out of that number', async () => {
	mocks.waitingFor.mockResolvedValue({
		matches: [
			match({
				changes: [
					{ key: 'title', outcome: 'write', mine: null, theirs: 'A Clip', needs: [], stands: true },
					{
						key: 'released_on',
						outcome: 'conflict',
						mine: '1990',
						theirs: '1991',
						needs: [],
						stands: true
					}
				]
			})
		],
		total: 1
	});

	await draw();

	expect(said()).toContain('1');
	expect(said()).toContain('field would be saved');
});

it('counts a field that names only new rows once one of them is ticked', async () => {
	const beach: Missing = { name: 'Beach', kind: 'tag' };
	mocks.waitingFor.mockResolvedValue({
		matches: [
			match({
				changes: [
					{ key: 'title', outcome: 'write', mine: null, theirs: 'A Clip', needs: [], stands: true },
					{
						key: 'tags',
						outcome: 'write',
						mine: [],
						theirs: ['Beach'],
						needs: [beach],
						stands: false
					}
				],
				creates: [beach]
			})
		],
		total: 1
	});
	await draw();

	expect(said()).toContain('1 field would be saved');

	named('Create Beach').click();
	flushSync();

	expect(said()).toContain('2 fields would be saved');
});

it('takes a row out of the press without reading the server again', async () => {
	mocks.waitingFor.mockResolvedValue({
		matches: [match(), match({ box_id: 'box-2', box_name: 'PMVStash' })],
		total: 2
	});
	await draw();
	mocks.waitingFor.mockClear();

	named('Leave out').click();
	flushSync();

	button('Apply').click();
	flushSync();
	await tick();

	expect(mocks.apply).toHaveBeenCalledWith([expect.objectContaining({ box_id: 'box-2' })], [], []);
	expect(mocks.waitingFor).not.toHaveBeenCalled();
});

it('will not apply when every row has been taken out', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [match()], total: 1 });
	await draw();

	named('Leave out').click();
	flushSync();

	expect(button('Apply').disabled).toBe(true);
});

it('invents nothing nobody ticked', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [match({ creates: [jane, neve] })], total: 1 });
	await draw();

	button('Apply').click();
	flushSync();
	await tick();

	expect(mocks.apply).toHaveBeenCalledWith([expect.objectContaining({ asset_id: 'a-1' })], [], []);
});

it('sends the names that were ticked, and only those', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [match({ creates: [jane, neve] })], total: 1 });
	await draw();

	named('Create Neve').click();
	flushSync();
	button('Apply').click();
	flushSync();
	await tick();

	expect(mocks.apply).toHaveBeenCalledWith(
		[expect.objectContaining({ asset_id: 'a-1' })],
		[neve],
		[]
	);
});

it('does not create a name whose only row was taken out of the press', async () => {
	mocks.waitingFor.mockResolvedValue({
		matches: [
			match({ creates: [jane] }),
			match({ box_id: 'box-2', box_name: 'PMVStash', creates: [neve] })
		],
		total: 2
	});
	await draw();

	named('Create Jane').click();
	flushSync();
	named('Leave out').click();
	flushSync();
	button('Apply').click();
	flushSync();
	await tick();

	expect(mocks.apply).toHaveBeenCalledWith([expect.objectContaining({ box_id: 'box-2' })], [], []);
});

it('sends the answers to the disagreements, addressed to the rows they were shown on', async () => {
	mocks.waitingFor.mockResolvedValue({
		matches: [
			match({
				changes: [
					{
						key: 'released_on',
						outcome: 'conflict',
						mine: '1990',
						theirs: '1991',
						needs: [],
						stands: true
					}
				]
			})
		],
		total: 1
	});
	await draw();

	named('Use 1991').click();
	flushSync();
	button('Apply').click();
	flushSync();
	await tick();

	expect(mocks.apply).toHaveBeenCalledWith(
		[expect.objectContaining({ asset_id: 'a-1' })],
		[],
		[{ asset_id: 'a-1', box_id: 'box-1', key: 'released_on', take: 'theirs' }]
	);
});

it('tells the screen behind it that something was written', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [match()], total: 1 });
	await draw();

	button('Apply').click();
	flushSync();
	await tick();
	await tick();

	expect(applied).toBe(1);
	expect(mocks.shown).toHaveBeenCalledWith('Saved one detail to the file', { tone: 'success' });
});

it('says what went wrong on the sheet when the write is refused', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [match()], total: 1 });
	mocks.apply.mockRejectedValue(new Error('no'));
	await draw();

	button('Apply').click();
	flushSync();
	await tick();
	await tick();

	expect(said()).toContain("Sift couldn't save those details. Try again.");
});

it('refuses every row it was shown, not only the ones still ticked', async () => {
	mocks.waitingFor.mockResolvedValue({
		matches: [match(), match({ box_id: 'box-2', box_name: 'PMVStash' })],
		total: 2
	});
	await draw();

	named('Leave out').click();
	flushSync();
	button('Discard').click();
	flushSync();
	await tick();

	expect(mocks.refuse).toHaveBeenCalledWith([
		expect.objectContaining({ box_id: 'box-1' }),
		expect.objectContaining({ box_id: 'box-2' })
	]);
});

it('says what went wrong on the sheet when the refusal is refused', async () => {
	mocks.waitingFor.mockResolvedValue({ matches: [match()], total: 1 });
	mocks.refuse.mockRejectedValue(new Error('no'));
	await draw();

	button('Discard').click();
	flushSync();
	await tick();
	await tick();

	expect(said()).toContain("Sift couldn't discard that match.");
});

it('offers no answers at all while there is nothing to answer about', async () => {
	await draw();

	expect(all().some((one) => (one.textContent ?? '').includes('Apply'))).toBe(false);
});

it('says what a box already matched and applied, never that nothing recognized the file', async () => {
	mocks.answeredFor.mockResolvedValue({
		matches: [match({ box_name: 'FansDB', state: 'applied', decided_at: 1_700_000_000 })],
		total: 1
	});

	await draw();

	expect(said()).toContain('FansDB matched A Clip. Applied');
	expect(said()).not.toContain('None of your stash-boxes recognized this file');
	expect(mocks.enrichFiles, 'asked a box to learn what was already known').not.toHaveBeenCalled();

	button('Identify again').click();
	await vi.advanceTimersByTimeAsync(20_000);
	flushSync();

	expect(mocks.enrichFiles).toHaveBeenCalledWith(['a-1'], { quiet: true, again: true });
	expect(said()).toContain("Sift looked this file up again and didn't find anything new.");
});

it("discards an answer already applied with the waiting answer's own press, and offers its Undo", async () => {
	const applied_ = match({ box_name: 'FansDB', state: 'applied', decided_at: 1_700_000_000 });
	mocks.answeredFor.mockResolvedValue({ matches: [applied_], total: 1 });
	mocks.undoDecision.mockResolvedValue({});

	await draw();
	button('Discard').click();
	await vi.advanceTimersByTimeAsync(0);
	flushSync();

	expect(mocks.refuse).toHaveBeenCalledWith([applied_]);
	expect(applied, 'the screen behind was not told').toBeGreaterThan(0);
	const [message, options] = mocks.shown.mock.calls.at(-1) as [
		string,
		{ action?: { run: () => void } }
	];
	expect(message).toBe('Discarded. Sift removed the details FansDB added to this file.');
	options.action?.run();
	await vi.advanceTimersByTimeAsync(0);
	expect(mocks.undoDecision).toHaveBeenCalledWith('d-2');
});

it('offers no Discard beside an answer already discarded', async () => {
	mocks.answeredFor.mockResolvedValue({
		matches: [match({ box_name: 'FansDB', state: 'refused', decided_at: 1_700_000_000 })],
		total: 1
	});

	await draw();

	expect(all().some((one) => wordsOn(one).startsWith('Discard'))).toBe(false);
});

it("never lists one file's matches on the sheet of the next", async () => {
	const landing: Record<string, (held: { matches: Match[] }) => void> = {};
	mocks.waitingFor.mockImplementation(
		(file: string) =>
			new Promise((land: (held: { matches: Match[] }) => void) => (landing[file] = land))
	);
	const props = reactiveProps({ open: true, assetId: 'a-1' });
	drawn = mount(FileMatches, { target: host, props }) as Record<string, unknown>;
	const settle = async () => {
		for (let turn = 0; turn < 10; turn += 1) {
			await Promise.resolve();
			flushSync();
		}
	};
	await settle();
	props.assetId = 'a-2';
	await settle();
	landing['a-2']({
		matches: [match({ asset_id: 'a-2', record: { ...match().record, name: 'Pier' } })]
	});
	await settle();
	landing['a-1']({ matches: [match({ record: { ...match().record, name: 'Dusk' } })] });
	await settle();
	expect(wordsOn(document.body)).toContain('Pier');
	expect(wordsOn(document.body)).not.toContain('Dusk');
});
