/* The small panel names the file it can't reach, and only one it may name. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { api } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import FileUnreachable from './FileUnreachable.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

async function draw(compact: boolean) {
	const props = reactiveProps({ id: 'a1', compact });
	drawn = mount(FileUnreachable, { target: document.body, props }) as typeof drawn;
	await settle();
	return props;
}

const said = () => words(document.body);

it('names the file in the small panel, and the next file in its turn', async () => {
	const answers = new Map<string, (file: object) => void>();
	vi.spyOn(api, 'get').mockImplementation(
		((path: string) => new Promise((land) => answers.set(path, land))) as never
	);
	const props = await draw(true);
	expect(said()).toContain("Sift can't reach this file.");

	props.id = 'a2';
	await settle();
	answers.get('/assets/a2')!({
		filename: 'reed.mp4',
		original_filename: 'VID_1.mp4',
		concealed: false
	});
	answers.get('/assets/a1')!({ original_filename: 'dune.mp4', concealed: false });
	await settle();
	expect(said()).toContain("Sift can't reach reed.mp4.");
});

it('stops naming a file that is hidden while the panel stands', async () => {
	const get = vi.spyOn(api, 'get').mockResolvedValue({ filename: 'dune.mp4', concealed: false });
	await draw(true);
	expect(said()).toContain('dune.mp4');

	get.mockResolvedValue({ filename: null, original_filename: null, concealed: true });
	libraryChanges.changed();
	await vi.waitFor(() => expect(said()).toContain("Sift can't reach this file."));
});

it.each([
	['is hidden', () => Promise.resolve({ original_filename: 'dune.mp4', concealed: true })],
	["can't be read", () => Promise.reject(new Error('no'))]
])('says this file where the file %s', async (_why, answer) => {
	vi.spyOn(api, 'get').mockImplementation(answer as never);
	await draw(true);
	expect(said()).toContain("Sift can't reach this file.");
});

it("asks for no name on the file's own page, which has it", async () => {
	const get = vi.spyOn(api, 'get');
	await draw(false);
	expect(get).not.toHaveBeenCalled();
	expect(said()).toContain("Sift can't reach this file");
});
