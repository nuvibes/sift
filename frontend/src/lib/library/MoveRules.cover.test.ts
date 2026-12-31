// SPDX-License-Identifier: AGPL-3.0-or-later
/* A rule set to its end: when its files go, a refusal said in the sheet, and a folder to move to
   that is not in the library yet. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { bridge } from '$lib/bridge';
import { words } from '$lib/design/testing.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { GREYED } from '$lib/tips/greyed';
import { pressWithMouse } from '../../test-setup';
import { MOVE_COPY } from './move-rules.svelte';
import MoveRules from './MoveRules.svelte';

const FROM = 'C:\\Fast';
const TO = 'D:\\Shelf';
const rule = (id: string) => ({
	id,
	folder_id: `f-${id}`,
	path: `C:\\Fast\\${id}`,
	target_folder_id: 'f2',
	target_path: TO,
	timing: 'finished',
	checked: true,
	said: null,
	waiting: false
});
/* The two library folders, or the inside of one of them. */
function listing(path = '') {
	const top = [
		{ name: 'Fast', path: FROM },
		{ name: 'Shelf', path: TO }
	];
	return {
		entries: path ? [] : top,
		breadcrumb: top.filter((one) => one.path === path),
		path,
		file_count: 0,
		nothing_granted: false,
		writable: true,
		read_only_mount: false,
		files: []
	};
}
const OUTSIDE = new ApiError(409, 'refused', "That folder isn't in your library.", 'target_path');

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');
const put = vi.spyOn(api, 'put');
const show = vi.spyOn(toasts, 'show');
let drawn: Record<string, unknown> | undefined;
let rules: ReturnType<typeof rule>[];

const sheet = () => document.querySelector<HTMLElement>('.move-rule-sheet');
const step = () => words(sheet()?.querySelector('#move-rule-picker'));
const button = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);

async function until(check: () => void): Promise<void> {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

async function press(label: string): Promise<void> {
	await until(() => expect(button(label)?.disabled, `${label} can't be pressed`).toBe(false));
	button(label)!.click();
	flushSync();
}

async function pick(name: string): Promise<void> {
	await until(() => {
		const entry = [...(sheet()?.querySelectorAll<HTMLElement>('.entry') ?? [])].find((one) =>
			words(one).includes(name)
		);
		if (!entry) throw new Error(`no ${name} to pick`);
		entry.click();
	});
	flushSync();
}

/** The sheet's press back a step; the list's Back goes up a folder. */
function backAStep(): void {
	[...sheet()!.querySelectorAll<HTMLButtonElement>('.buttons button')]
		.find((one) => words(one) === MOVE_COPY.back)!
		.click();
	flushSync();
}

/** The folder the sheet's picker stands in, once it has opened. */
function standing(): string {
	expect(sheet()!.querySelector('[aria-busy="true"]')).toBeNull();
	return words(sheet()!.querySelector('.crumbs [aria-current]'));
}

/** To the second step, with the folder to move to picked. */
async function chooseBoth(): Promise<void> {
	await press(MOVE_COPY.add);
	await pick('Fast');
	await press(MOVE_COPY.next);
	await until(() => expect(step()).toBe(MOVE_COPY.to));
	await until(() => expect(sheet()!.querySelector('[aria-busy="true"]')).toBeNull());
	await pick('Shelf');
}

async function draw(): Promise<void> {
	drawn = mount(MoveRules, { target: document.body }) as Record<string, unknown>;
	await until(() => expect(document.body.textContent).toContain(rules[0].path));
}

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { configurable: true, value: () => false });
		}
	}
	rules = [rule('incoming')];
	get
		.mockReset()
		.mockImplementation(async (path: string, init?: { query?: { path?: string } }) =>
			path === '/organize/rules' ? { rules } : listing(init?.query?.path)
		);
	post.mockReset().mockResolvedValue({ queued: 1 });
	put.mockReset().mockResolvedValue(rules[0]);
	show.mockReset().mockReturnValue(0);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

/** What a greyed press says for itself with the pointer over it. */
async function whyGreyed(label: string): Promise<void> {
	await until(() => expect(button(label)?.disabled).toBe(true));
	button(label)!.parentElement!.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await until(() => {
		const bubble = document.querySelector('[role="tooltip"]');
		expect(words(bubble?.querySelector('.heading'))).toBe(label);
		expect(words(bubble)).toContain(GREYED.noFolder);
	});
}

