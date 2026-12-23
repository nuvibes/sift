// SPDX-License-Identifier: AGPL-3.0-or-later
/* The question before a person comes off a file: her faces in it are said by count and by name, and
 * only where there are any, from the cross and from the menu alike. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const remembered = vi.hoisted(() => ({ skipped: false }));
vi.mock('$lib/shell/interface-state.svelte', async (original) => ({
	...(await original<typeof import('$lib/shell/interface-state.svelte')>()),
	chipRemoveSkipped: () => remembered.skipped,
	recallInterfaceState: async () => undefined
}));

import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import chipSource from './common/Chip.svelte?raw';
import FileBandRows from './FileBandRows.svelte';
import { FileBand } from './file-band.svelte';
import { session } from '$lib/shell/session.svelte';
import { noServerAt } from '../../test-setup';

noServerAt('/api/settings/interface');

const WHO = 'Ada Lovelace';
let shown: ReturnType<typeof mount> | null = null;

beforeEach(() => {
	session.viewer = { role: 'admin' } as typeof session.viewer;
});

afterEach(() => {
	if (shown) unmount(shown);
	shown = null;
	session.viewer = undefined;
	document.body.innerHTML = '';
});

function rows(faces: number, name?: string): { band: FileBand; host: HTMLElement } {
	const band = new FileBand(() => 'f1');
	band.people = [{ id: 'p1', name: WHO, named_faces: faces }];
	vi.spyOn(band, 'detach').mockResolvedValue();
	const host = document.createElement('div');
	document.body.append(host);
	shown = mount(FileBandRows, { target: host, props: { band, fileId: 'f1', name } });
	flushSync();
	return { band, host };
}

const question = () => document.querySelector('[role="alertdialog"]')?.textContent ?? '';

function cross(host: HTMLElement): void {
	host.querySelector<HTMLButtonElement>(`[aria-label="Remove ${WHO} from this file"]`)?.click();
	flushSync();
}

it.each([
	[0, ''],
	[1, `This also clears the name from 1 face of ${WHO} in this file.`],
	[3, `This also clears the name from 3 faces of ${WHO} in this file.`]
])('says what goes with %i faces before anything is pressed', (faces, says) => {
	const { band, host } = rows(faces);

	cross(host);

	expect(question()).toContain(`Remove ${WHO} from this file?`);
	expect(question()).toContain('Nothing is deleted and the file stays where it is.');
	expect(question()).toContain(says);
	expect(question().includes('clears the name')).toBe(faces > 0);
	expect(band.detach).not.toHaveBeenCalled();
});

it('says what each kind of thing is, where its name alone would not', () => {
	const { band, host } = rows(0, 'pier.mp4');
	const one = { id: 'x1', name: 'Marram' };
	band.partOf = (['collection', 'photo_set', 'song'] as const).map((kind) => ({ kind, ...one }));
	band.tags = [one];
	band.filings = [
		{ username_id: 'u1', username: 'ada', site_id: 's1', site: 'Another Studio' } as never
	];
	flushSync();

	const asked = [...host.querySelectorAll<HTMLButtonElement>('.remove')].slice(1).map((one) => {
		one.click();
		flushSync();
		const sheets = document.querySelectorAll('[role="alertdialog"] .title');
		return sheets[sheets.length - 1].textContent;
	});

	expect(asked).toEqual([
		'Remove ada on Another Studio from pier.mp4?',
		'Remove the Collection Marram from pier.mp4?',
		'Remove the Photo Set Marram from pier.mp4?',
		'Remove the tag Marram from pier.mp4?',
		'Remove the song Marram from pier.mp4?'
	]);
});

it('keeps what the question is about close under it, and the room above its buttons', () => {
	cross(rows(3).host);
	const sheet = document.querySelector('[role="alertdialog"]') as HTMLElement;
	const subject = sheet.querySelector('.subject') as HTMLElement;
	applyStyles(chipSource, subject);

	expect(getComputedStyle(subject).marginBlockEnd).toBe('var(--space-5)');
	for (const above of ['.consequence', '.also']) {
		const room = getComputedStyle(sheet.querySelector(above) as HTMLElement);
		expect(room.marginBlockEnd, above).toBe('var(--space-3)');
	}
	removeStyles();
});

it('names the file it comes off, a long name cut in its middle, and says the title once', () => {
	const long = `harbor-${'b'.repeat(60)}-end.mp4`;
	const { host } = rows(1, long);

	cross(host);

	const [title] = document.querySelectorAll('[role="alertdialog"] .title');
	expect(title.textContent).toBe(`Remove ${WHO} from harbor-${'b'.repeat(14)}\u2026bb-end.mp4?`);
	expect(question().split(`Remove ${WHO}`)).toHaveLength(2);
});

it.each([
	[0, false],
	[2, true]
])("asks with %i faces even after Don't ask again: %s", (faces, asks) => {
	remembered.skipped = true;
	const { band, host } = rows(faces);

	cross(host);

	expect(question() !== '').toBe(asks);
	expect(question().includes("Don't ask again")).toBe(false);
	expect(vi.mocked(band.detach).mock.calls.length).toBe(asks ? 0 : 1);
	remembered.skipped = false;
});

it('removes the person once the question is answered', () => {
	const { band, host } = rows(1);
	cross(host);

	[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
		.find((one) => one.textContent?.trim() === 'Remove')
		?.click();
	flushSync();

	expect(band.detach).toHaveBeenCalledWith(expect.objectContaining({ id: 'p1', name: WHO }));
});

it('asks the same question from the menu', async () => {
	const { band, host } = rows(1);
	host
		.querySelector('a[href*="/people/"]')
		?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	const item = await vi.waitFor(() => {
		flushSync();
		const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
			one.textContent?.includes('Remove person')
		);
		if (!found) throw new Error('the menu is not open');
		return found;
	});

	item.click();
	flushSync();

	await vi.waitFor(() => expect(question()).toContain(`1 face of ${WHO} in this file`));
	expect(band.detach).not.toHaveBeenCalled();
});
