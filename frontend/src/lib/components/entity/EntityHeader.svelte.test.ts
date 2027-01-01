import { readFileSync } from 'node:fs';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { words as wordsOn } from '$lib/design/testing.svelte';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { reveal } from '$lib/shell/motion.svelte';

import BandHarness from './BandHarness.svelte';
import EntityHeader from './EntityHeader.svelte';
import type { Verb } from '$lib/components/common/verbs';
import codepoints from '$lib/generated/icon-codepoints.json';
import { toasts } from '$lib/shell/toasts.svelte';
import type { Frame } from '$lib/entity/cover-frame';

vi.mock('$lib/shell/motion.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/shell/motion.svelte')>();
	return { ...real, reveal: vi.fn(real.reveal) };
});

const VERBS: Verb[] = [
	{ id: 'share', label: 'Sharing', icon: 'group', run: () => {} },
	{ id: 'merge', label: 'Merge into\u2026', icon: 'merge', run: () => {} }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	localStorage.clear();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

function draw(props: Record<string, unknown>): void {
	drawn = mount(EntityHeader, {
		target: host,
		props: { name: 'Somebody', ...props }
	}) as Record<string, unknown>;
	flushSync();
}

function saysAnything(word: string): boolean {
	return [...host.querySelectorAll('button')].some((one) => (one.textContent ?? '').includes(word));
}

it('puts the page verbs behind one worded door rather than drawing each as a button', () => {
	draw({ options: VERBS, optionIds: ['e-1'] });

	expect(saysAnything('Options')).toBe(true);
	expect(saysAnything('Sharing')).toBe(false);
	expect(saysAnything('Merge into\u2026')).toBe(false);
});

it('draws no door on a page that can be edited and has nothing else to offer', () => {
	draw({
		options: [],
		mayEdit: true,
		record: createRawSnippet(() => ({ render: () => '<p></p>' }))
	});

	expect(saysAnything('Edit')).toBe(true);
	expect(saysAnything('Options')).toBe(false);
});

it('draws the labelled facts beside the name, with the rest of the record shut', () => {
	draw({
		facts: createRawSnippet(() => ({ render: () => '<p class="probe-facts">Facts</p>' })),
		record: createRawSnippet(() => ({ render: () => '<p class="probe-record">Record</p>' }))
	});
	expect(host.querySelector('.facts .probe-facts')).not.toBeNull();
	expect(host.querySelector('.about .probe-facts')).toBeNull();
	expect(host.querySelector('.probe-record')).toBeNull();
});

it('opens the rest of the record under More, inside the fold that moves', () => {
	draw({
		facts: createRawSnippet(() => ({ render: () => '<p class="probe-facts">Facts</p>' })),
		record: createRawSnippet(() => ({ render: () => '<p class="probe-record">Record</p>' }))
	});
	const more = [...host.querySelectorAll('button')].find(
		(one) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim() === 'Show more'
	);
	vi.mocked(reveal).mockClear();
	more?.click();
	flushSync();

	expect(host.querySelector('.facts .record-fold .probe-record')).not.toBeNull();
	expect(vi.mocked(reveal)).toHaveBeenCalled();
	const [, options] = vi.mocked(reveal).mock.calls[0];
	expect(options).toEqual({ pace: 'base' });
	expect(vi.mocked(reveal).mock.results[0].value.duration).toBe(200);
});

it('draws the O tally as the drop and its figure, and nothing for nought', () => {
	draw({ counts: 'On 546 files', oCount: 2 });

	const line = host.querySelector('.counts');
	expect(line?.textContent).toContain('On 546 files');
	expect(line?.textContent).not.toContain('O count');
	const tally = line?.querySelector('.o-tally');
	expect(tally?.textContent).toContain('2');
	expect(tally?.textContent).toContain(
		String.fromCodePoint(Number.parseInt(codepoints.water_drop, 16))
	);

	if (drawn) unmount(drawn);
	host.replaceChildren();
	draw({ counts: 'On 546 files', oCount: 0 });
	expect(host.querySelector('.counts .o-tally')).toBeNull();
});

it('names the door for the thing it is about, for somebody who cannot see the page', () => {
	draw({ options: VERBS });

	const trigger = [...host.querySelectorAll('button')].find((one) =>
		(one.textContent ?? '').includes('Options')
	);
	expect(trigger?.getAttribute('aria-label') ?? host.innerHTML).toContain('Somebody');
});

function collapser(): HTMLButtonElement | undefined {
	return [...host.querySelectorAll('button')].find((one) =>
		(one.getAttribute('aria-label') ?? '').endsWith('the details')
	);
}

it('offers a way to put the band away, on a page with no options and nothing to edit', () => {
	draw({});

	expect(collapser()).toBeDefined();
});

it('closes the band, takes it out of reach, and leaves the way back', () => {
	draw({ name: 'Somebody', options: VERBS, counts: 'On 12 items' });
	const band = () => host.querySelector('.band');
	expect(band()?.getAttribute('aria-hidden')).toBe('false');
	expect(band()?.classList.contains('open')).toBe(true);

	collapser()!.click();
	flushSync();

	expect(band()?.getAttribute('aria-hidden')).toBe('true');
	expect(band()?.classList.contains('open')).toBe(false);
	expect(host.querySelector('h1')).not.toBeNull();

	expect(collapser()).toBeDefined();
	expect(saysAnything('Options')).toBe(true);
	expect(band()?.contains(collapser()!)).toBe(false);
});

it('keeps the controls out of the band, so pressing the control cannot move it', () => {
	draw({ options: VERBS });

	const line = host.querySelector('.page-header');
	expect(line).not.toBeNull();
	expect(line!.querySelector('h1')?.textContent).toContain('Somebody');
	expect(line!.querySelector('.controls')).not.toBeNull();
	expect(host.querySelector('header.hero .controls')).toBeNull();
	expect(host.querySelector('header.hero h1')).toBeNull();

	collapser()!.click();
	flushSync();

	expect(host.querySelector('.page-header .controls')).not.toBeNull();
	expect(host.querySelector('.band')?.contains(host.querySelector('.page-header')!)).toBe(false);
	expect(host.querySelector('.band .controls')).toBeNull();
});

it('shows the act on the glyph rather than the state', () => {
	draw({ options: VERBS });
	const out = String.fromCodePoint(parseInt(codepoints.open_in_full, 16));
	const back = String.fromCodePoint(parseInt(codepoints.close_fullscreen, 16));
	expect(out).not.toBe(back);
	expect(collapser()!.textContent).toContain(out);

	collapser()!.click();
	flushSync();

	expect(collapser()!.textContent).toContain(back);
});

it('does not draw the page own band at all until the header band has been opened once', () => {
	localStorage.setItem('sift.entity.compact.entity', 'yes');
	draw({
		options: VERBS,
		underCover: createRawSnippet(() => ({ render: () => '<p>Identifies them well</p>' }))
	});

	expect(host.querySelector('.cover-column p')).toBeNull();

	collapser()!.click();
	flushSync();
	expect(host.querySelector('.cover-column p')?.textContent).toBe('Identifies them well');

	collapser()!.click();
	flushSync();
	expect(host.querySelector('.cover-column p')).not.toBeNull();
});

it('draws the other page band under the PICTURE, in the cover column', () => {
	draw({
		underCover: createRawSnippet(() => ({ render: () => '<p>13 confirmed</p>' }))
	});

	expect(host.querySelector('.cover-column > p')?.textContent).toBe('13 confirmed');
	expect(host.querySelector('.about p'), 'it landed in the name column').toBeNull();
});

it('is drawn exactly as it always was where a page passes no band at all', () => {
	draw({});

	const column = host.querySelector('.cover-column');
	expect(column?.children.length, 'something was added to the cover column').toBe(1);
	expect(column?.firstElementChild?.classList.contains('cover')).toBe(true);
});

it('and every other entity page really does pass no band', () => {
	for (const page of ['tags', 'collections', 'photo-sets', 'sites']) {
		const source = readFileSync(`src/routes/${page}/[id]/+page.svelte`, 'utf8');
		expect(source, `${page} does not draw the shared header`).toContain('EntityHeader');
		expect(source, `${page} passes a header band`).not.toContain('underCover');
		expect(source, `${page} passes the slot that was replaced`).not.toContain('underTags');
	}
});

it('names each stash-box that knows this thing, beside the heart and the stars', () => {
	draw({
		favorite: false,
		onfavorite: () => {},
		enrichedBy: [
			{ name: 'StashDB', box: 'stashdb' },
			{ name: 'PMVStash', box: 'pmvstash' }
		]
	});

	const group = host.querySelector('.opinions [aria-label="Enriched by"]');
	const marks = [...(group?.querySelectorAll('.mark') ?? [])];
	expect(marks.map((one) => one.getAttribute('aria-label'))).toEqual([
		'Enriched by Stash-box: StashDB',
		'Enriched by Stash-box: PMVStash'
	]);
});

it('draws the marks even where this kind of thing holds no opinion of its own', () => {
	draw({ enrichedBy: [{ name: 'StashDB', box: 'stashdb' }] });

	expect(host.querySelectorAll('.opinions .mark')).toHaveLength(1);
	expect(host.querySelector('.opinions button')).toBeNull();
});

it('draws no row at all for a thing nothing has described and nobody may rate', () => {
	draw({});

	expect(host.querySelector('.opinions')).toBeNull();
});

it('says which stash-box made this thing, under the marks', () => {
	draw({
		enrichedBy: [{ name: 'StashDB', box: 'stashdb' }],
		madeBy: {
			kind: 'stash_box',
			via: 'stash',
			box_id: 'b-1',
			box_name: 'FansDB',
			box_slug: 'fansdb'
		}
	});

	const line = host.querySelector('.made-by');
	expect(line?.textContent).toContain('Created by FansDB');
	expect(line?.querySelector('[aria-label="Created by Stash-box: FansDB"]')).not.toBeNull();
});

it('says CREATED by on the maker line, where the marks above it say enriched by', () => {
	draw({
		enrichedBy: [{ name: 'StashDB', box: 'stashdb' }],
		madeBy: {
			kind: 'stash_box',
			via: 'stash',
			box_id: 'b-2',
			box_name: 'PMVStash',
			box_slug: 'pmvstash'
		}
	});

	const made = host.querySelector('.made-by .marks');
	expect(made?.getAttribute('aria-label')).toBe('Created by');
	expect(made?.querySelector('.mark')?.getAttribute('aria-label')).toBe(
		'Created by Stash-box: PMVStash'
	);

	const described = host.querySelector('.opinions .marks');
	expect(described?.getAttribute('aria-label')).toBe('Enriched by');
	expect(described?.querySelector('.mark')?.getAttribute('aria-label')).toBe(
		'Enriched by Stash-box: StashDB'
	);
});

it('says which of its own passes made a thing, with that pass mark beside it', () => {
	draw({
		madeBy: { kind: 'sift', via: 'folder', box_id: null, box_name: null, box_slug: null }
	});

	const line = host.querySelector('.made-by');
	expect(line?.textContent).toContain('Created by Sift, from a folder name');
	expect(line?.querySelector('.mark')).not.toBeNull();
});

it('draws a tag Sift made for a copy in the glyph and words of the act that made the copy', () => {
	for (const [act, said] of [
		['compress', 'Created by Sift, while compressing files'],
		['edit', 'Created by Sift, while editing files']
	] as const) {
		draw({
			madeBy: { kind: 'sift', via: 'produced', act, box_id: null, box_name: null, box_slug: null }
		});
		const line = host.querySelector('.made-by');
		expect(line?.textContent).toContain(said);
		expect(line?.querySelector('.mark')?.getAttribute('aria-label')).toBe(said);
		expect(line?.querySelector('.mark .icon')?.textContent).toBe(
			String.fromCodePoint(
				parseInt(codepoints[act === 'compress' ? 'compress' : 'design_services'], 16)
			)
		);
		if (drawn) unmount(drawn);
		drawn = null;
	}
});

it('names a download as the pass it is, which no folder word could say', () => {
	draw({ madeBy: { kind: 'sift', via: 'download', box_id: null, box_name: null, box_slug: null } });
	expect(host.querySelector('.made-by')?.textContent).toContain('Created by Sift, from a download');
});

it('says YOU to the account that made it, with no mark beside the words', () => {
	draw({ madeBy: { kind: 'you', via: null, box_id: null, box_name: null, box_slug: null } });
	const line = host.querySelector('.made-by');
	expect(line?.textContent).toContain('Created by you');
	expect(line?.querySelector('.mark')).toBeNull();
	expect(line?.querySelector('.marks')).toBeNull();
});

it('says a stash-box since removed in words alone', () => {
	draw({
		madeBy: { kind: 'stash_box', via: 'stash', box_id: null, box_name: null, box_slug: null }
	});
	const line = host.querySelector('.made-by');
	expect(line?.textContent).toContain('Created by a stash-box');
	expect(line?.querySelector('.marks')).toBeNull();
});

it('never names another account, only that one made it', () => {
	draw({
		madeBy: { kind: 'another_user', via: null, box_id: null, box_name: null, box_slug: null }
	});
	expect(host.querySelector('.made-by')?.textContent).toContain('Created by another user');
});

it('says nothing at all about who made a thing nothing recorded', () => {
	draw({ enrichedBy: [{ name: 'StashDB', box: 'stashdb' }] });

	expect(host.querySelector('.made-by')).toBeNull();
});

it('draws the kind glyph inside the heading, before the name', () => {
	draw({ icon: 'shoppingmode' });

	const heading = host.querySelector('h1');
	expect(heading).not.toBeNull();
	const mark = heading?.querySelector('.icon');
	expect(mark).not.toBeNull();
	expect(mark?.textContent).toBe(String.fromCodePoint(parseInt(codepoints.shoppingmode, 16)));
	expect(mark?.getAttribute('aria-hidden')).toBe('true');
});

it('draws no column beside the name until the record itself is showing', () => {
	draw({
		record: createRawSnippet(() => ({ render: () => '<p data-record>Born somewhere</p>' }))
	});

	expect(host.querySelector('.facts')).toBeNull();
	expect(host.querySelector('[data-record]')).toBeNull();
});

it('stands the screen on the same picture the header draws beside the name', () => {
	const host2 = document.createElement('div');
	document.body.append(host2);
	const band = mount(BandHarness, { target: host2, props: { coverAssetId: 'a-1' } });
	flushSync();

	const backdrop = host2.querySelector('.frame-backdrop');
	const picture = backdrop?.querySelector('img');
	expect(picture?.getAttribute('src')).toBe('/api/assets/a-1/thumb');

	const drawnSources = [...host2.querySelectorAll('img')].map((one) => one.getAttribute('src'));
	expect(drawnSources.filter((src) => src === '/api/assets/a-1/thumb').length).toBe(2);

	expect(backdrop?.getAttribute('aria-hidden')).toBe('true');
	expect(picture?.getAttribute('alt')).toBe('');

	unmount(band);
	flushSync();
	expect(host2.querySelector('.frame-backdrop')).toBeNull();
	host2.remove();
});

it.each([
	['a chosen file', { coverAssetId: 'a-1' }],
	['an upload', { coverUploadId: 'u-1' }]
])("stands an entity's page on its own cover, not on the file's still: %s", (_what, cover) => {
	drawn = mount(BandHarness, {
		target: host,
		props: { coverHref: '/people/p-1', ...cover }
	}) as Record<string, unknown>;
	flushSync();

	const beside = host.querySelector('img.picture')?.getAttribute('src');
	expect(beside).toContain('/api/people/p-1/cover');
	expect(host.querySelector('.frame-backdrop img')?.getAttribute('src')).toBe(beside);
});

it('draws no ground at all for a thing with no picture', () => {
	const host2 = document.createElement('div');
	document.body.append(host2);
	const band = mount(BandHarness, { target: host2, props: { counts: 'On 12 items' } });
	flushSync();

	expect(host2.querySelector('.frame-backdrop')).toBeNull();

	unmount(band);
	host2.remove();
});

it('draws the shipped pack picture as a mark rather than as a photograph of the site', () => {
	draw({
		name: 'Quillhouse',
		coverHref: '/sites/01ABC',
		siteName: 'Quillhouse',
		siteIcon: true
	});
	const picture = host.querySelector('img.picture');
	expect(picture?.classList.contains('mark')).toBe(true);
});

it("puts the logo's token on the pack picture's address, so the header's logo is kept", () => {
	draw({
		name: 'Quillhouse',
		coverHref: '/sites/01ABC',
		siteName: 'Quillhouse',
		siteIcon: '0.1.171-abcdef0123456789',
		art: 'f7'
	});
	expect(host.querySelector('img.picture')?.getAttribute('src')).toBe(
		'/api/sites/01ABC/cover?v=f7.0.1.171-abcdef0123456789'
	);
});

it('draws a chosen cover as the frame it is, which is cropped to the box', () => {
	draw({
		name: 'Quillhouse',
		coverHref: '/sites/01ABC',
		coverAssetId: '01DEF',
		siteName: 'Quillhouse',
		siteIcon: true
	});
	const picture = host.querySelector('img.picture');
	expect(picture?.classList.contains('mark')).toBe(false);
});

it('offers Cancel and then Save while the record is being edited', () => {
	draw({
		record: createRawSnippet(() => ({ render: () => '<p>the record</p>' })),
		mayEdit: true,
		editing: true,
		saveForm: 'a-record-form'
	});

	const words = [...host.querySelectorAll('button')]
		.map((one) => one.querySelector('.label')?.textContent?.trim())
		.filter((one) => one === 'Cancel' || one === 'Save');
	expect(words).toEqual(['Cancel', 'Save']);

	const save = [...host.querySelectorAll('button')].find(
		(one) => one.querySelector('.label')?.textContent?.trim() === 'Save'
	) as HTMLButtonElement;
	expect(save.getAttribute('form')).toBe('a-record-form');
	expect(save.getAttribute('type')).toBe('submit');
});

it('draws neither of them for somebody who may not edit', () => {
	draw({
		record: createRawSnippet(() => ({ render: () => '<p>the record</p>' })),
		mayEdit: false
	});

	expect(saysAnything('Edit')).toBe(false);
	expect(saysAnything('Save')).toBe(false);
});

function removeButton(): HTMLButtonElement | null {
	return host.querySelector<HTMLButtonElement>('button[aria-label="Remove the cover"]');
}

it('offers to remove a chosen cover, and only a chosen one, to somebody who may edit', () => {
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', mayEdit: true, oncover });
	expect(removeButton()).not.toBeNull();

	unmount(drawn as Record<string, unknown>);
	draw({ coverHref: '/sites/s1', siteIcon: 'tok', mayEdit: true, oncover });
	expect(removeButton()).toBeNull();

	unmount(drawn as Record<string, unknown>);
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', mayEdit: false, oncover });
	expect(removeButton()).toBeNull();

	unmount(drawn as Record<string, unknown>);
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', mayEdit: true });
	expect(removeButton()).toBeNull();
	drawn = null;
	host.replaceChildren();
});

function declared(selector: string): Record<string, string> {
	const source = readFileSync('src/lib/components/entity/EntityCover.svelte', 'utf8');
	const style = source.slice(source.indexOf('<style')).replace(/\/\*[\s\S]*?\*\//g, '');
	const said: Record<string, string> = {};
	for (const [, selectors, body] of style.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
		const members = selectors.split(',').map((one) => one.trim());
		if (!members.includes(selector)) continue;
		for (const line of body.split(';')) {
			const [property, ...value] = line.split(':');
			if (value.length > 0) said[property.trim()] = value.join(':').trim();
		}
	}
	return said;
}

it('puts the remove control in the BOTTOM-LEFT corner of the cover, the pencil bottom-right', () => {
	const remove = declared('.cover :global(.remove-cover)');
	expect(remove['inset-block-end']).toBe('var(--space-2)');
	expect(remove['inset-block-start'] ?? 'auto').toBe('auto');
	expect(remove['inset-inline-start']).toBe('var(--space-2)');
	expect(remove['inset-inline-end']).toBe('auto');

	const pencil = declared('.cover :global(.pencil)');
	expect(pencil['inset-block-end']).toBe('var(--space-2)');
	expect(pencil['inset-inline-end']).toBe('var(--space-2)');
});

it('takes a file off immediately and offers Undo, which writes the same file and moment back', async () => {
	toasts.clear();
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', coverAtMs: 1500, mayEdit: true, oncover });

	removeButton()?.click();
	await vi.waitFor(() => expect(toasts.items.map((one) => one.message)).toContain('Cover removed'));
	expect(oncover).toHaveBeenCalledWith(null, null);

	const said = toasts.items.find((one) => one.message === 'Cover removed');
	expect(said?.action?.label).toBe('Undo');
	said?.action?.run();
	expect(oncover).toHaveBeenLastCalledWith('a1', 1500, { frame: null });
	toasts.clear();
});

it('asks before an uploaded picture goes, because nothing can put it back', async () => {
	toasts.clear();
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverUploadId: 'u1', mayEdit: true, oncover });

	removeButton()?.click();
	flushSync();
	expect(oncover).not.toHaveBeenCalled();
	const question = document.body.querySelector('[role="alertdialog"], [role="dialog"]');
	expect(question?.textContent).toContain('also permanently deletes it');
	expect(question?.textContent).toContain('Delete this cover?');

	const confirm = [...document.body.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === 'Delete'
	);
	confirm?.click();
	await vi.waitFor(() => expect(oncover).toHaveBeenCalledWith(null, null));
	await vi.waitFor(() => expect(toasts.items.map((one) => one.message)).toContain('Cover removed'));
	expect(toasts.items.find((one) => one.message === 'Cover removed')?.action).toBeUndefined();
	toasts.clear();
});

