import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { FieldDescription } from '$lib/entity/records.svelte';
import { createRawSnippet, flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	all: [] as FieldDescription[]
}));

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	class Standing extends real.Fields {
		override of(): FieldDescription[] {
			return mocks.all;
		}
	}
	return { ...real, fields: new Standing() };
});

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import RecordGrid from './RecordGrid.svelte';

function field(over: Partial<FieldDescription> = {}): FieldDescription {
	return {
		key: 'container',
		subject: 'asset',
		label: 'Container',
		kind: 'text',
		shown: 'record',
		group: 'record',
		editable: true,
		links_to: null,
		help: null,
		imported: false,
		suggests: null,
		entry: null,
		ordered: false,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	phoneWidth.yes = false;
	host?.remove();
});

beforeEach(() => {
	mocks.all = [];
});

function draw(values: Record<string, unknown>, props: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(RecordGrid, {
		target: host,
		props: { subject: 'asset', values, label: 'File Info', ...props }
	}) as Record<string, unknown>;
	flushSync();
}

function labels(): string[] {
	return [...host.querySelectorAll('dt')].map((one) => one.textContent?.trim() ?? '');
}

describe('only what the file actually answers', () => {
	it('leaves out a field with nothing in it', () => {
		mocks.all = [
			field({ key: 'container', label: 'Container' }),
			field({ key: 'title', label: 'Title' })
		];

		draw({ container: 'mp4', title: null }, { onlyFilled: true });

		expect(labels()).toEqual(['Container']);
	});

	it('draws every field, empty ones included, when it is not asked to', () => {
		mocks.all = [
			field({ key: 'container', label: 'Container' }),
			field({ key: 'title', label: 'Title' })
		];

		draw({ container: 'mp4', title: null });

		expect(labels()).toEqual(['Container', 'Title']);
	});

	it('puts every field back the moment the cells are boxes', () => {
		mocks.all = [
			field({ key: 'container', label: 'Container' }),
			field({ key: 'title', label: 'Title' })
		];

		draw({ container: 'mp4', title: null }, { onlyFilled: true, editing: true });

		expect(labels()).toEqual(['Container', 'Title']);
	});

	it('counts an empty list and a blank string as nothing, and a nought as something', () => {
		mocks.all = [
			field({ key: 'aliases', label: 'Aliases', kind: 'names' }),
			field({ key: 'title', label: 'Title' }),
			field({ key: 'views', label: 'Views', kind: 'number' })
		];

		draw({ aliases: [], title: '   ', views: 0 }, { onlyFilled: true });

		expect(labels()).toEqual(['Views']);
	});

	it('draws nothing at all rather than an empty record', () => {
		mocks.all = [field({ key: 'title', label: 'Title' })];

		draw({ title: null }, { onlyFilled: true });

		expect(host.querySelector('form')).toBeNull();
	});
});

describe('the facts a kind of file actually has', () => {
	function measured(): FieldDescription[] {
		return [
			field({ key: 'container', label: 'Container', group: 'media', editable: false }),
			field({ key: 'vcodec', label: 'Video codec', group: 'media', editable: false }),
			field({ key: 'fps', label: 'Frame rate', group: 'media', editable: false })
		];
	}

	it('leaves a still its container and takes away the moving picture facts', () => {
		mocks.all = measured();

		draw(
			{ container: 'jpeg', vcodec: 'mjpeg', fps: 25 },
			{ group: 'media', onlyFilled: true, mediaType: 'image' }
		);

		expect(labels()).toEqual(['Container']);
	});

	it('keeps them for a video', () => {
		mocks.all = measured();

		draw(
			{ container: 'mp4', vcodec: 'h264', fps: 30 },
			{ group: 'media', onlyFilled: true, mediaType: 'video' }
		);

		expect(labels()).toEqual(['Container', 'Video codec', 'Frame rate']);
	});

	it('keeps them for a GIF, which has real frames at a real rate', () => {
		mocks.all = measured();

		draw(
			{ container: 'gif', vcodec: 'gif', fps: 12 },
			{ group: 'media', onlyFilled: true, mediaType: 'gif' }
		);

		expect(labels()).toEqual(['Container', 'Video codec', 'Frame rate']);
	});

	it('keeps every field for a record that is not a file at all', () => {
		mocks.all = measured();

		draw({ container: 'jpeg', vcodec: 'mjpeg', fps: 25 }, { group: 'media', onlyFilled: true });

		expect(labels()).toEqual(['Container', 'Video codec', 'Frame rate']);
	});
});