describe('moving every rule at once', () => {
	it('is offered over several rules, and says the move was queued', async () => {
		rules = [rule('incoming'), rule('phone')];
		await draw();
		await press(MOVE_COPY.moveAll);
		expect(post).toHaveBeenCalledExactlyOnceWith('/organize/rules/move', { query: {} });
		await until(() =>
			expect(show).toHaveBeenCalledExactlyOnceWith(MOVE_COPY.queued, { tone: 'success' })
		);
	});

	it('is not offered over one', async () => {
		await draw();
		expect(button(MOVE_COPY.moveAll)).toBeUndefined();
	});

	it('says why when the server refuses', async () => {
		rules = [rule('incoming'), rule('phone')];
		post.mockRejectedValue(new ApiError(409, 'refused', 'Every task is paused.'));
		await draw();
		await press(MOVE_COPY.moveAll);
		await until(() =>
			expect(show).toHaveBeenCalledExactlyOnceWith('Every task is paused.', { tone: 'error' })
		);
	});
});

describe('setting a rule', () => {
	it('sends when its files go and whether copies are checked, then shuts', async () => {
		await draw();
		await chooseBoth();
		pressWithMouse(sheet()!.querySelector('.ui-select'));
		await until(() => expect(document.querySelector('.ui-select-item')).not.toBeNull());
		pressWithMouse(
			[...document.querySelectorAll('.ui-select-item')].find(
				(one) => words(one) === 'Only when you start the move'
			)
		);
		flushSync();
		sheet()!.querySelector<HTMLElement>('[role="switch"]')!.click();
		flushSync();
		await press(MOVE_COPY.save);
		expect(put).toHaveBeenCalledExactlyOnceWith('/organize/rules', {
			body: { folder_path: FROM, target_path: TO, timing: 'pressed', checked: false }
		});
		await until(() => expect(sheet()).toBeNull());
	});

	it('goes back to the folder its files come from', async () => {
		await draw();
		await chooseBoth();
		backAStep();
		expect(step()).toBe(MOVE_COPY.from);
		expect(put).not.toHaveBeenCalled();
	});

	it('stands each step where it was left, and saves the source the sheet showed', async () => {
		await draw();
		await chooseBoth();
		await until(() => expect(standing()).toBe('Shelf'));
		backAStep();
		await until(() => expect(standing()).toBe('Fast'));
		await press(MOVE_COPY.next);
		await until(() => expect(step()).toBe(MOVE_COPY.to));
		await until(() => expect(standing()).toBe('Shelf'));
		await press(MOVE_COPY.save);
		expect(put).toHaveBeenCalledExactlyOnceWith('/organize/rules', {
			body: { folder_path: FROM, target_path: TO, timing: 'finished', checked: true }
		});
	});

	it('opens the second step afresh when its folder is now the source', async () => {
		await draw();
		await chooseBoth();
		await until(() => expect(standing()).toBe('Shelf'));
		backAStep();
		await until(() => expect(standing()).toBe('Fast'));
		sheet()!.querySelector<HTMLElement>('.entry.up')!.click();
		await pick('Shelf');
		await until(() => expect(standing()).toBe('Shelf'));
		await press(MOVE_COPY.next);
		await until(() => expect(step()).toBe(MOVE_COPY.to));
		await until(() => expect(standing()).toBe(''));
		expect(button(MOVE_COPY.save)!.disabled).toBe(true);
	});

	it('chooses nothing in place of a source that no longer opens, and says why', async () => {
		await draw();
		await chooseBoth();
		await until(() => expect(standing()).toBe('Shelf'));
		get.mockImplementation(async (path: string, init?: { query?: { path?: string } }) => {
			if (path === '/organize/rules') return { rules };
			if (init?.query?.path === FROM) throw new ApiError(404, 'x', "That folder isn't there.");
			return listing(init?.query?.path);
		});
		backAStep();
		await until(() => expect(words(sheet())).toContain("That folder isn't there."));
		await until(() => expect(standing()).toBe(''));
		expect(button(MOVE_COPY.next)!.disabled).toBe(true);
	});

	it('names the press back a step apart from the one up a folder', async () => {
		await draw();
		await chooseBoth();
		expect(words(sheet()!.querySelector('.entry.up'))).toContain('Back');
		const foot = [...sheet()!.querySelectorAll('.buttons button')].map((one) => words(one));
		expect(foot).toEqual(['Back to the origin folder', 'Save']);
	});

	it('takes both folders from the dialog of the desktop app', async () => {
		vi.spyOn(bridge, 'canChooseFolder').mockReturnValue(true);
		const choose = vi
			.spyOn(bridge, 'chooseFolder')
			.mockResolvedValueOnce(FROM)
			.mockResolvedValueOnce(TO);
		await draw();
		await press(MOVE_COPY.add);
		const explore = () =>
			[...sheet()!.querySelectorAll('button')].find((one) =>
				words(one).startsWith('Choose in Explorer')
			)!;
		await until(() => expect(explore()).toBeDefined());
		explore().click();
		await until(() => expect(step()).toBe(MOVE_COPY.to));
		explore().click();
		await until(() => expect(put).toHaveBeenCalledTimes(1));
		expect(put.mock.calls[0][1]).toEqual({
			body: { folder_path: FROM, target_path: TO, timing: 'finished', checked: true }
		});
		expect(choose).toHaveBeenCalledTimes(2);
		vi.mocked(bridge.canChooseFolder).mockRestore();
		choose.mockRestore();
	});
});