function reframeButton(): HTMLButtonElement | null {
	return host.querySelector<HTMLButtonElement>('button[aria-label="Reframe the cover"]');
}

function pictureLoads(width: number, height: number): void {
	const measure = document.body.querySelector<HTMLImageElement>('img.measure');
	expect(measure, 'the editor fetches the whole picture').not.toBeNull();
	Object.defineProperty(measure, 'naturalWidth', { value: width });
	Object.defineProperty(measure, 'naturalHeight', { value: height });
	measure?.dispatchEvent(new Event('load'));
	flushSync();
}

function press(grip: string, key: string, shiftKey = false): void {
	const handle = document.body.querySelector<HTMLElement>(`[data-grip="${grip}"]`);
	expect(handle, `the crop rectangle has a ${grip} grip`).not.toBeNull();
	handle?.dispatchEvent(new KeyboardEvent('keydown', { key, shiftKey, bubbles: true }));
	flushSync();
}

function saveButton(): HTMLButtonElement | undefined {
	return [...document.body.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => wordsOn(one) === 'Save'
	);
}

it('offers to reframe a chosen cover, and only a chosen one', () => {
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', mayEdit: true, oncover });
	expect(reframeButton()).not.toBeNull();

	unmount(drawn as Record<string, unknown>);
	draw({ coverHref: '/sites/s1', siteIcon: 'tok', mayEdit: true, oncover });
	expect(reframeButton()).toBeNull();

	unmount(drawn as Record<string, unknown>);
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', oncover });
	expect(reframeButton(), 'a guest reframes nothing').toBeNull();
});

