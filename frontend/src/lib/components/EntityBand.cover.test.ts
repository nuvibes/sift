/* The ways out of the band of named things, and what stands when one of its two reads fails. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { goto } from '$app/navigation';
import EntityBand from './EntityBand.svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

interface Asked {
	query: { q: string };
}

function rows(field: string, howMany: number, word: string) {
	return Array.from({ length: howMany }, (_, at) => ({
		field,
		value: `${word} ${at}`,
		count: at,
		detail: null,
		opens: null,
		id: field === 'in' ? null : `${field}-${at}`
	}));
}

const HEART = {
	id: 'f1',
	media_type: 'video',
	width: 1920,
	height: 1080,
	thumb: false,
	verdict: null,
	concealed: false
};

/** Answers per word; an Error is a refusal. */
let named: Record<string, unknown[] | Error>;
let hearted: Record<string, unknown[] | Error>;
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function answer(held: unknown[] | Error | undefined) {
	if (held instanceof Error) throw held;
	return { items: held ?? [], total: 0 };
}

beforeEach(() => {
	named = {};
	hearted = {};
	mocks.get.mockImplementation(async (path: string, options: Asked) => {
		if (path === '/search/named') return answer(named[options.query.q]);
		if (path === '/assets') return answer(hearted[options.query.q]);
		return {};
	});
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host.remove();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

async function shown(word: string) {
	const props = reactiveProps({ word });
	drawn = mount(EntityBand, { target: host, props }) as Record<string, unknown>;
	flushSync();
	await settle();
	return props;
}

function button(said: string): HTMLButtonElement | undefined {
	return [...host.querySelectorAll('button')].find((one) => words(one) === said);
}

describe('the way to the rest of a section', () => {
	it("opens that kind's own wall on the word", async () => {
		named['salt & marram'] = rows('people', 5, 'marram');
		await shown('salt & marram');

		button('Open in People')?.click();

		expect(vi.mocked(goto).mock.calls).toEqual([['/people?q=salt%20%26%20marram']]);
	});

	it('opens Browse on the word for folders, which have no wall', async () => {
		named.marram = rows('in', 5, 'marram');
		await shown('marram');

		button('Open in Browse')?.click();

		expect(vi.mocked(goto).mock.calls).toEqual([['/browse?q=marram']]);
	});

	it('opens Browse on the favorites of the word from the strip of favorites', async () => {
		hearted['marram fav:yes'] = [HEART];
		await shown('marram');

		button('Open in Browse')?.click();

		expect(vi.mocked(goto).mock.calls).toEqual([['/browse?q=marram%20fav%3Ayes']]);
	});
});

describe('a read that fails', () => {
	it('takes down the last names and keeps the favorites', async () => {
		named.marram = rows('people', 2, 'marram');
		named.kestrel = new Error('refused');
		hearted['kestrel fav:yes'] = [HEART];
		const props = await shown('marram');
		expect(host.textContent).toContain('marram 0');

		props.word = 'kestrel';
		flushSync();
		await settle();

		expect(host.textContent).not.toContain('marram 0');
		expect(host.querySelector('section')?.getAttribute('aria-label')).toBe('Things called kestrel');
		expect(host.textContent).toContain('Favorites');
	});

	it('takes down the last favorites and keeps the names', async () => {
		hearted['marram fav:yes'] = [HEART];
		named.kestrel = rows('people', 2, 'kestrel');
		hearted['kestrel fav:yes'] = new Error('refused');
		const props = await shown('marram');
		expect(host.textContent).toContain('Favorites');

		props.word = 'kestrel';
		flushSync();
		await settle();

		expect(host.textContent).not.toContain('Favorites');
		expect(host.textContent).toContain('kestrel 1');
	});

	it('draws no band at all when both fail', async () => {
		named.kestrel = new Error('refused');
		hearted['kestrel fav:yes'] = new Error('refused');
		await shown('kestrel');

		expect(mocks.get).toHaveBeenCalledTimes(2);
		expect(host.querySelector('section')).toBeNull();
	});
});
