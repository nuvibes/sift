import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { ApiError } from '$lib/api/client';
import NewEntity from './NewEntity.svelte';
import { noServerAt } from '../../../test-setup';

noServerAt('/api/records/fields', '/api/settings');

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

function draw(props: Record<string, unknown>): void {
	drawn = mount(NewEntity, {
		target: host,
		props: {
			noun: 'tag',
			crumbs: [{ label: 'Tags', href: '/tags' }, { label: 'New tag' }],
			oncreate: async () => {},
			oncancel: () => {},
			...props
		}
	}) as Record<string, unknown>;
	flushSync();
}

it("draws the record form, and every field in it is the registry's", () => {
	draw({ subject: 'tag' });
	expect(host.querySelector('form')?.getAttribute('aria-label')).toBe('New tag');
	expect(host.querySelectorAll('input:not([type="file"])').length).toBe(0);
});

it('draws a name and nothing else for a kind with no record', () => {
	draw({ noun: 'Collection' });
	expect(host.querySelector('form')?.getAttribute('aria-label')).toBe('New Collection');
	expect(host.querySelectorAll('input:not([type="file"])').length).toBe(1);
});

it('refuses a blank name and makes nothing', async () => {
	const oncreate = vi.fn(async () => {});
	draw({ noun: 'Collection', oncreate });
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await Promise.resolve();
	flushSync();
	expect(oncreate).not.toHaveBeenCalled();
	expect(host.textContent).toContain('Enter a name for the Collection.');
});

it('hands over the trimmed name when there is one', async () => {
	const oncreate = vi.fn(async () => {});
	draw({ noun: 'Collection', oncreate });
	const box = host.querySelector('input:not([type="file"])') as HTMLInputElement;
	box.value = '  Best of  ';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await Promise.resolve();
	flushSync();
	expect(oncreate).toHaveBeenCalledWith({ name: 'Best of' }, null);
});

it('says the name is taken when the create answers 409, and keeps the form', async () => {
	const oncreate = vi.fn(async () => {
		throw new ApiError(409, 'That clashes with something already there.');
	});
	draw({ noun: 'Collection', oncreate });
	const box = host.querySelector('input:not([type="file"])') as HTMLInputElement;
	box.value = 'Best of';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();

	expect(oncreate).toHaveBeenCalledOnce();
	expect(host.textContent).toContain('You already have a Collection called "Best of".');
	expect(host.querySelector('form')).not.toBeNull();
});

it("says the server's own sentence, and its own only where the server sent none", async () => {
	const pace = 'Too many requests. Try again in a moment.';
	const oncreate = vi
		.fn()
		.mockRejectedValueOnce(new ApiError(429, pace, pace, undefined, false, true))
		.mockRejectedValueOnce(new ApiError(409, 'Full.', 'Full.', undefined, false, true))
		.mockRejectedValueOnce(new Error('dropped'));
	draw({ noun: 'Collection', oncreate });
	const box = host.querySelector('input:not([type="file"])') as HTMLInputElement;
	box.value = 'Best of';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	for (const said of [pace, 'Full.', "Sift couldn't save the Collection."]) {
		(host.querySelector('form') as HTMLFormElement).requestSubmit();
		await vi.waitFor(() => {
			flushSync();
			expect(host.textContent).toContain(said);
		});
	}
});

it('goes back to the wall when Cancel is pressed', () => {
	const oncancel = vi.fn();
	draw({ noun: 'Collection', oncancel });
	const cancel = [...host.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === 'Cancel'
	);
	cancel?.click();
	expect(oncancel).toHaveBeenCalledOnce();
});

it('offers Save and Cancel at the top and at the foot, Save last in both', () => {
	draw({ noun: 'Collection' });
	const rows = [...host.querySelectorAll('header .controls, form .close')];
	expect(rows.length).toBe(2);
	for (const row of rows) {
		const words = [...row.querySelectorAll('button')].map((one) =>
			one.querySelector('.label')?.textContent?.trim()
		);
		expect(words).toEqual(['Cancel', 'Save']);
	}
});

it('submits the form from the button in the header, which is outside it', async () => {
	const oncreate = vi.fn(async () => {});
	draw({ noun: 'Collection', oncreate });
	const box = host.querySelector('input:not([type="file"])') as HTMLInputElement;
	box.value = 'Best of';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();

	const header = host.querySelector('header .controls') as HTMLElement;
	const save = [...header.querySelectorAll('button')].find(
		(one) => one.querySelector('.label')?.textContent?.trim() === 'Save'
	) as HTMLButtonElement;
	// quirk: jsdom does not implement the form attribute of a button outside its form
	expect(save.getAttribute('form')).toBe(host.querySelector('form')?.id);
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await Promise.resolve();
	flushSync();

	expect(oncreate).toHaveBeenCalledWith({ name: 'Best of' }, null);
});

it('offers a picture, and hands the chosen file to the create', async () => {
	const oncreate = vi.fn(async () => {});
	draw({ noun: 'Collection', oncreate });

	const chooser = host.querySelector('input[type="file"]') as HTMLInputElement;
	expect(chooser).not.toBeNull();
	expect(chooser.accept).toBe('image/*');
	expect(host.textContent).toContain('Choose a picture');

	// quirk: jsdom has no URL.createObjectURL
	const picture = new File(['x'], 'cover.png', { type: 'image/png' });
	const urls = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:cover');
	vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
	Object.defineProperty(chooser, 'files', { value: [picture], configurable: true });
	chooser.dispatchEvent(new Event('change', { bubbles: true }));
	flushSync();
	expect(urls).toHaveBeenCalledOnce();
	expect(host.textContent).toContain('Change the picture');

	const box = host.querySelector('input:not([type="file"])') as HTMLInputElement;
	box.value = 'Best of';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await Promise.resolve();
	flushSync();

	expect(oncreate).toHaveBeenCalledWith({ name: 'Best of' }, picture);
	vi.restoreAllMocks();
});

it('says a refusal the server wrote for the person as it stands, not as a taken name', async () => {
	const said = 'Collections are read-only while Sift restores a backup.';
	const oncreate = vi.fn(async () => {
		throw new ApiError(409, said, said, undefined, false, true);
	});
	draw({ noun: 'Collection', oncreate, picture: false });
	expect(host.querySelector('input[type="file"]')).toBeNull();
	const box = host.querySelector('input') as HTMLInputElement;
	box.value = 'Best of';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();

	expect(host.textContent).toContain(said);
	expect(host.textContent).not.toContain('already a Collection');
});
