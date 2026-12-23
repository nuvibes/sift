/* The names a chip shows for the ids an address holds, and a pick drawn before the address says it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { Panel } from '$lib/components/common';
import { reactiveProps } from '$lib/design/testing.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import type { ParsedClause } from '$lib/search/search.svelte';
import { facetNameKnown, facetValueLabel, type Subject } from './facet-labels';
import { ChipNames, PendingPicks } from './filter-bar.svelte';
import type { Narrowing } from './screen-bar.svelte';

const get = vi.spyOn(api, 'get');

/** An id no other test has asked about: a name is kept for as long as the app is open. */
let minted = 0;
const newId = () => `01HZX${String((minted += 1)).padStart(21, '0')}`;

let drawn: Record<string, unknown> | null = null;

/** Builds something whose effects need a component round it, and keeps it until the test ends. */
function inAComponent<T>(build: () => T): T {
	let built: T | undefined;
	const children = createRawSnippet(() => ({
		render: () => '<div></div>',
		setup: () => {
			built = build();
		}
	}));
	drawn = mount(Panel, { target: document.body, props: { children } }) as Record<string, unknown>;
	flushSync();
	return built as T;
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

beforeEach(() => {
	get.mockReset().mockResolvedValue({ name: 'Bryn Calloway' });
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
});

interface Bar {
	subject: Subject;
	address: string;
	clauses: ParsedClause[];
}

async function chips(more: Partial<Bar>): Promise<{ names: ChipNames; bar: Bar }> {
	const bar = reactiveProps<Bar>({ subject: 'asset', address: '', clauses: [], ...more });
	const read = () => new URLSearchParams(bar.address);
	const names = inAComponent(
		() =>
			new ChipNames({
				subject: () => bar.subject,
				describing: () => ({ read, write: () => {} }),
				named: () => [...read()],
				clauses: () => bar.clauses
			})
	);
	await settle();
	return { names, bar };
}

const clause = (field: string, values: string[]) => ({ field, values }) as unknown as ParsedClause;

describe("a line from the History's day", () => {
	it.each([
		['filed', 'sites', 'filed under'],
		['tagged', 'tags', 'tagged'],
		['named', 'people', 'named as']
	])('%s is named from its own page and leads there', async (parameter, page, shown) => {
		const id = newId();
		const { names } = await chips({ address: `${parameter}=${id}~~2026-03-04` });
		expect(get).toHaveBeenCalledExactlyOnceWith(`/${page}/${id}`);
		expect(names.filingChips).toHaveLength(1);
		const [chip] = names.filingChips;
		expect(chip.shown).toBe(shown);
		expect(chip.label.startsWith('Bryn Calloway by hand on ')).toBe(true);
		expect(chip.href).toBe(`/${page}/${id}`);
	});

	it('leads nowhere and names nobody where the thing may not be read', async () => {
		get.mockRejectedValue(new Error('no answer'));
		const { names } = await chips({ address: `named=${newId()}~stash_box~~a box` });
		expect(names.filingChips[0].label).toBe('somebody by a box, with no date recorded');
		expect(names.filingChips[0].href).toBeUndefined();
	});

	it('is asked for again once the library has changed, so a new name reaches it', async () => {
		const { names } = await chips({ address: `filed=${newId()}~~` });
		get.mockResolvedValue({ name: 'Northlight Media' });
		libraryChanges.changed();
		flushSync();
		await settle();
		expect(get).toHaveBeenCalledTimes(2);
		expect(names.filingChips[0].label.startsWith('Northlight Media by hand')).toBe(true);
	});

	it('is asked for once however often the address is read', async () => {
		const id = newId();
		const { bar } = await chips({ address: `filed=${id}~~` });
		bar.address = `filed=${id}~~&sort=newest`;
		flushSync();
		await settle();
		expect(get).toHaveBeenCalledOnce();
	});
});

describe('a person a filter is about', () => {
	it.each<[string, (id: string) => Partial<Bar>]>([
		['the address', (id) => ({ address: `unnamed_face=${id}` })],
		['the typed query', (id) => ({ clauses: [clause('unnamed_face', [id])] })]
	])('is named where %s holds the id', async (_, held) => {
		const id = newId();
		await chips(held(id));
		expect(get).toHaveBeenCalledExactlyOnceWith(`/people/${id}`);
		expect(facetValueLabel('unnamed_face', id)).toBe('Bryn Calloway');
	});

	it('is asked for only where the query names one, by an id', async () => {
		await chips({
			clauses: [clause('unnamed_face', ['bryn']), clause('ext', [newId()])]
		});
		expect(get).not.toHaveBeenCalled();
	});

	it('stays an id where the person may not be read', async () => {
		get.mockRejectedValue(new Error('no answer'));
		const id = newId();
		await chips({ address: `unnamed_face=${id}` });
		expect(get).toHaveBeenCalledOnce();
		expect(facetNameKnown('unnamed_face', id)).toBe(false);
	});
});

describe('a pick drawn on the press', () => {
	/** An address that takes what is written only when the test says so, as a navigation does. */
	function pending() {
		const at = reactiveProps({ path: '/browse', address: '' });
		let asked = '';
		const narrowing: Narrowing = {
			read: () => new URLSearchParams(at.address),
			write: (next) => (asked = next.toString())
		};
		const picks = inAComponent(
			() => new PendingPicks(() => ({ subject: 'asset', narrowing, path: at.path }))
		);
		return { at, picks, narrowing, asked: () => asked };
	}

	it('stands until the address says the same, and follows the address after', () => {
		const { at, picks, narrowing, asked } = pending();
		picks.pick('tags', 'marram', undefined, narrowing);
		flushSync();
		expect(at.address).toBe('');
		expect(picks.stance('tags', 'marram', narrowing)).toBe('on');

		at.address = asked();
		flushSync();
		expect(picks.stance('tags', 'marram', narrowing)).toBe('on');
		at.address = '';
		flushSync();
		expect(picks.stance('tags', 'marram', narrowing)).toBe('off');
	});

	it('is let go of on another screen, whose address it was never written to', () => {
		const { at, picks, narrowing } = pending();
		picks.pick('tags', 'marram', 'out', narrowing);
		flushSync();
		expect(picks.stance('tags', 'marram', narrowing)).toBe('out');
		at.path = '/favorites';
		flushSync();
		expect(picks.stance('tags', 'marram', narrowing)).toBe('off');
	});
});
