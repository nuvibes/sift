/* The cover on an entity's page when a write is refused or its picture never comes, the picture
 * opened full size, and the mark of a person who makes the edits. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type ComponentProps } from 'svelte';
import EntityHeader from './EntityHeader.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';

const mocks = vi.hoisted(() => ({ show: vi.fn() }));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

type Props = ComponentProps<typeof EntityHeader>;
type WriteCover = NonNullable<Props['oncover']>;

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
let write: ReturnType<typeof vi.fn<WriteCover>>;

beforeEach(() => {
	localStorage.clear();
	write = vi.fn<WriteCover>(async () => {});
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

/** A person's page with a cover taken 1.5 seconds into a file. */
async function shown(over: Partial<Props> = {}) {
	drawn = mount(EntityHeader, {
		target: host,
		props: {
			name: 'quillmoss',
			coverHref: '/people/p1',
			coverAssetId: 'a1',
			coverAtMs: 1500,
			mayEdit: true,
			oncover: write,
			...over
		}
	}) as Record<string, unknown>;
	await settle();
}

async function press(label: string) {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);
	expect(found, `no button says ${label}`).toBeTruthy();
	found?.click();
	await settle();
}

describe('a cover write that is refused', () => {
	it('says the cover stays, offers no Undo, and may be pressed again', async () => {
		write.mockRejectedValueOnce(new Error('refused'));
		await shown();

		await press('Remove the cover');
		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't remove the cover", { tone: 'error', failure: expect.anything() }]
		]);

		await press('Remove the cover');
		expect(write).toHaveBeenCalledTimes(2);
		expect(mocks.show).toHaveBeenLastCalledWith(
			'Cover removed',
			expect.objectContaining({ tone: 'success' })
		);
	});

	it('says so when Undo cannot put the cover back', async () => {
		await shown();
		await press('Remove the cover');
		const undo = mocks.show.mock.calls[0][1].action;
		expect(undo.label).toBe('Undo');
		mocks.show.mockClear();
		write.mockRejectedValueOnce(new Error('refused'));

		undo.run();
		await settle();

		expect(write).toHaveBeenLastCalledWith('a1', 1500, { frame: null });
		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't restore the cover", { tone: 'error', failure: expect.anything() }]
		]);
	});

	/** Open the sheet, move the window one step right, and press Save. */
	async function reframe() {
		await press('Reframe the cover');
		const measure = document.querySelector<HTMLImageElement>('img.measure')!;
		Object.defineProperty(measure, 'naturalWidth', { value: 1600 });
		Object.defineProperty(measure, 'naturalHeight', { value: 900 });
		measure.dispatchEvent(new Event('load'));
		await settle();
		document
			.querySelector('[data-grip="move"]')
			?.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
		await settle();
		await press('Save');
	}

	it('says so when the frame cannot be saved, and saves it on the next try', async () => {
		write.mockRejectedValueOnce(new Error('refused'));
		await shown();

		await reframe();
		expect(write).toHaveBeenCalledTimes(1);
		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't reframe the cover", { tone: 'error', failure: expect.anything() }]
		]);
		await vi.waitFor(() => expect(document.querySelector('img.measure')).toBeNull());

		await reframe();
		expect(write).toHaveBeenCalledTimes(2);
		expect(write.mock.calls[1]).toEqual(write.mock.calls[0]);
		expect(mocks.show).toHaveBeenCalledTimes(1);
	});
});

describe('the picture', () => {
	/** Every address a picture was asked at, and whether that address answers. */
	function pictures(answers: (address: string) => boolean) {
		vi.stubGlobal(
			'Image',
			class extends EventTarget {
				complete = false;
				naturalWidth = 0;
				onload: (() => void) | null = null;
				onerror: (() => void) | null = null;
				#src = '';
				get src() {
					return this.#src;
				}
				set src(address: string) {
					this.#src = address;
					queueMicrotask(() => {
						const said = answers(address) ? 'load' : 'error';
						this.dispatchEvent(new Event(said));
						if (said === 'load') this.onload?.();
						else this.onerror?.();
					});
				}
			}
		);
	}

	const showing = () => host.querySelector('.cover img.picture')?.getAttribute('src');

	it("is the file's own still while the moment chosen has not been drawn yet", async () => {
		pictures((address) => !address.includes('/cover'));
		await shown();

		await vi.waitFor(() => {
			flushSync();
			expect(showing()).toBe('/api/assets/a1/thumb');
		});
	});

	it('has no still to fall back on where the cover is an upload', async () => {
		pictures(() => false);
		await shown({ coverAssetId: null, coverAtMs: null, coverUploadId: 'u1' });
		await settle();

		expect(showing()).not.toContain('/thumb');
	});

	it('opens full size at the address the page draws it from', async () => {
		await shown();
		const drawnAt = showing();
		expect(document.querySelector('.viewer')).toBeNull();

		await press('See the picture of quillmoss full size');

		const large = document.querySelector('.viewer img.picture');
		expect(large?.getAttribute('src')).toBe(drawnAt);
		expect(large?.getAttribute('alt')).toBe('quillmoss');
	});

	it("is the same beside a phone's name: the file's still until drawn, full size at a press", async () => {
		phoneWidth.yes = true;
		pictures((address) => !address.includes('/cover'));
		await shown();
		await vi.waitFor(() => {
			flushSync();
			expect(host.querySelector('.cover.small')).not.toBeNull();
			expect(showing()).toBe('/api/assets/a1/thumb');
		});

		await press('See the picture of quillmoss full size');
		expect(document.querySelector('.viewer img.picture')?.getAttribute('alt')).toBe('quillmoss');
	});
});

it('marks a person who makes PMVs beside the name, and nobody else', async () => {
	await shown({ pmvCreator: true });
	const mark = host.querySelector('.title-row .verified');
	expect(mark?.querySelector('[aria-label="PMV creator"]')).not.toBeNull();

	mark?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe('PMV creator');
	});

	if (drawn) void unmount(drawn);
	await shown({ pmvCreator: false });
	expect(host.querySelector('.verified')).toBeNull();
});
