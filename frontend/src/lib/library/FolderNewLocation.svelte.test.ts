/* Change location for a folder inside a library folder: the place is sent, a refusal shown in
 * the server's own sentence, and the sheet closes once the task is queued. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const post = vi.fn();

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(),
		post: (path: string, options?: unknown) => post(path, options),
		put: vi.fn(),
		del: vi.fn()
	}
}));

import { ApiError } from '$lib/api/client';
import FolderNewLocation, { NEW_LOCATION_COPY } from './FolderNewLocation.svelte';

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;
let started: ReturnType<typeof vi.fn<() => void>>;

beforeEach(() => {
	host = document.createElement('div');
	document.body.appendChild(host);
	post.mockReset();
	started = vi.fn<() => void>();
	instance = mount(FolderNewLocation, {
		target: host,
		props: { open: true, folder: { id: 'f1', name: 'italy' }, onstarted: started }
	});
	flushSync();
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
	document.body.innerHTML = '';
});

async function submit(place: string): Promise<void> {
	const input = document.querySelector<HTMLInputElement>('.folder-new-location input');
	expect(input).not.toBeNull();
	input!.value = place;
	input!.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	document.querySelector<HTMLFormElement>('.folder-new-location form')!.requestSubmit();
	await tick();
	await Promise.resolve();
	await tick();
}

it('sends the new place for the folder and closes once the task is queued', async () => {
	post.mockResolvedValue({ job_id: 'j1' });
	expect(document.body.textContent).toContain(NEW_LOCATION_COPY.lede('italy'));

	await submit('  E:\\Elsewhere\\italy ');

	expect(post).toHaveBeenCalledWith('/organize/folders/f1/change-location', {
		body: { target: 'E:\\Elsewhere\\italy' }
	});
	expect(started).toHaveBeenCalledTimes(1);
	expect(document.querySelector('.folder-new-location')).toBeNull();
});

it('closes on Cancel without sending anything', async () => {
	const cancel = [...document.querySelectorAll('.folder-new-location button')].find(
		(one) => one.textContent?.trim() === NEW_LOCATION_COPY.cancel
	);
	cancel!.dispatchEvent(new MouseEvent('click', { bubbles: true }));
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.folder-new-location')).toBeNull();
	});
	expect(post).not.toHaveBeenCalled();
});

it("shows the server's sentence when the place is refused, and stays open", async () => {
	const said =
		"That place overlaps the library folder 'Kept'. Choose a place outside every library folder.";
	post.mockRejectedValue(new ApiError(409, said, said));

	await submit('E:\\Kept\\inside');

	expect(document.body.textContent).toContain(said);
	expect(started).not.toHaveBeenCalled();
	expect(document.querySelector('.folder-new-location')).not.toBeNull();
});
