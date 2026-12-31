// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a rule asks beside its folders says whom those folders would show files to. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { api } from '$lib/api/client';
import { reactiveProps } from '$lib/design/testing.svelte';
import RuleFields from './RuleFields.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const said = () => document.querySelector('[role="status"]')?.textContent?.trim();

function draw(folders: { from?: string; to?: string }) {
	const props = reactiveProps({ timing: 'finished' as const, checked: true, ...folders });
	drawn = mount(RuleFields, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	return props;
}

it('asks once both folders are chosen, and says only the answer for the last ones', async () => {
	let first: (answer: unknown) => void = () => {};
	const post = vi
		.spyOn(api, 'post')
		.mockReturnValueOnce(new Promise((settle) => (first = settle)))
		.mockResolvedValue({ yours: false, someones: true, guests: [] });
	const props = draw({ from: 'C:\\Fast', to: undefined });
	expect(post).not.toHaveBeenCalled();

	props.to = props.from;
	flushSync();
	expect(post, 'the list still stands in the first folder').not.toHaveBeenCalled();

	props.to = 'D:\\Shelf';
	flushSync();
	props.to = 'D:\\Other';
	flushSync();
	await vi.waitFor(() => {
		flushSync();
		expect(said()).toContain('Files another User hid will be visible to them');
	});
	first({ yours: true, someones: false, guests: [] });
	await Promise.resolve();
	flushSync();

	expect(said()).toContain('Files another User hid will be visible to them');
	expect(post).toHaveBeenLastCalledWith('/organize/rules/into-sight', {
		body: { folder_path: 'C:\\Fast', target_path: 'D:\\Other' }
	});
});
