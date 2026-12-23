import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import { api, ApiError } from '$lib/api/client';
import NameTemplateField from './NameTemplateField.svelte';
import { COPY as BLOCK } from './NamingTemplate.search';

const COPY = BLOCK.field;
const onsave = vi.fn<(next: string | null) => void>();

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

/* jsdom has no pointer capture, and the menu releases it on the way down. */
beforeAll(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, configurable: true });
		}
	}
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

async function pick(label: string): Promise<void> {
	pressWithMouse(await until(() => document.querySelector<HTMLElement>('.ui-select')));
	const row = await until(() =>
		[...document.querySelectorAll<HTMLElement>('.ui-select-item')].find((one) =>
			one.textContent?.includes(label)
		)
	);
	pressWithMouse(row);
	flushSync();
}

beforeEach(() => {
	onsave.mockReset();
	vi.spyOn(api, 'post').mockImplementation(
		async (_path, options) =>
			({ example: `made by ${(options?.body as { naming: string }).naming}` }) as never
	);
});

function draw(value: string | null): void {
	drawn = mount(NameTemplateField, {
		target: document.body,
		props: {
			value,
			shipped: '{site} - {name}',
			words: ['creator', 'name', 'site'],
			tokens: { creator: 'who made it', name: 'its name', site: 'where it is from' },
			onsave
		}
	}) as Record<string, unknown>;
}

const box = () => document.querySelector<HTMLInputElement>('input')!;

describe('a ready-made name', () => {
	it('fills the box with its rule and saves it, with what a file would be called', async () => {
		draw(null);
		await pick('Creator - name');

		expect(onsave).toHaveBeenCalledExactlyOnceWith('{creator} - {name}');
		expect(box().value).toBe('{creator} - {name}');
		await until(() =>
			document.querySelector('[role="status"]')?.textContent?.includes('made by {creator} - {name}')
		);
	});

	it("goes back to Sift's name, or keeps the Site's, with the box left empty", async () => {
		draw('{creator} - {name}');
		await pick(COPY.siftsName);
		expect(onsave).toHaveBeenLastCalledWith(null);
		expect(box().value).toBe('');

		await pick(COPY.keep);
		expect(onsave).toHaveBeenLastCalledWith('');
	});
});

it('says why a rule cannot be used instead of an example', async () => {
	vi.mocked(api.post).mockRejectedValue(new ApiError(422, 'There is no word called {harbor}'));
	draw('{harbor}');

	const said = await until(() => document.querySelector('[role="alert"]'));
	expect(said.textContent).toBe('There is no word called {harbor}');
	expect(document.querySelector('[role="status"]')).toBeNull();
});
