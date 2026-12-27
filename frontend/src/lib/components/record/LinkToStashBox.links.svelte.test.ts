// SPDX-License-Identifier: AGPL-3.0-or-later
/* The look-up sheet around the fields: asking a linked box again and forgetting it, the picture
 * taken beside the fields, one box that failed, and the boxes that were not asked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { fields } from '$lib/entity/records.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import LinkToStashBox from './LinkToStashBox.svelte';

const RECORD = {
	source_id: 'b1',
	source_name: 'StashDB',
	remote_id: 'r1',
	subject: 'person',
	name: 'Wren Halloway',
	disambiguation: 'dancer',
	image_url: '/picture/r1',
	file_count: 1200,
	fields: { notes: 'Theirs' },
	every_word: true
};
const LINK = {
	box_id: 'b1',
	box_name: 'StashDB',
	fetched_at: 1_700_000_000,
	record: { name: 'Wren H.' }
};

let drawn: Record<string, unknown> | undefined;
let links: object[];
let answers: object[];
const onlinked = vi.fn();

/* Every request, by its verb and its address; a test makes one fail by naming it. */
let failing: Record<string, Error>;
const sent: string[] = [];

function answering(verb: 'get' | 'post' | 'put' | 'del') {
	vi.spyOn(api, verb).mockImplementation((async (path: string) => {
		sent.push(`${verb} ${path}`);
		const failure = Object.entries(failing).find(([part]) => `${verb} ${path}`.includes(part));
		if (failure) throw failure[1];
		if (verb === 'get' && path.startsWith('/stash-boxes/links')) return { links, items: links };
		if (path.startsWith('/stash-boxes/search')) return { answers };
		if (verb === 'get') {
			return {
				boxes: [
					{ id: 'b1', name: 'StashDB', enabled: true },
					{ id: 'b2', name: 'FansDB', enabled: false }
				]
			};
		}
		return {};
	}) as never);
}