it('frames over the WHOLE picture and saves the window through the cover write', async () => {
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', coverAtMs: 1500, mayEdit: true, oncover });

	reframeButton()?.click();
	flushSync();
	const measure = document.body.querySelector<HTMLImageElement>('img.measure');
	expect(measure?.getAttribute('src')).toContain('whole=1');
	pictureLoads(1600, 900);

	press('move', 'ArrowRight');
	saveButton()?.click();

	await vi.waitFor(() => expect(oncover).toHaveBeenCalled());
	const [assetId, atMs, more] = oncover.mock.calls[0] as unknown as [
		string,
		number,
		{ frame: { x: number; w: number; h: number } }
	];
	expect([assetId, atMs]).toEqual(['a1', 1500]);
	expect(more.frame.h).toBe(1);
	expect(more.frame.x + more.frame.w / 2).toBeCloseTo(0.51, 2);
});

it('writes nothing when the window was not moved', async () => {
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', mayEdit: true, oncover });

	reframeButton()?.click();
	flushSync();
	pictureLoads(1600, 900);
	saveButton()?.click();
	flushSync();

	expect(oncover).not.toHaveBeenCalled();
});

it('reframes an uploaded cover by naming the upload, never a file', async () => {
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverUploadId: 'u1', mayEdit: true, oncover });

	reframeButton()?.click();
	flushSync();
	pictureLoads(900, 1600);
	press('se', 'ArrowLeft', true);
	saveButton()?.click();

	await vi.waitFor(() => expect(oncover).toHaveBeenCalled());
	const [assetId, atMs, more] = oncover.mock.calls[0] as unknown as [
		null,
		null,
		{ uploadId: string; frame: { x: number; y: number; w: number } }
	];
	expect([assetId, atMs, more.uploadId]).toEqual([null, null, 'u1']);
	expect(more.frame.w).toBeLessThan(1);
	expect([more.frame.x, more.frame.y]).toEqual([0, 0.125]);
});

