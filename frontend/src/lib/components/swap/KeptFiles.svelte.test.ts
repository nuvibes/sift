/* What a cut-off swap left here: one file by its name, several opening to their list. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import KeptFiles from './KeptFiles.svelte';
import { SESSION } from './samples';

const mocks = vi.hoisted(() => ({ read: vi.fn() }));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	addedFiles: mocks.read
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const file = (name: string | null) => ({
	kind: 'asset',
	id: name && `id-${name}`,
	name,
	gone: false,
	reason: null
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(kept_files: number) {
	const props = reactiveProps({ session: { ...SESSION, state: 'cut_off', kept_files } });
	drawn = mount(KeptFiles, { target: document.body, props: props as never }) as typeof drawn;
	await settle();
	return props;
}

it('names the one file, a link to it', async () => {
	mocks.read.mockResolvedValue({ files: [file('dune.mp4')], total: 1 });
	await draw(1);

	expect(words(document.body)).toBe(
		'The file dune.mp4 is already in your library and stays there.'
	);
	expect(document.querySelector('a')!.getAttribute('href')).toContain('id-dune.mp4');
	expect(document.querySelector('button')).toBeNull();
});

it.each([
	[
		'this viewer may not be told its name',
		() => Promise.resolve({ files: [file(null)], total: 1 })
	],
	['the read failed', () => Promise.reject(new Error('no'))]
])('counts the one file where %s', async (_why, answer) => {
	mocks.read.mockImplementation(answer);
	await draw(1);

	expect(words(document.body)).toBe('The file already added to your library stays there.');
});

it('opens several to their names, read only at the press, a page at a time', async () => {
	mocks.read.mockResolvedValue({ files: [file('dune.mp4'), file('reed.mp4')], total: 2 });
	const props = await draw(2);
	expect(words(document.body)).toContain('The 2 files already added to your library stay there.');
	expect(mocks.read).not.toHaveBeenCalled();

	document.querySelector<HTMLButtonElement>('button[aria-expanded]')!.click();
	await settle();
	expect([...document.querySelectorAll('li')].map(words)).toEqual(['dune.mp4', 'reed.mp4']);
	expect(mocks.read.mock.calls).toEqual([[SESSION.id, 0]]);

	props.session = { ...props.session, kept_files: 0 };
	await settle();
	expect(words(document.body)).toBe('');
});
