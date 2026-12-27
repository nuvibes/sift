/* Changing one library folder's own import settings: what each answer sends, and what the folder's
 * row says afterwards. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { pressWithMouse } from '../../test-setup';
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import ImportingFolders from './ImportingFolders.svelte';
import { COPY } from './ImportingFolders.search';

const mocks = vi.hoisted(() => ({ fetch: vi.fn(), set: vi.fn(), show: vi.fn() }));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/library/importing', async (original) => ({
	...(await original<typeof import('$lib/library/importing')>()),
	fetchFolderAnswers: mocks.fetch,
	setFolderAnswers: mocks.set
}));

const PREVIEWS = 'performance.generate_previews';
const MUSIC = 'music.fingerprint';
const LABELS = { [PREVIEWS]: 'Hover previews', [MUSIC]: 'Read songs' };

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

/** Draw one folder with these answers, its page open. */
async function open(answers: Record<string, boolean>) {
	mocks.fetch.mockResolvedValue({
		folders: [{ root_id: 'root-1', name: 'Holiday', answers }],
		keys: [PREVIEWS, MUSIC],
		labels: LABELS
	});
	drawn = [
		mount(ImportingFolders, { target: host }),
		mount(DrilldownPage, { target: host, props: { behind: 'Folders' } })
	];
	await settle();
	host.querySelector<HTMLElement>(`[aria-label="${COPY.editNamed('Holiday')}"]`)?.click();
	await settle();
}

const chooser = (label: string) => host.querySelector(`.ui-select[aria-label="${label}"]`);

async function pick(label: string, answer: string) {
	pressWithMouse(chooser(label));
	await settle();
	pressWithMouse(
		[...document.querySelectorAll('.ui-select-item')].find(
			(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === answer
		)
	);
	await settle();
}

const row = () => document.getElementById('importing.folders')?.closest('.group')?.textContent;

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	for (const one of drawn) unmount(one);
	drawn = [];
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

it.each([
	[COPY.on, true, 'On: Hover previews.'],
	[COPY.off, false, 'Off: Hover previews.']
])('answers %s for one folder, and its row says so', async (answer, sent, said) => {
	mocks.set.mockResolvedValue({
		root_id: 'root-1',
		name: 'Holiday',
		answers: { [PREVIEWS]: sent }
	});
	await open({});
	expect(chooser('Hover previews')?.textContent).toContain(COPY.follow);

	await pick('Hover previews', answer);

	expect(mocks.set).toHaveBeenCalledExactlyOnceWith('root-1', { [PREVIEWS]: sent });
	expect(chooser('Hover previews')?.textContent).toContain(answer);
	expect(row()).toContain(said);
	expect(mocks.show).not.toHaveBeenCalled();
});

it('goes back to Default by taking the answer away, leaving the other ones', async () => {
	mocks.set.mockResolvedValue({ root_id: 'root-1', name: 'Holiday', answers: { [MUSIC]: true } });
	await open({ [PREVIEWS]: false, [MUSIC]: true });

	await pick('Hover previews', COPY.follow);

	expect(mocks.set).toHaveBeenCalledExactlyOnceWith('root-1', { [PREVIEWS]: null });
	expect(chooser('Hover previews')?.textContent).toContain(COPY.follow);
	expect(row()).toContain('On: Read songs.');
	expect(row()).not.toContain('Hover previews');
});

it('shows a choice before it is saved, and puts it back when it is refused', async () => {
	let refuse = (_error: Error) => {};
	mocks.set.mockReturnValue(new Promise((_resolve, reject) => (refuse = reject)));
	await open({ [PREVIEWS]: false });

	await pick('Hover previews', COPY.on);
	expect(chooser('Hover previews')?.textContent).toContain(COPY.on);

	refuse(new ApiError(409, 'Conflict', 'That folder was removed.'));
	await settle();
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith('That folder was removed.', {
		tone: 'error',
		failure: expect.anything()
	});
	expect(chooser('Hover previews')?.textContent).toContain(COPY.off);
	expect(row()).toContain('Off: Hover previews.');
});