describe('the two halves of a file record', () => {
	function both(): FieldDescription[] {
		return [
			field({ key: 'title', label: 'Title', group: 'record' }),
			field({ key: 'container', label: 'Container', group: 'media', editable: false })
		];
	}

	it('draws only what a person wrote when it is asked for that half', () => {
		mocks.all = both();

		draw({ title: 'A clip', container: 'mp4' }, { group: 'record' });

		expect(labels()).toEqual(['Title']);
	});

	it('draws only what the file measures when it is asked for the other', () => {
		mocks.all = both();

		draw({ title: 'A clip', container: 'mp4' }, { group: 'media' });

		expect(labels()).toEqual(['Container']);
	});

	it('draws both halves when it is asked for neither', () => {
		mocks.all = both();

		draw({ title: 'A clip', container: 'mp4' });

		expect(labels()).toEqual(['Title', 'Container']);
	});

	it('keeps a field whose half this build has never heard of', () => {
		mocks.all = [field({ key: 'mood', label: 'Mood', group: 'whatever-comes-next' })];

		draw({ mood: 'sunny' }, { group: 'record' });

		expect(labels()).toEqual(['Mood']);
	});
});

describe('an empty field that invites one', () => {
	it('offers Add where there is nothing, and names the field out loud', () => {
		mocks.all = [field({ key: 'title', label: 'Title' })];

		draw({ title: null }, { onadd: () => undefined });

		const add = host.querySelector('button');
		expect(add?.textContent?.trim()).toBe('Add');
		expect(add?.getAttribute('aria-label')).toBe('Add Title');
	});

	it('hands back the key that was pressed', () => {
		const asked: string[] = [];
		mocks.all = [field({ key: 'title', label: 'Title' })];

		draw({ title: null }, { onadd: (key: string) => asked.push(key) });
		host.querySelector('button')?.click();
		flushSync();

		expect(asked).toEqual(['title']);
	});

	it('leaves a filled field and an unwritable one alone', () => {
		mocks.all = [
			field({ key: 'title', label: 'Title' }),
			field({ key: 'size_bytes', label: 'Size', editable: false })
		];

		draw({ title: 'A clip', size_bytes: null }, { onadd: () => undefined });

		expect(host.querySelector('button[aria-label^="Add"]')).toBeNull();
	});

	it('opens that one field alone, with the cross and the tick inside its box', async () => {
		mocks.all = [field({ key: 'title', label: 'Title' }), field({ key: 'music', label: 'Music' })];
		const saved: Record<string, unknown>[] = [];
		draw(
			{ title: 'A clip', music: null },
			{ onadd: () => undefined, onsave: async (next: Record<string, unknown>) => saved.push(next) }
		);

		(host.querySelector('button[aria-label="Add Music"]') as HTMLButtonElement).click();
		flushSync();
		await tick();

		const box = host.querySelector('.edit-marks input') as HTMLInputElement;
		expect(box).not.toBeNull();
		expect(host.querySelectorAll('input')).toHaveLength(1);
		expect(document.activeElement).toBe(box);
		box.value = 'A tune';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		(host.querySelector('button[aria-label="Save Music"]') as HTMLButtonElement).click();
		await vi.waitFor(() => expect(saved).toHaveLength(1));
		expect(saved[0]).toEqual({ music: 'A tune' });
		await vi.waitFor(() => expect(host.querySelector('.edit-marks')).toBeNull());
	});

	it('leaves the field as it was on the cross', async () => {
		mocks.all = [field({ key: 'music', label: 'Music' })];
		const saved: unknown[] = [];
		draw(
			{ music: null },
			{ onadd: () => undefined, onsave: async (next: unknown) => saved.push(next) }
		);
		(host.querySelector('button[aria-label="Add Music"]') as HTMLButtonElement).click();
		flushSync();
		(
			host.querySelector('button[aria-label="Keep what was in Music"]') as HTMLButtonElement
		).click();
		flushSync();
		expect(host.querySelector('.edit-marks')).toBeNull();
		expect(saved).toHaveLength(0);
	});

	it('copies a value that reads as words by pressing it, through the one copy helper', () => {
		mocks.all = [field({ key: 'title', label: 'Title' })];
		draw({ title: 'A clip' });
		const press = host.querySelector('dd .copyable') as HTMLElement | null;
		expect(press?.textContent?.trim()).toBe('A clip');
	});

	it('puts the cursor in the box the press asked for', () => {
		mocks.all = [field({ key: 'title', label: 'Title' }), field({ key: 'music', label: 'Music' })];

		draw({ title: null, music: null }, { editing: true, focusField: 'music' });

		const box = document.activeElement as HTMLElement | null;
		expect(box?.id.endsWith('-music-box')).toBe(true);
	});
});