it('draws the cover through an address that names its window', () => {
	const frame = { x: 0.125, y: 0, w: 0.5, h: 0.6667 };
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', coverFrame: frame, art: 's1' });
	const sources = [...host.querySelectorAll('img')].map((one) => one.getAttribute('src') ?? '');
	expect(sources.some((one) => one.includes(encodeURIComponent('s1.a1.f1250-0-5000-6667')))).toBe(
		true
	);
});

it("reframes with the picture editor's own crop control, held to the cover's 3:4", async () => {
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', mayEdit: true, oncover });

	reframeButton()?.click();
	flushSync();
	pictureLoads(1600, 900);

	const grips = [...document.body.querySelectorAll('[data-grip]')].map((one) =>
		one.getAttribute('data-grip')
	);
	expect(grips.sort()).toEqual(['e', 'move', 'n', 'ne', 'nw', 's', 'se', 'sw', 'w']);
	expect(document.body.querySelector('.marquee')).not.toBeNull();
	expect(document.body.querySelector('[aria-roledescription="frame"]')).toBeNull();
	expect(
		document.body.querySelector('input[type="range"]'),
		'no zoom slider of its own'
	).toBeNull();
	const words = [...document.body.querySelectorAll('button')].map((one) => one.textContent?.trim());
	expect(words).toContain('Cancel');

	press('e', 'ArrowLeft', true);
	saveButton()?.click();

	await vi.waitFor(() => expect(oncover).toHaveBeenCalled());
	const more = (oncover.mock.calls[0] as unknown as [string, null, { frame: Frame }])[2];
	expect((more.frame.w * (1600 / 900)) / more.frame.h).toBeCloseTo(3 / 4, 3);
	expect(more.frame.w).toBeLessThan(largestWide());
});

