import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { MOVE_COPY, MoveRules as Rules } from './move-rules.svelte';
import { PICK_A_FOLDER } from './picker.svelte';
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
	expect(said).toContain('To \\\\nas\\Stash, only when you start the move.');
	expect(said).toContain(RULE.said);
	expect(said).toContain('Each file moves as soon as Sift is done importing and processing it');
	expect(said).toContain(
		'A .zip file moves as one file after Sift finishes every picture inside it'
	);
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
	expect(sheet.querySelector('#move-rule-picker')!.textContent).toContain('Origin folder');
	expect(sheet.querySelector('#move-rule-help')!.classList.contains('quiet')).toBe(true);
	const more = [...sheet.querySelectorAll('details.more')].find((one) =>
		one.textContent?.includes('Each file moves as soon as')
	);
	expect(more).toBeDefined();
	expect(more!.textContent).toContain(MOVE_COPY.kept);
});

it.each([
	[{ path: '' }, 'A folder no longer in your library', MOVE_COPY.goneFrom],
	[{ target_path: '' }, RULE.path, MOVE_COPY.goneTo],
	[{ path: '', target_path: '' }, 'A folder no longer in your library', MOVE_COPY.goneBoth]
])(
	'says a rule whose folder left the library moves nothing, and offers to remove it: %o',
	async (gone, name, why) => {
		vi.spyOn(api, 'get').mockResolvedValue({ rules: [{ ...RULE, ...gone }] });
		mounted = mount(MoveRules, { target: document.body });
		await vi.waitFor(() => {
			flushSync();
			expect(document.body.textContent).toContain(why);
		});
		const said = document.body.textContent ?? '';
		expect(said).toContain(name);
		expect(said).not.toContain('To ,');
		expect(said).not.toContain(RULE.said);
		expect(said).not.toContain('Move now');
		press('Remove');
		await vi.waitFor(() => expect(del).toHaveBeenCalledWith('/organize/rules/r1'));
	}
);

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
		'To \\\\nas\\Stash, only when you start the move, copies not checked.'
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

/* The listing the picker walks: two library folders at the top, one folder inside each. */
function listing(path?: string) {
	const top = [
		{ name: 'Fast', path: 'C:\\Fast' },
		{ name: 'Stash', path: '\\\\nas\\Stash' }
	];
	const inTop = top.filter((one) => path?.startsWith(one.path));
	const incoming = inTop.map((one) => ({ name: 'Incoming', path: `${one.path}\\Incoming` }));
	const deep = incoming.some((one) => one.path === path);
	return {
		entries: path === undefined ? top : deep ? [] : incoming,
		breadcrumb: deep ? [...inTop, ...incoming] : inTop,
		path: path ?? '',
		file_count: 0,
		nothing_granted: false,
		writable: true,
		read_only_mount: false,
		files: []
	};
}

function button(words: string): HTMLButtonElement {
	return [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.textContent?.trim() === words
	)!;
}

it('takes the folder one press opened, and says why Next waits before it', async () => {
	const browse = vi.fn(async (_path: string, init?: { query?: { path?: string } }) =>
		listing(init?.query?.path)
	);
	vi.spyOn(api, 'get').mockImplementation(async (path: string, init?: unknown) =>
		path === '/organize/rules'
			? { rules: [RULE] }
			: path === '/library/browse'
				? browse(path, init as { query?: { path?: string } })
				: null
	);
	const put = vi.spyOn(api, 'put').mockResolvedValue(RULE);
	await drawn();
	press('Add a rule');
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.move-rule-sheet .entry')).not.toBeNull();
	});
	const sheet = () => document.querySelector('.move-rule-sheet')!;
	expect(button('Next').disabled).toBe(true);
	expect(sheet().textContent).toContain(PICK_A_FOLDER);

	const fast = [...sheet().querySelectorAll<HTMLButtonElement>('.entry')].find((one) =>
		one.textContent?.includes('Fast')
	)!;
	fast.click();
	flushSync();
	expect(button('Next').disabled, 'the folder is still opening').toBe(true);
	await vi.waitFor(() => {
		flushSync();
		expect(button('Next').disabled).toBe(false);
	});
	expect(sheet().textContent).not.toContain(PICK_A_FOLDER);

	button('Next').click();
	// The second step opens on what holds the first one's folder: the list of folders Sift has.
	await vi.waitFor(() => {
		flushSync();
		expect(sheet().querySelector('#move-rule-picker')!.textContent).toContain(MOVE_COPY.to);
		expect(sheet().querySelector('[aria-busy="true"]')).toBeNull();
	});
	expect(browse.mock.calls.at(-1)?.[1]?.query?.path).toBeUndefined();
	expect(button('Save').disabled).toBe(true);
	const stash = [...sheet().querySelectorAll<HTMLButtonElement>('.entry')].find((one) =>
		one.textContent?.includes('Stash')
	)!;
	stash.click();
	await vi.waitFor(() => {
		flushSync();
		expect(button('Save').disabled).toBe(false);
	});
	button('Save').click();
	await vi.waitFor(() => expect(put).toHaveBeenCalled());
	const body = (put.mock.calls[0][1] as { body: Record<string, unknown> }).body;
	expect(JSON.stringify(body)).toContain('C:\\\\Fast');
	expect(JSON.stringify(body)).toContain('\\\\\\\\nas\\\\Stash');
});

it('opens the second step beside the folder the first one chose', async () => {
	const browse = vi.fn(async (init?: { query?: { path?: string } }) => listing(init?.query?.path));
	vi.spyOn(api, 'get').mockImplementation(async (path: string, init?: unknown) =>
		path === '/organize/rules'
			? { rules: [RULE] }
			: path === '/library/browse'
				? browse(init as { query?: { path?: string } })
				: null
	);
	await drawn();
	press('Add a rule');
	const sheet = () => document.querySelector('.move-rule-sheet')!;
	await vi.waitFor(() => {
		flushSync();
		expect(sheet()?.querySelector('.entry') ?? null).not.toBeNull();
	});
	for (const name of ['Fast', 'Incoming']) {
		[...sheet().querySelectorAll<HTMLButtonElement>('.entry')]
			.find((one) => one.textContent?.includes(name))!
			.click();
		await vi.waitFor(() => {
			flushSync();
			expect(sheet().querySelector('.crumbs [aria-current]')?.textContent).toContain(name);
			expect(button('Next').disabled).toBe(false);
		});
	}
	button('Next').click();
	await vi.waitFor(() => {
		flushSync();
		expect(sheet().querySelector('#move-rule-picker')!.textContent).toContain(MOVE_COPY.to);
	});
	await vi.waitFor(() => {
		flushSync();
		expect(sheet().querySelector('.crumbs [aria-current]')?.textContent).toContain('Fast');
	});
	expect(browse.mock.calls.at(-1)?.[0]?.query?.path).toBe('C:\\Fast');
});
