import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { MoveRules as Rules } from './move-rules.svelte';
import MoveRules from './MoveRules.svelte';

const RULE = {
	id: 'r1',
	folder_id: 'f1',
	path: 'C:\\Fast\\Incoming',
	target_folder_id: 'f2',
	target_path: '\\\\nas\\Stash',
	timing: 'pressed',
	said: "The folder to move to isn't answering. Sift will try again by itself.",
	waiting: true
};

let mounted: Record<string, unknown> | null = null;
let post: ReturnType<typeof vi.spyOn>;
let del: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
	vi.spyOn(api, 'get').mockImplementation(async (path: string) =>
		path === '/organize/rules' ? { rules: [RULE] } : null
	);
	post = vi.spyOn(api, 'post').mockResolvedValue({ queued: 1 });
	del = vi.spyOn(api, 'del').mockResolvedValue(undefined);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function drawn(): Promise<string> {
	mounted = mount(MoveRules, { target: document.body });
	await vi.waitFor(() => {
		flushSync();
		expect(document.body.textContent).toContain(RULE.path);
	});
	return document.body.textContent ?? '';
}

function press(words: string) {
	const button = [...document.querySelectorAll('button')].find((one) =>
		one.textContent?.trim().endsWith(words)
	);
	button!.click();
}

it('says where each rule sends its files, when, and why it is waiting', async () => {
	const said = await drawn();
	expect(said).toContain('To \\\\nas\\Stash \u2014 only when you ask.');
	expect(said).toContain(RULE.said);
	expect(said).toContain("can't be held back");
	expect(said).toContain('An archive moves as one file');
});

it("opens the sheet on what the step asks, in the shared help's ink, the caveats folded", async () => {
	await drawn();
	press('Add a rule');
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.move-rule-sheet')).not.toBeNull();
	});
	const sheet = document.querySelector('.move-rule-sheet')!;
	expect(sheet.querySelector('.consequence')).toBeNull();
	expect(sheet.querySelector('#move-rule-picker')!.textContent).toContain(
		'Folder whose files move'
	);
	expect(sheet.querySelector('#move-rule-help')!.classList.contains('quiet')).toBe(true);
	const more = [...sheet.querySelectorAll('details.more')].find((one) =>
		one.textContent?.includes("can't be held back")
	);
	expect(more).toBeDefined();
});

it('moves one rule now, and takes a rule away', async () => {
	await drawn();
	press('Move now');
	await vi.waitFor(() =>
		expect(post).toHaveBeenCalledWith('/organize/rules/move', { query: { rule_id: 'r1' } })
	);
	press('Remove');
	await vi.waitFor(() => expect(del).toHaveBeenCalledWith('/organize/rules/r1'));
});

it('offers to add a folder to move to that is not in the library, then saves the rule', async () => {
	const outside = new ApiError(409, 'refused', "That folder isn't in your library.", 'target_path');
	const put = vi.spyOn(api, 'put').mockRejectedValueOnce(outside).mockResolvedValueOnce(RULE);
	const rules = new Rules();

	expect(await rules.put('C:\\Fast', '\\\\nas\\Stash', 'finished')).toBe(
		"That folder isn't in your library."
	);
	expect(rules.targetOutside).toBe(true);

	expect(await rules.addTargetAndPut('C:\\Fast', '\\\\nas\\Stash', 'finished')).toBeNull();
	expect(post).toHaveBeenCalledWith('/library/roots', {
		body: { abs_path: '\\\\nas\\Stash', scan: true }
	});
	expect(put).toHaveBeenCalledTimes(2);
	expect(rules.targetOutside).toBe(false);
});

it('offers nothing to add when the refusal is about something else', async () => {
	vi.spyOn(api, 'put').mockRejectedValueOnce(new ApiError(409, 'refused', 'Moves twice.'));
	const rules = new Rules();

	expect(await rules.put('C:\\Fast', 'C:\\Fast\\in', 'finished')).toBe('Moves twice.');
	expect(rules.targetOutside).toBe(false);
});

it('marks a rule whose copies are not checked, and leaves a checked one unmarked', async () => {
	expect(await drawn()).not.toContain('copies not checked');
	unmount(mounted!);
	mounted = null;
	vi.spyOn(api, 'get').mockImplementation(async (path: string) =>
		path === '/organize/rules' ? { rules: [{ ...RULE, checked: false }] } : null
	);
	expect(await drawn()).toContain(
		'To \\\\nas\\Stash \u2014 only when you ask, copies not checked.'
	);
});

it('sends the check as chosen, on unless turned off', async () => {
	const put = vi.spyOn(api, 'put').mockResolvedValue(RULE);
	const rules = new Rules();
	await rules.put('C:\\Fast', '\\\\nas\\Stash', 'finished');
	await rules.put('C:\\Fast', '\\\\nas\\Stash', 'finished', false);
	expect(
		put.mock.calls.map((call) => (call[1] as { body: { checked: boolean } }).body.checked)
	).toEqual([true, false]);
});
