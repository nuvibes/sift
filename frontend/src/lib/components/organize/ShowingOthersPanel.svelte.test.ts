/*
 * Files added to a person that show only other people, as the tab draws them: the folders faces
 * alone filed first, the person's own answer over those, a folder named for the person its own
 * press, and the files still waiting on a face said.
 */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	list: vi.fn(),
	answer: vi.fn(),
	decided: vi.fn(),
	toast: vi.fn()
}));

vi.mock('$lib/search/suggestions.svelte', () => ({
	showingOthers: mocks.list,
	answerShowingOthers: mocks.answer
}));
vi.mock('$lib/organize/organize.svelte', () => ({ decided: mocks.decided }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.toast } }));

import ShowingOthersPanel from './ShowingOthersPanel.svelte';

function folder(at: number, over: Record<string, unknown> = {}) {
	return {
		folder_id: `f-${at}`,
		folder: `Trip ${at}`,
		path: `Pictures/Trip ${at}`,
		files: 2,
		waiting: 0,
		named_for: false,
		...over
	};
}

function person(over: Record<string, unknown> = {}) {
	return {
		person_id: 'p-1',
		person: 'Bryn Calloway',
		files: 4,
		folders: 2,
		waiting: 1,
		rows: [folder(1), folder(2), folder(3, { named_for: true, path: 'Pictures/Bryn Calloway' })],
		art: null,
		cover_asset_id: null,
		cover_upload_id: null,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.list.mockResolvedValue([]);
	mocks.answer.mockResolvedValue({ files: 4, decision_id: 'd-1' });
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	host?.remove();
});

async function draw(): Promise<void> {
	drawn = mount(ShowingOthersPanel, { target: host }) as Record<string, unknown>;
	flushSync();
	await tick();
	await tick();
	flushSync();
}

/** The press, its answer and the list read again. */
async function settled(): Promise<void> {
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

/** The words on screen, however the markup wraps them. */
function said(): string {
	return (host.textContent ?? '').replace(/\s+/g, ' ');
}

function yesButtons(): HTMLButtonElement[] {
	return [...host.querySelectorAll<HTMLButtonElement>('button')].filter((one) =>
		/Yes$/.test(one.textContent?.trim() ?? '')
	);
}

it('says so when nothing waits', async () => {
	await draw();
	expect(said()).toContain('No files showing other people');
});

it('asks about the person over the folders faces alone filed, and says what waits', async () => {
	mocks.list.mockResolvedValue([person()]);
	await draw();

	expect(said()).toContain('Bryn Calloway from 4 files in 2 folders?');
	expect(said()).toContain('1 more has a face with no name yet');
	expect([...host.querySelectorAll('.note')].map((one) => one.textContent?.trim())).toEqual([
		'The folder is named for Bryn Calloway'
	]);
});

it('answers one folder from its row and the person from the card', async () => {
	mocks.list.mockResolvedValue([person()]);
	await draw();

	const yes = yesButtons();
	expect(yes).toHaveLength(4);
	yes[1].click();
	await settled();
	expect(mocks.answer).toHaveBeenLastCalledWith('p-1', 'yes', 'f-1');
	expect(mocks.decided).toHaveBeenCalledTimes(1);

	yesButtons()[0].click();
	await settled();
	expect(mocks.answer).toHaveBeenLastCalledWith('p-1', 'yes', null);
});

it('says an answer over many files has started, with no Undo yet', async () => {
	mocks.list.mockResolvedValue([person()]);
	mocks.answer.mockResolvedValue({ files: 2743, decision_id: '', running: true });
	await draw();

	yesButtons()[0].click();
	await settled();

	expect(mocks.decided).not.toHaveBeenCalled();
	expect(mocks.toast).toHaveBeenLastCalledWith(
		['Removing ', { text: 'Bryn Calloway', kind: 'person', id: 'p-1' }, ' from 2,743 files'],
		{ tone: 'success' }
	);
});

it('offers no answer over the person when every folder is named for them', async () => {
	mocks.list.mockResolvedValue([
		person({ files: 0, folders: 0, waiting: 0, rows: [folder(3, { named_for: true })] })
	]);
	await draw();

	expect(yesButtons()).toHaveLength(1);
	expect(said()).toContain(
		'Each folder here is named for Bryn Calloway, so answer each in its row.'
	);
});