it('stops the frame at a quarter of its largest, where the cover would only be a blur', async () => {
	const oncover = vi.fn(async () => {});
	draw({ coverHref: '/people/p1', coverAssetId: 'a1', mayEdit: true, oncover });

	reframeButton()?.click();
	flushSync();
	pictureLoads(1600, 900);
	for (let times = 0; times < 40; times += 1) press('se', 'ArrowLeft', true);
	saveButton()?.click();

	await vi.waitFor(() => expect(oncover).toHaveBeenCalled());
	const more = (oncover.mock.calls[0] as unknown as [string, null, { frame: Frame }])[2];
	expect(more.frame.w).toBeCloseTo(largestWide() / 4, 3);
	expect(more.frame.h).toBeCloseTo(1 / 4, 3);
	expect([more.frame.x + more.frame.w / 2 < 0.5, more.frame.y]).toEqual([true, 0]);
});

function largestWide(): number {
	return 3 / 4 / (1600 / 900);
}

it('draws a Site network mark beside the name, and none for nought', () => {
	draw({ name: 'Northlight Group', sitesWithin: 4 });
	expect(host.querySelector('.network-mark')?.textContent).toContain('4 Sites within');
	unmount(drawn!);
	drawn = null;
	draw({ name: 'Northlight Group', sitesWithin: 0 });
	expect(host.querySelector('.network-mark')).toBeNull();
});

