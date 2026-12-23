/* What the card says beside the name: a PMV creator, and what put the name on the file it was
 * opened from; and what stands for somebody whose cover will not load. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type ComponentProps } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { nameOrigin } from '$lib/people/origin';
import EntityPreview from './EntityPreview.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

/** The chip the card hangs on, wired by hand: a snippet built here cannot spread its props. */
const chip = createRawSnippet<[{ props: Record<string, unknown> }]>((given) => ({
	render: () => '<a class="chip" href="/people/p-1">the chip</a>',
	setup: (node) => {
		const { props } = given();
		for (const [name, value] of Object.entries(props)) {
			if (name.startsWith('on') && typeof value === 'function') {
				node.addEventListener(name.slice(2), value as EventListener);
			}
		}
		for (const key of Object.getOwnPropertySymbols(props)) {
			const attach = Reflect.get(props, key) as unknown;
			if (typeof attach === 'function') attach(node);
		}
	}
}));

let drawn: Record<string, unknown> | null = null;
let creator: () => Promise<{ pmv_creator: boolean }>;

beforeEach(() => {
	creator = () => Promise.resolve({ pmv_creator: false });
	mocks.get.mockImplementation((path: string) => {
		if (path.startsWith('/people/')) return creator();
		if (path.startsWith('/stash-boxes/links/'))
			return Promise.resolve({ links: [], made_by: null });
		return Promise.resolve({ files: 4 });
	});
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
	vi.resetAllMocks();
});

const card = () => document.querySelector<HTMLElement>('.preview');
const mark = () => card()?.querySelector<HTMLElement>('[role="img"][aria-label="PMV creator"]');

/** The card, open and with its numbers in. */
async function rested(over: Partial<ComponentProps<typeof EntityPreview>> = {}) {
	drawn = mount(EntityPreview, {
		target: document.body.appendChild(document.createElement('div')),
		props: { kind: 'person', id: 'p-1', name: 'Marisol Vane', children: chip, ...over }
	}) as Record<string, unknown>;
	flushSync();
	document.querySelector('a.chip')!.dispatchEvent(new PointerEvent('pointerenter'));
	await vi.waitFor(() => {
		flushSync();
		expect(card()?.querySelector('.counts .count')).toBeTruthy();
	});
}

describe('the mark of a PMV creator', () => {
	it('stands beside the name, and says what it is on hover', async () => {
		creator = () => Promise.resolve({ pmv_creator: true });
		await rested();
		await vi.waitFor(() => {
			flushSync();
			expect(mark()).toBeTruthy();
		});

		mark()!.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));

		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe('PMV creator');
		});
	});

	it('is not there for anybody else, or where it could not be read', async () => {
		await rested();
		expect(mark()).toBeNull();
		void unmount(drawn!);
		drawn = null;
		document.body.innerHTML = '';

		creator = () => Promise.reject(new Error('gone'));
		await rested();

		expect(mark()).toBeNull();
		expect(words(card()!.querySelector('.name')!)).toBe('Marisol Vane');
	});

	it('is asked for a person alone', async () => {
		creator = () => Promise.resolve({ pmv_creator: true });

		await rested({ kind: 'site', id: 's-1', name: 'Quillhouse' });

		expect(mark()).toBeNull();
		expect(mocks.get.mock.calls.some(([path]) => String(path).startsWith('/people/'))).toBe(false);
	});
});

describe('how the name came to be on the file', () => {
	it('is said under the name', async () => {
		await rested({ onThisFile: nameOrigin({ source: 'username', source_name: 'quillmoss' }) });

		expect([...card()!.querySelectorAll('.made-by')].map(words)).toEqual([
			'On this file: Sift: from the Username quillmoss'
		]);
	});

	it('is not said for a name a person put there', async () => {
		await rested({ onThisFile: nameOrigin({ source: null }) });

		expect(card()!.textContent).not.toContain('On this file');
	});
});

it('gives way to the letter of the name when the cover will not load', async () => {
	class Refused {
		onload: (() => void) | null = null;
		onerror: (() => void) | null = null;
		set src(_address: string) {
			queueMicrotask(() => this.onerror?.());
		}
	}
	vi.stubGlobal('Image', Refused);

	await rested();

	await vi.waitFor(() => {
		flushSync();
		const letter = card()!.querySelector('.monogram')!;
		expect(letter.classList.contains('waiting')).toBe(false);
		expect(words(letter)).toBe('M');
	});
});
