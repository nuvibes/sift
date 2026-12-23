// SPDX-License-Identifier: AGPL-3.0-or-later
/* Why a control in Change location is greyed, said over the control it is about. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { COPY } from '$lib/settings-ui/Library.search';
import { GREYED } from '$lib/tips/greyed';
import ChangeLocation from './ChangeLocation.svelte';

const BASE = '/library/roots/change-location';
const LAST = { root_ids: ['films', 'clips'], from_start: 'D:\\Old', to_start: 'E:\\New' };
const planned = (id: string) => ({
	root_id: id,
	name: id,
	path: `E:\\New\\${id}`,
	new_path: `D:\\Old\\${id}`
});
const result = (id: string, verdict: string | null) => ({
	root_id: id,
	state: verdict ? 'done' : 'listing',
	verdict,
	said: '',
	folders_listed: 2,
	files_found: 9
});

let drawn: Record<string, unknown> | undefined;
let check: object;

beforeEach(async () => {
	vi.useFakeTimers();
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === `${BASE}/last` ? LAST : check) as never);
	vi.spyOn(api, 'post').mockImplementation((async (path: string) =>
		path === `${BASE}/plan` ? { folders: [planned('films'), planned('clips')] } : check) as never);
	drawn = mount(ChangeLocation, { target: document.body, props: { open: true, from: 'E:\\New' } });
	await settle();
	/* Undoing the last change names both places without pointing at either. */
	button(COPY.undo).click();
	await settle();
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.restoreAllMocks();
});

async function settle(ms = 0): Promise<void> {
	flushSync();
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

function button(label: string): HTMLButtonElement {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => words(one) === label
	);
	if (!found) throw new Error(`no button reading ${label}`);
	return found;
}

const box = (name: string) =>
	document.querySelector<HTMLButtonElement>(`[role="checkbox"][aria-label="${name}"]`)!;

/** What is said while the pointer rests on a greyed control: its name, and why. */
async function why(control: HTMLButtonElement): Promise<string[]> {
	expect(control.disabled).toBe(true);
	const over = control.closest('.wrap')!;
	over.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await settle(500);
	const tip = document.querySelector('[role="tooltip"]');
	const name = words(tip?.querySelector('.heading'));
	const said = [name, words(tip).slice(name.length)];
	over.dispatchEvent(new PointerEvent('pointerleave'));
	await settle();
	return said;
}

async function checkAnswers(...folders: object[]): Promise<void> {
	check = { id: 'c1', state: 'done', folders };
	button(COPY.check).click();
	await settle();
}

it('says a check is running over everything that waits for it', async () => {
	check = { id: 'c1', state: 'running', folders: [result('films', null)] };
	button(COPY.check).click();
	await settle();
	expect(await why(button(COPY.find))).toEqual([COPY.find, GREYED.checkRunning]);
	expect(await why(box('films'))).toEqual(['films', GREYED.checkRunning]);
	expect(await why(button(COPY.change))).toEqual([COPY.change, GREYED.checkRunning]);
});

it('asks for the check first, then for a yes to the files that are missing', async () => {
	expect(await why(button(COPY.change))).toEqual([COPY.change, GREYED.checkFirst]);
	await checkAnswers(result('films', 'some_missing'), result('clips', 'good'));
	expect(await why(button(COPY.change))).toEqual([COPY.change, GREYED.agreeToMissing]);
});

it('says over a refused folder that it cannot change', async () => {
	await checkAnswers(result('films', 'good'), result('clips', 'refused'));
	expect(await why(box('clips'))).toEqual(['clips', GREYED.folderRefused]);
});

it('asks for a tick over Check and Change when no folder is ticked', async () => {
	box('films').click();
	box('clips').click();
	await settle();
	expect(await why(button(COPY.check))).toEqual([COPY.check, GREYED.nothingTicked]);
	expect(await why(button(COPY.change))).toEqual([COPY.change, GREYED.nothingTicked]);
});
