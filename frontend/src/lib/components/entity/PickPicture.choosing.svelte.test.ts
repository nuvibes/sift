/*
 * Choosing a picture from the sheet: a photograph straight to the framing step, a clip through its
 * moment, a picture from the disk, and what is said when any of them cannot be had.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {
		status = 0;
		detail: string | undefined;
	}
}));

import { ApiError } from '$lib/api/client';
import { reactiveProps } from '$lib/design/testing.svelte';
import PickPicture from './PickPicture.svelte';

const PHOTO = { id: 'a1', media_type: 'image', duration_ms: null };
const CLIP = { id: 'v1', media_type: 'video', duration_ms: 90_000 };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function refusal(status: number, detail?: string): Error {
	/* The stand-in above takes no arguments; the real class is what the types describe. */
	const Refused = ApiError as unknown as new () => Error;
	return Object.assign(new Refused(), { status, detail });
}

async function settle(times = 6) {
	for (let round = 0; round < times; round += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function open(
	over: {
		onpick?: (assetId: string, atMs: number | null, frame: unknown) => Promise<void>;
		onupload?: (file: File) => Promise<void>;
		current?: string;
	} = {}
) {
	const onpick = over.onpick ?? vi.fn(async () => {});
	drawn = mount(PickPicture, {
		target: host,
		props: { open: true, name: 'Ada Byron', query: { person: 'p1' }, onpick, ...over }
	}) as Record<string, unknown>;
	await settle();
	return onpick;
}

function button(words: string): HTMLButtonElement | undefined {
	return [...document.body.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.textContent?.trim() === words || one.getAttribute('aria-label') === words
	);
}

async function pressOn(index: number) {
	document.body.querySelectorAll<HTMLButtonElement>('ul.grid button')[index]?.click();
	await settle();
}

const sheet = () => document.querySelector('[role="dialog"]')?.textContent ?? '';

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	mocks.get.mockReset();
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/assets') return { items: [PHOTO, CLIP] };
		return { sprite: null, art: 'x' };
	});
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	document.body.innerHTML = '';
});

describe('the files to choose from', () => {
	it("asks for this one's newest files, and marks the one in use", async () => {
		await open({ current: 'a1' });

		expect(mocks.get).toHaveBeenCalledWith('/assets', {
			query: expect.objectContaining({ person: 'p1', sort: 'newest', counted: 'false' })
		});
		expect(button('This is the picture')?.disabled).toBe(true);
		expect(button('Use this as the picture')?.disabled).toBe(false);
	});

	it('says so when they cannot be read', async () => {
		mocks.get.mockRejectedValue(new Error('down'));
		await open();

		expect(sheet()).toContain("The files to choose from couldn't be loaded.");
	});

	it('says there is nothing to choose from yet', async () => {
		mocks.get.mockResolvedValue({ items: [] });
		await open();

		expect(sheet()).toContain('There are no files here to take a picture from yet.');
	});
});

describe('a photograph', () => {
	it('goes to the framing step and is handed over with no moment', async () => {
		const onpick = await open();
		await pressOn(0);

		button('Choose this picture')?.click();
		await settle();

		expect(onpick).toHaveBeenCalledWith('a1', null, null);
	});

	it('goes back to the files from the framing step', async () => {
		await open();
		await pressOn(0);

		button('Back')?.click();
		await settle();

		expect(button('Use this as the picture')).toBeDefined();
	});

	it('is dropped from the list when it has left the library since', async () => {
		const onpick = vi.fn(async () => {
			throw refusal(404);
		});
		await open({ onpick });
		await pressOn(0);

		button('Choose this picture')?.click();
		await settle();

		expect(sheet()).toContain("That file isn't in your library any more.");
		expect(document.querySelectorAll('ul.grid li')).toHaveLength(1);
	});

	it('says it could not be used for any other refusal', async () => {
		const onpick = vi.fn(async () => {
			throw refusal(500);
		});
		await open({ onpick });
		await pressOn(0);

		button('Choose this picture')?.click();
		await settle();

		expect(sheet()).toContain("That file couldn't be used as the picture.");
	});
});