describe('a folder to move to that is not in the library', () => {
	const alert = () => words(sheet()?.querySelector('[role="alert"]'));

	it('is offered to be added once the rule is refused for it, and the rule is then saved', async () => {
		put.mockRejectedValueOnce(OUTSIDE);
		await draw();
		await chooseBoth();
		expect(button(MOVE_COPY.addTarget)).toBeUndefined();
		await press(MOVE_COPY.save);
		await until(() => expect(alert()).toBe("That folder isn't in your library."));

		await press(MOVE_COPY.addTarget);
		await until(() => expect(sheet()).toBeNull());
		expect(post).toHaveBeenCalledWith('/library/roots', {
			body: { abs_path: TO, scan: true }
		});
		expect(put).toHaveBeenCalledTimes(2);
		expect(put.mock.calls[1]).toEqual(put.mock.calls[0]);
	});

	it('leaves the sheet open, saying why, when it cannot be added', async () => {
		put.mockRejectedValueOnce(OUTSIDE);
		post.mockRejectedValue(new ApiError(403, 'refused', "Sift can't read that folder."));
		await draw();
		await chooseBoth();
		await press(MOVE_COPY.save);
		await press(MOVE_COPY.addTarget);
		await until(() => expect(alert()).toBe("Sift can't read that folder."));
		expect(put).toHaveBeenCalledTimes(1);
	});

	it('is not offered, nor the refusal kept, once the folder to move from is chosen again', async () => {
		put.mockRejectedValueOnce(OUTSIDE);
		await draw();
		await chooseBoth();
		await press(MOVE_COPY.save);
		await until(() => expect(button(MOVE_COPY.addTarget)).toBeDefined());
		backAStep();
		await until(() => expect(step()).toBe(MOVE_COPY.from));
		await until(() => expect(standing()).toBe('Fast'));
		sheet()!.querySelector<HTMLElement>('.entry.up')!.click();
		await pick('Fast');
		await press(MOVE_COPY.next);
		await until(() => expect(step()).toBe(MOVE_COPY.to));
		expect(button(MOVE_COPY.addTarget)).toBeUndefined();
		expect(sheet()!.querySelector('[role="alert"]')).toBeNull();
	});

	it('says to pick a folder first when nothing is picked to be added', async () => {
		put.mockRejectedValueOnce(OUTSIDE);
		await draw();
		await chooseBoth();
		await press(MOVE_COPY.save);
		await until(() => expect(button(MOVE_COPY.addTarget)).toBeDefined());
		sheet()!.querySelector<HTMLElement>('.entry.up')!.click();
		await whyGreyed(MOVE_COPY.addTarget);
	});
});

describe('a step with no folder picked', () => {
	it('says so on Next, before a folder to move from is picked', async () => {
		await draw();
		await press(MOVE_COPY.add);
		await until(() => expect(step()).toBe(MOVE_COPY.from));
		await whyGreyed(MOVE_COPY.next);
	});

	it('says so on the press that saves, before a folder to move to is picked', async () => {
		await draw();
		await press(MOVE_COPY.add);
		await pick('Fast');
		await press(MOVE_COPY.next);
		await until(() => expect(step()).toBe(MOVE_COPY.to));
		await whyGreyed(MOVE_COPY.save);
		expect(put).not.toHaveBeenCalled();
	});
});

it('says whom a rule shows files to, on its row and in the sheet before it is saved', async () => {
	const someones = { yours: false, someones: true, guests: [] };
	rules = [{ ...rule('incoming'), into_sight: someones } as (typeof rules)[number]];
	post.mockResolvedValue({ yours: true, someones: false, guests: [] });
	await draw();
	expect(document.body.textContent?.replace(/\s+/g, ' ')).toContain(
		'Files another User hid will be visible to them'
	);
	await chooseBoth();
	await until(() =>
		expect(sheet()!.textContent?.replace(/\s+/g, ' ')).toContain(
			"Your hidden files will be visible on Browse after they move, because the new folder isn't hidden"
		)
	);
	expect(post.mock.calls.at(-1)).toEqual([
		'/organize/rules/into-sight',
		{ body: { folder_path: FROM, target_path: TO } }
	]);
});