beforeEach(() => {
	links = [];
	failing = {};
	sent.length = 0;
	onlinked.mockReset();
	answers = [{ box_id: 'b1', box_name: 'StashDB', problem: null, records: [RECORD] }];
	for (const verb of ['get', 'post', 'put', 'del'] as const) answering(verb);
	vi.spyOn(fields, 'of').mockReturnValue([
		{ key: 'notes', subject: 'person', label: 'Notes', kind: 'text', editable: true }
	] as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 16; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(values: Record<string, unknown> = {}) {
	const props = reactiveProps({
		open: true,
		subject: 'person' as const,
		id: 'p1',
		name: 'Wren Halloway',
		values,
		onlinked
	});
	drawn = mount(LinkToStashBox, { target: document.body, props });
	await settle();
	return props;
}

const text = () => words(document.body);
async function press(label: string): Promise<void> {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	await settle();
}
const candidate = async () => {
	document.querySelector<HTMLElement>('.found button')!.click();
	await settle();
};

describe('what is already linked', () => {
	it('is asked again, or forgotten, and the page behind is told', async () => {
		links = [LINK];
		await draw();
		expect(text()).toContain('Wren H.');
		sent.length = 0;
		await press('Ask again');
		expect(sent[0]).toMatch(/^post .*p1.*b1/);
		expect(onlinked).toHaveBeenCalledTimes(1);

		links = [];
		sent.length = 0;
		await press('Remove');
		expect(sent[0]).toMatch(/^del .*p1.*b1/);
		expect(onlinked).toHaveBeenCalledTimes(2);
		expect(document.querySelector('.linked')).toBeNull();
	});

	it("says why neither worked in the server's words, and keeps the link", async () => {
		links = [LINK];
		await draw();
		failing = { b1: new ApiError(502, 'box', 'StashDB is not answering') };
		await press('Ask again');
		expect(text()).toContain('StashDB is not answering');
		await press('Remove');
		expect(text()).toContain('StashDB is not answering');
		expect(document.querySelector('.linked')).not.toBeNull();
		expect(onlinked).not.toHaveBeenCalled();
	});
});

describe('the answers', () => {
	it('are asked for as it opens, each with what tells it apart, and what was not asked is named', async () => {
		await draw();
		const row = words(document.querySelector('.found button'));
		expect(row).toContain('Wren Halloway');
		expect(row).toContain('dancer');
		expect(row).toContain('1,200 files');
		expect(text()).toContain("FansDB wasn't asked, because it's turned off");
	});

	it('say a box that failed apart from one that found nothing', async () => {
		answers = [
			{ box_id: 'b1', box_name: 'StashDB', problem: 'It wants a new key', records: [] },
			{ box_id: 'b3', box_name: 'PMVStash', problem: null, records: [] }
		];
		await draw();
		expect(text()).toContain('It wants a new key');
		expect(text()).toContain('Nothing by that name.');
	});
});

describe('taking an entry', () => {
	it('takes the picture only when that is ticked, after the fields, and shuts', async () => {
		const props = await draw();
		await candidate();
		await press('Also use the picture from StashDB');
		sent.length = 0;
		await press('Take what is ticked');
		expect(sent.slice(0, 3)).toEqual([
			'put /stash-boxes/links/person/p1/b1',
			'post /stash-boxes/links/person/p1/b1/take',
			'post /stash-boxes/b1/picture/keep'
		]);
		expect(onlinked).toHaveBeenCalled();
		expect(props.open).toBe(false);
	});

	it('leaves the picture alone when it is not ticked', async () => {
		const props = await draw();
		await candidate();
		sent.length = 0;
		await press('Take what is ticked');
		expect(sent).toContain('post /stash-boxes/links/person/p1/b1/take');
		expect(sent.filter((one) => one.includes('picture'))).toEqual([]);
		expect(props.open).toBe(false);
	});

	it('keeps the fields and stays open when the picture could not be downloaded', async () => {
		const props = await draw();
		await candidate();
		await press('Also use the picture from StashDB');
		failing = { picture: new Error('no') };
		await press('Take what is ticked');
		expect(text()).toContain("The details were saved, but the picture couldn't be downloaded.");
		expect(sent.some((one) => one.endsWith('/take'))).toBe(true);
		expect(props.open).toBe(true);
	});

	it('says in a toast, once the sheet is shut, that the fields were kept, with the reference of a fault', async () => {
		const reference = '01MAVCFH6DKY83WD2J2A4WV2YS';
		const props = await draw();
		onlinked.mockImplementationOnce(() => (props.open = false));
		await candidate();
		await press('Also use the picture from StashDB');
		failing = {
			picture: new ApiError(500, 'no', 'no', undefined, false, false, undefined, reference)
		};
		await press('Take what is ticked');
		expect(toasts.items.map((one) => [one.message, one.reference])).toEqual([
			[
				`The details were saved, but the picture couldn't be downloaded. Reference: ${reference}.`,
				reference
			]
		]);
		toasts.clear();
	});

	it('says an entry with nothing for Sift to hold, and goes back to the answers', async () => {
		answers = [
			{
				box_id: 'b1',
				box_name: 'StashDB',
				problem: null,
				records: [{ ...RECORD, image_url: null, fields: { tattoos: 'none' } }]
			}
		];
		await draw();
		await candidate();
		expect(text()).toContain('That entry has no details Sift can use.');
		await press('Back');
		expect(document.querySelector('.found')).not.toBeNull();
	});
});

describe('opened for another record while the first is still being asked about', () => {
	const PIER = { ...RECORD, remote_id: 'r9', name: 'Mira Vance' };

	it("draws the open record's answers and links, whichever come last", async () => {
		const landing: Record<string, (answer: unknown) => void> = {};
		vi.mocked(api.get).mockImplementation(((
			path: string,
			options?: { query?: { term?: string } }
		) =>
			path === '/stash-boxes'
				? Promise.resolve({ boxes: [] })
				: new Promise((land: (answer: unknown) => void) => {
						landing[`${path} ${options?.query?.term ?? ''}`.trim()] = land;
					})) as never);
		const props = await draw();
		props.open = false;
		await settle();
		props.id = 'p2';
		props.name = 'Mira Vance';
		props.open = true;
		await settle();

		const said = (record: object) => ({
			answers: [{ box_id: 'b1', box_name: 'StashDB', problem: null, records: [record] }]
		});
		landing['/stash-boxes/search/person Mira Vance'](said(PIER));
		await settle();
		landing['/stash-boxes/search/person Wren Halloway'](said(RECORD));
		landing['/stash-boxes/links/person/p1']({ links: [LINK], items: [LINK] });
		await settle();
		expect(words(document.querySelector('.found button'))).toContain('Mira Vance');
		expect(document.querySelector('.linked')).toBeNull();
	});
});

describe('a take that lands once the sheet is on another record', () => {
	it('writes to the record it was pressed on, and leaves the open sheet alone', async () => {
		let land!: (answer: unknown) => void;
		const props = await draw();
		await candidate();
		sent.length = 0;
		vi.mocked(api.put).mockReturnValue(
			new Promise((yes: (answer: unknown) => void) => (land = yes)) as never
		);
		await press('Take what is ticked');
		props.open = false;
		await settle();
		props.id = 'p2';
		props.open = true;
		await settle();
		land({});
		await settle();
		expect(sent.filter((one) => one.endsWith('/take'))).toEqual([
			'post /stash-boxes/links/person/p1/b1/take'
		]);
		expect(props.open).toBe(true);
	});
});