describe('a clip', () => {
	it('asks for its frames, says they are not built yet, and takes its own picture', async () => {
		const onpick = await open();

		await pressOn(1);
		expect(mocks.get).toHaveBeenCalledWith('/assets/v1');
		expect(sheet()).toContain('0:00 of 1:30');

		button("Choose the file's own picture")?.click();
		await settle();
		button('Choose this picture')?.click();
		await settle();

		expect(onpick).toHaveBeenCalledWith('v1', null, null);
	});

	it('sends no moment from a slider that never moved', async () => {
		const onpick = await open();
		await pressOn(1);

		button('Choose this frame')?.click();
		await settle();
		button('Choose this picture')?.click();
		await settle();

		expect(onpick).toHaveBeenCalledWith('v1', null, null);
	});

	it('goes back to the files from the moment', async () => {
		await open();
		await pressOn(1);

		button('Back')?.click();
		await settle();

		expect(button('Use this as the picture')).toBeDefined();
	});

	it('says so when the clip cannot be read', async () => {
		mocks.get.mockImplementation(async (path: string) => {
			if (path === '/assets') return { items: [PHOTO, CLIP] };
			throw new Error('down');
		});
		await open();

		await pressOn(1);

		expect(sheet()).toContain("That video couldn't be read.");
	});
});

describe('a picture from the disk', () => {
	async function choose(onupload: (file: File) => Promise<void>) {
		await open({ onupload });
		const input = document.querySelector<HTMLInputElement>('[role="dialog"] input[type="file"]')!;
		const picture = new File(['x'], 'cover.png', { type: 'image/png' });
		Object.defineProperty(input, 'files', { value: [picture], configurable: true });
		input.dispatchEvent(new Event('change', { bubbles: true }));
		await settle();
		return picture;
	}

	it('is handed over and the sheet closes', async () => {
		const onupload = vi.fn(async () => {});

		const picture = await choose(onupload);

		expect(onupload).toHaveBeenCalledWith(picture);
		await vi.waitFor(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
	});

	it("says the server's own words when it is refused", async () => {
		const onupload = vi.fn(async () => {
			throw refusal(422, 'That picture is too small.');
		});

		await choose(onupload);

		expect(sheet()).toContain('That picture is too small.');
	});

	it('says it could not be used when the server gave no words', async () => {
		const onupload = vi.fn(async () => {
			throw new Error('down');
		});

		await choose(onupload);

		expect(sheet()).toContain("That picture couldn't be used.");
	});
});

describe('an answer that lands on the next opening', () => {
	const late = () => {
		const landing: ((answer: unknown) => void)[] = [];
		const wait = () => new Promise((land: (answer: unknown) => void) => landing.push(land));
		return { landing, wait };
	};
	async function sheetOf(person: string) {
		const props = reactiveProps({
			open: true,
			name: 'Ada Byron',
			query: { person },
			onpick: vi.fn(async () => {})
		});
		drawn = mount(PickPicture, { target: host, props }) as Record<string, unknown>;
		await settle();
		return props;
	}
	const files = () => document.body.querySelectorAll('ul.grid button').length;

	it('lists the files of whoever it is open on', async () => {
		const { landing, wait } = late();
		mocks.get.mockImplementation(wait);
		const props = await sheetOf('p1');
		props.query = { person: 'p2' };
		await settle();
		landing[1]({ items: [PHOTO] });
		await settle();
		landing[0]({ items: [PHOTO, CLIP] });
		await settle();
		expect(files()).toBe(1);
	});

	it('does not open on a clip pressed before it was shut', async () => {
		const { landing, wait } = late();
		const props = await sheetOf('p1');
		mocks.get.mockImplementation(async (path: string) =>
			path === '/assets' ? { items: [PHOTO, CLIP] } : wait()
		);
		await pressOn(1);
		props.open = false;
		await settle();
		landing[0]({ sprite: null, art: 'x' });
		await settle();
		props.open = true;
		await settle();
		expect(files()).toBe(2);
	});
});