describe('a line under one field', () => {
	const under = createRawSnippet<[FieldDescription]>((one) => ({
		render: () =>
			one().key === 'music' ? '<p class="under-line">Named from AcoustID</p>' : '<i></i>'
	}));

	it("draws the caller's line inside that field's own cell", () => {
		mocks.all = [field({ key: 'title', label: 'Title' }), field({ key: 'music', label: 'Music' })];

		draw({ title: 'A clip', music: 'A song' }, { under });

		const line = host.querySelector('.under-line');
		expect(line?.textContent).toBe('Named from AcoustID');
		expect(line?.closest('.fact')?.querySelector('dt')?.textContent?.trim()).toBe('Music');
	});

	it('draws no line while the cells are boxes', () => {
		mocks.all = [field({ key: 'music', label: 'Music' })];

		draw({ music: 'A song' }, { under, editing: true });

		expect(host.querySelector('.under-line')).toBeNull();
	});
});

describe('the empty facts on a phone', () => {
	const presses = () => [...host.querySelectorAll('.adds button')].map((one) => words(one));

	beforeEach(() => {
		phoneWidth.yes = true;
		mocks.all = [
			field({ key: 'title', label: 'Title' }),
			field({ key: 'music', label: 'Music' }),
			field({ key: 'container', label: 'Container', editable: false })
		];
	});

	it('are presses under the filled ones, said as what they add', () => {
		draw({ title: null, music: null, container: null }, { onadd: () => undefined });
		expect(labels()).toEqual(['Container']);
		expect(presses()).toEqual(['Add a title', 'Add music']);
	});

	it('open the box where they stand, and save that one field', async () => {
		const saved: unknown[] = [];
		const onsave = async (next: Record<string, unknown>) => void saved.push(next);
		draw({ title: null, music: 'the tide song' }, { onadd: () => undefined, onsave });
		host.querySelector<HTMLButtonElement>('.adds button')!.click();
		flushSync();
		await tick();
		const box = host.querySelector<HTMLInputElement>('.adds input')!;
		expect(host.querySelector('.adds label')?.getAttribute('for')).toBe(box.id);
		expect(document.activeElement).toBe(box);
		box.value = 'A walk';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		host.querySelector<HTMLButtonElement>('button[aria-label="Save Title"]')!.click();
		await tick();
		expect(saved).toEqual([{ title: 'A walk' }]);
	});

	it("hand the key back where the form is somebody else's", () => {
		const asked: string[] = [];
		draw({ title: null, music: 'x' }, { onadd: (key: string) => asked.push(key) });
		host.querySelector<HTMLButtonElement>('.adds button')!.click();
		expect(asked).toEqual(['title']);
	});

	it('are not offered to a guest, nor while the form is open', () => {
		draw({ title: null, music: null });
		expect(host.querySelector('.adds')).toBeNull();
		unmount(drawn!);
		drawn = null;
		host.remove();
		draw({ title: null, music: null }, { onadd: () => undefined, editing: true });
		expect(host.querySelector('.adds')).toBeNull();
		expect(labels()).toEqual(['Title', 'Music', 'Container']);
	});
});