it('keeps the scrim under a cover press when the pointer is on it', () => {
	const style = readFileSync('src/lib/components/entity/EntityCover.svelte', 'utf8');
	for (const press of ['pencil', 'remove-cover', 'reframe']) {
		expect(style).toContain(`.cover :global(.${press}:hover:not(:disabled))`);
		expect(style).toContain(`.cover :global(.${press}:active:not(:disabled))`);
	}
	expect(style).toContain(
		'background: color-mix(in srgb, currentColor var(--layer-hover), var(--sift-scrim));'
	);
	expect(style).toContain(
		'background: color-mix(in srgb, currentColor var(--layer-pressed), var(--sift-scrim));'
	);
});

describe('on a phone', () => {
	const record = createRawSnippet(() => ({ render: () => '<p class="probe-record">Record</p>' }));
	const summary = createRawSnippet(() => ({ render: () => '<p class="probe-names">Names</p>' }));

	beforeEach(() => {
		phoneWidth.yes = true;
	});

	afterEach(() => {
		phoneWidth.yes = false;
		document.body.innerHTML = '';
	});

	const door = () =>
		host.querySelector<HTMLButtonElement>('button[aria-label="Options"]') as HTMLButtonElement;

	function openDoor(): HTMLElement[] {
		door().dispatchEvent(
			new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerType: 'mouse' })
		);
		flushSync();
		return [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
	}

	const row = (rows: HTMLElement[], word: string) =>
		rows.find((one) => wordsOn(one).includes(word)) as HTMLElement;

	function press(one: HTMLElement): void {
		one.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		flushSync();
	}

	it('draws the picture, the name, the counts and the opinions, and nothing else', () => {
		draw({
			options: VERBS,
			mayEdit: true,
			record,
			summary,
			counts: 'On 53 files',
			onfavorite: () => {},
			onrate: () => {},
			ontag: () => {}
		});
		expect(host.querySelector('.picture .cover.small')).not.toBeNull();
		expect(host.querySelector('.counts')?.textContent).toContain('On 53 files');
		expect(host.querySelector('.opinions')).not.toBeNull();
		expect(host.querySelector('.band')).toBeNull();
		expect(host.querySelector('.probe-names')).toBeNull();
		expect(host.querySelector('.tags')).toBeNull();
		expect(saysAnything('Edit')).toBe(false);
		expect(saysAnything('Show more')).toBe(false);
	});

	it('puts Edit, the verbs and the details behind the one door, Delete off the foot', () => {
		draw({ options: VERBS, mayEdit: true, record, ondelete: async () => {} });
		expect(openDoor().map((one) => wordsOn(one))).toEqual([
			'Delete',
			'Edit',
			'Sharing',
			'Merge into\u2026',
			'Show the details'
		]);
	});

	it('opens the details from the door, and remembers them apart from the desk', () => {
		draw({ record, summary });
		press(row(openDoor(), 'Show the details'));
		expect(host.querySelector('.band')?.classList.contains('open')).toBe(true);
		expect(host.querySelector('.probe-names')).not.toBeNull();
		expect(host.querySelector('.picture')).toBeNull();
		expect(localStorage.getItem('sift.entity.phone.entity')).toBe('no');
		expect(localStorage.getItem('sift.entity.compact.entity')).toBeNull();
	});

	it('edits with the whole band up, and Cancel in the row', () => {
		draw({ record, mayEdit: true, saveForm: 'form', onpicture: () => {} });
		press(row(openDoor(), 'Edit'));
		expect(saysAnything('Cancel')).toBe(true);
		expect(saysAnything('Save')).toBe(true);
		expect(host.querySelector('.cover.editing')).not.toBeNull();
		expect(host.querySelector('.band')?.getAttribute('aria-hidden')).toBe('false');
	});

	it('offers a guest no Edit', () => {
		draw({ record });
		expect(openDoor().map((one) => wordsOn(one))).toEqual(['Show the details']);
	});
});
