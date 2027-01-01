import { readFileSync } from 'node:fs';

import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import AssetView from './AssetView.svelte';
import ConfirmDialog from './common/ConfirmDialog.svelte';
import { api } from '$lib/api/client';
import { libraryChanges } from '$lib/library/changes.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { finger } from '$lib/components/player/finger.svelte';
import { pictureUp } from '$lib/design/testing-picture';

const served = vi.hoisted(() => ({
	detail: {} as Record<string, unknown>,
	people: [] as Record<string, unknown>[],
	filings: [] as Record<string, unknown>[],
	collections: { items: [] as Record<string, unknown>[] },
	photoSets: { items: [] as Record<string, unknown>[] },
	tags: [] as Record<string, unknown>[],
	copied: [] as string[],
	copyWorks: true
}));

const shouted = vi.hoisted(() => [] as { words: string }[]);

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, canSave: false } }));

vi.mock('$app/state', () => ({
	page: { route: { id: '/browse' }, url: new URL('http://localhost/browse'), state: {} }
}));

vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: {
		show: (words: string) => {
			shouted.push({ words });
		}
	}
}));

vi.mock('$lib/shell/clipboard', () => ({
	copyText: async (text: string) => {
		served.copied.push(text);
		return served.copyWorks;
	}
}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) => {
			if (path.endsWith('/people')) return served.people;
			if (path.endsWith('/filings')) return served.filings;
			if (path.endsWith('/tags')) return served.tags;
			if (path === '/collections') return served.collections;
			if (path === '/photo-sets') return served.photoSets;
			if (path === '/songs') return { items: [] };
			if (path === '/records/fields') return { subjects: {} };
			if (path.endsWith('/faces')) return { faces: [], looked: true };
			if (path.startsWith('/assets/')) return served.detail;
			return [];
		}),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {}
}));

function detail(over: Record<string, unknown> = {}) {
	return {
		id: 'a-1',
		media_type: 'image',
		filename: 'a-picture.jpg',
		original_filename: null,
		concealed: false,
		favorite: false,
		rating: null,
		hidden: false,
		hidden_here: false,
		shared: false,
		restricted: false,
		shared_here: false,
		restricted_here: false,
		added_at: 1_700_000_000,
		duration_ms: null,
		width: 1920,
		height: 1080,
		enriched: [],
		enriched_by: [],
		links: [],
		playback_repair: null,
		sprite: null,
		art: null,
		...over
	};
}

let instance: ReturnType<typeof mount> | null = null;
let host: HTMLElement;

beforeEach(() => {
	served.people = [];
	served.filings = [];
	served.collections = { items: [] };
	served.photoSets = { items: [] };
	served.tags = [];
	host = document.createElement('div');
	document.body.appendChild(host);
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
});

async function show(props: Record<string, unknown>): Promise<void> {
	instance = mount(AssetView, { target: host, props: { id: 'a-1', ...props } });
	await vi.waitFor(() => {
		flushSync();
		if (!host.querySelector('.stage')) throw new Error('nothing drawn yet');
	});
	pictureUp(host);
}

describe('a hidden file reached by stepping', () => {
	it('keeps the stage and says what it is instead of replacing the view', async () => {
		served.detail = detail({ concealed: true });
		await show({ onnext: () => {}, onprevious: () => {} });

		expect(host.querySelector('.stage')).not.toBeNull();
		expect(host.textContent).toContain('Unlock Hidden with your PIN to see it');
	});

	it('keeps Previous and Next, so stepping past it works', async () => {
		served.detail = detail({ concealed: true });
		const onnext = vi.fn();
		await show({ onnext, onprevious: () => {} });

		const next = host.querySelector('[aria-label="Next"]');
		if (!(next instanceof HTMLElement)) throw new Error('there is no way onwards');
		(next.closest('button') as HTMLButtonElement).click();
		flushSync();

		expect(onnext).toHaveBeenCalled();
		expect(host.querySelector('[aria-label="Previous"]')).not.toBeNull();
	});

	it('keeps the whole bar with nowhere to step, every press dimmed with the reason', async () => {
		served.detail = detail({ concealed: true });
		await show({});

		const play = host.querySelector('.player-bar button.play') as HTMLButtonElement | null;
		expect(play?.disabled).toBe(true);
		expect(play?.getAttribute('aria-label')).toBe('This file is hidden');
		const hidden = host.querySelectorAll('.player-bar button[aria-label="This file is hidden"]');
		expect(hidden.length).toBeGreaterThanOrEqual(5);
		expect([...hidden].every((one) => (one as HTMLButtonElement).disabled)).toBe(true);
		const steps = ['This is the first file', 'This is the last file'];
		const reasons = new Set(
			[...host.querySelectorAll('.player-bar button:disabled')]
				.map((one) => one.getAttribute('aria-label'))
				.filter((words) => !steps.includes(words ?? ''))
		);
		expect([...reasons]).toEqual(['This file is hidden']);
	});

	it('says nothing else about it: no controls, no rows, no record', async () => {
		served.detail = detail({ concealed: true });
		await show({ onnext: () => {}, onprevious: () => {} });

		expect(host.querySelector('.acts')).toBeNull();
		expect(host.querySelector('.entities')).toBeNull();
		expect(host.querySelector('.below')).toBeNull();
	});

	it('draws the controls and everything under them for a file that is not hidden', async () => {
		served.detail = detail();
		await show({});

		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.acts')) throw new Error('no controls yet');
		});
		expect(host.querySelector('.record')).not.toBeNull();
	});
});

describe('the rows under the player', () => {
	it('draws a person as the shared chip, not as a pill of this screen own', async () => {
		served.people = [
			{ id: 'p-1', name: 'Marla Quist', cover_asset_id: null, automatic: false, source: null }
		];
		served.detail = detail();
		await show({});

		const rows = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector('.entities');
			if (!found) throw new Error('no rows yet');
			return found;
		});

		const chip = rows.querySelector('.chip');
		expect(chip).not.toBeNull();
		expect(chip?.querySelector('.shot')).not.toBeNull();
		expect(rows.querySelector('.person')).toBeNull();
	});

	it('gives each kind a row of its own, in the order the question is asked', async () => {
		served.people = [
			{ id: 'p-1', name: 'Marla Quist', cover_asset_id: null, automatic: false, source: null }
		];
		served.filings = [
			{
				username_id: 'ac-1',
				username: null,
				person_id: null,
				site: 'Bramblecast',
				site_id: 'pf-1',
				source: null
			}
		];
		served.collections = { items: [{ id: 'c-1', name: 'Keepers' }] };
		served.photoSets = { items: [{ id: 'ps-1', name: 'Beach morning' }] };
		served.tags = [{ id: 't-1', name: 'rooftop' }];
		served.detail = detail();
		await show({});

		await vi.waitFor(() => {
			flushSync();
			if (host.querySelectorAll('.entity-row').length < 5) throw new Error('not all drawn');
		});
		const named = [...host.querySelectorAll('.entity-row [role="img"]')].map((one) =>
			one.getAttribute('aria-label')
		);
		expect(named).toEqual(['People', 'Sites', 'Collections', 'Photo Sets', 'Tags']);
	});

	it('draws no row for a kind the file has none of', async () => {
		served.people = [
			{ id: 'p-1', name: 'Marla Quist', cover_asset_id: null, automatic: false, source: null }
		];
		served.detail = detail();
		await show({});

		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.entity-row')) throw new Error('no rows yet');
		});
		const named = [...host.querySelectorAll('.entity-row [role="img"]')].map((one) =>
			one.getAttribute('aria-label')
		);
		expect(named).not.toContain('Sites');
		expect(named).not.toContain('Collections');
		expect(named).not.toContain('Photo sets');
		expect(named, 'the empty Tags row is still drawn').not.toContain('Tags');
	});

	it('carries the file name at the head of the action row', async () => {
		served.detail = detail({ filename: 'a-picture.jpg' });
		await show({});

		const acts = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector('.acts');
			if (!found) throw new Error('no controls yet');
			return found;
		});
		expect(acts.querySelector('.filename')?.textContent?.trim()).toBe('a-picture.jpg');
	});

	it("puts the heart and the stars in front of Add to, at the row's trailing end", async () => {
		await show({});

		const ends = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector('.ends');
			if (!found) throw new Error('no controls yet');
			return found;
		});
		const order = [...ends.querySelectorAll('button')].map((one) =>
			(one.getAttribute('aria-label') ?? one.textContent ?? '').replace(/[^\x20-\x7e]/g, '').trim()
		);
		expect(order).toEqual([
			'Add to favorites',
			'This file: not rated',
			'O counter: 0',
			'Add to',
			'Options for this file'
		]);
	});

	it('gives the fold control a ground rather than an underline on hover', async () => {
		await show({});

		const fold = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector<HTMLElement>('.acts > button[aria-expanded]');
			if (!found) throw new Error('no fold control yet');
			return found;
		});

		expect(fold.classList.contains('ghost')).toBe(true);
		expect(fold.classList.contains('quiet')).toBe(false);
	});

	it('copies the name when the name is pressed, and says so for a beat', async () => {
		served.copied.length = 0;
		served.copyWorks = true;
		served.detail = detail({ filename: 'a-picture.jpg' });
		await show({});
		const name = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector<HTMLElement>('.filename');
			if (!found) throw new Error('no name yet');
			return found;
		});
		expect(name.tagName, 'the name is not something to press').toBe('BUTTON');

		name.click();

		await vi.waitFor(() => {
			flushSync();
			expect(served.copied).toEqual(['a-picture.jpg']);
		});
	});

	it('leaves the label up after the press, so the word "Copied" is there to read', async () => {
		served.copied.length = 0;
		served.copyWorks = true;
		served.detail = detail({ filename: 'a-picture.jpg' });
		await show({});
		const name = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector<HTMLElement>('.filename');
			if (!found) throw new Error('no name yet');
			return found;
		});

		name.closest('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		const bubble = await vi.waitFor(() => {
			flushSync();
			const found = document.querySelector('[role="tooltip"]');
			if (!found) throw new Error('no label yet');
			return found;
		});
		expect(bubble.textContent?.trim()).toBe('Copy');

		name.click();

		await vi.waitFor(() => {
			flushSync();
			const still = document.querySelector('[role="tooltip"]');
			if (!still) throw new Error('the label was taken away by the press');
			expect(still.textContent).toContain('Copied');
		});
	});

	it('says nothing was copied rather than claiming it was', async () => {
		served.copied.length = 0;
		served.copyWorks = false;
		served.detail = detail({ filename: 'a-picture.jpg' });
		await show({});
		const name = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector<HTMLElement>('.filename');
			if (!found) throw new Error('no name yet');
			return found;
		});

		name.click();

		await vi.waitFor(() => {
			flushSync();
			expect(shouted.map((one) => one.words)).toContain("The filename couldn't be copied");
		});
	});

	it('wears the marks saying what wrote to it, beside the name', async () => {
		served.detail = detail({
			enriched_by: [
				{ via: 'stash', name: 'Bramblecast' },
				{ via: 'faces', name: null }
			]
		});
		await show({});

		const marks = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector('.named [role="group"]');
			if (!found) throw new Error('no marks yet');
			return found;
		});
		const said = [...marks.querySelectorAll('[role="img"]')].map((one) =>
			one.getAttribute('aria-label')
		);
		expect(said).toEqual(['Enriched by Stash-box: Bramblecast', 'Enriched by Sift, from a face']);
	});

	it('draws a site by its own mark, and what the file is part of by its cover', async () => {
		served.filings = [
			{
				username_id: 'ac-1',
				username: '@quill',
				person_id: null,
				site: 'Bramblecast',
				site_id: 'pf-1',
				source: null
			}
		];
		served.photoSets = { items: [{ id: 'ps-1', name: 'Beach morning' }] };
		served.detail = detail();
		await show({});

		const filed = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector('.entities .chip');
			if (!found) throw new Error('no site chip yet');
			return found;
		});
		expect(filed.querySelector('.shot')).not.toBeNull();
		expect(filed.textContent).toContain('Bramblecast');
		expect(filed.textContent).not.toContain('@quill');

		const set = [...host.querySelectorAll('.entities .chip')].find((one) =>
			one.textContent?.includes('Beach morning')
		);
		expect(set?.querySelector('.shot')).not.toBeNull();
	});

	it('wraps every entity chip in the same hover target, which is what levels the rows', async () => {
		served.people = [
			{ id: 'p-1', name: 'Marla Quist', cover_asset_id: null, automatic: false, source: null }
		];
		served.filings = [
			{
				username_id: 'ac-1',
				username: null,
				person_id: null,
				site: 'Bramblecast',
				site_id: 'pf-1',
				source: null
			}
		];
		served.collections = { items: [{ id: 'c-1', name: 'Keepers' }] };
		served.tags = [{ id: 't-1', name: 'rooftop' }];
		served.detail = detail();
		await show({});

		await vi.waitFor(() => {
			flushSync();
			if (host.querySelectorAll('.entities .hovered').length < 4) throw new Error('not all drawn');
		});
		const chips = [...host.querySelectorAll('.entities .chip')];
		const wrapped = chips.filter((one) => one.closest('.hovered') !== null);
		expect(wrapped).toHaveLength(4);
		expect(chips.filter((one) => one.closest('.hovered') === null)).toHaveLength(0);
		expect(host.textContent).not.toContain('Added ');
	});

	it('draws the record as panes with no cap and no way out to offer', async () => {
		served.detail = detail();
		await show({});

		const panes = await vi.waitFor(() => {
			flushSync();
			const found = host.querySelector('.panes');
			if (!found) throw new Error('no record yet');
			return found;
		});

		expect(panes.classList.contains('fixed')).toBe(false);
		expect(host.textContent).not.toContain('See more');
		expect(host.querySelector('[role="tablist"]')).not.toBeNull();
	});
});

describe('the band after a pick', () => {
	async function libraryMoved(): Promise<void> {
		libraryChanges.changed();
		flushSync();
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.entities')) throw new Error('no rows yet');
		});
	}

	it('shows a tag put on the file without waiting for a reload', async () => {
		served.tags = [];
		served.detail = detail();
		await show({});

		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.acts')) throw new Error('nothing drawn yet');
		});
		expect(host.textContent).not.toContain('rooftop');

		served.tags = [{ id: 't-1', name: 'rooftop' }];
		await libraryMoved();

		await vi.waitFor(() => {
			flushSync();
			if (!host.textContent?.includes('rooftop')) throw new Error('the band has not caught up');
		});
	});

	it('shows a person filed under the file the same way', async () => {
		served.people = [];
		served.detail = detail();
		await show({});

		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.acts')) throw new Error('nothing drawn yet');
		});
		expect(host.textContent).not.toContain('Marla Quist');

		served.people = [
			{ id: 'p-1', name: 'Marla Quist', cover_asset_id: null, automatic: false, source: null }
		];
		await libraryMoved();

		await vi.waitFor(() => {
			flushSync();
			if (!host.textContent?.includes('Marla Quist')) throw new Error('the band has not caught up');
		});
	});

	it('does not blank what is drawn while it re-reads, and does not re-report the sitting', async () => {
		served.tags = [{ id: 't-1', name: 'rooftop' }];
		served.detail = detail();
		await show({});

		await vi.waitFor(() => {
			flushSync();
			if (!host.textContent?.includes('rooftop')) throw new Error('no tag yet');
		});
		const asked = vi.mocked(api.get).mock.calls.filter((call) => call[0] === `/assets/a-1`).length;

		await libraryMoved();

		expect(host.textContent).toContain('rooftop');
		expect(vi.mocked(api.get).mock.calls.filter((call) => call[0] === `/assets/a-1`)).toHaveLength(
			asked
		);
	});
});

describe('on a phone', () => {
	beforeEach(() => {
		phoneWidth.yes = true;
		finger.yes = true;
	});

	afterEach(() => {
		phoneWidth.yes = false;
		finger.yes = false;
	});

	async function bar(): Promise<HTMLElement> {
		return vi.waitFor(() => {
			flushSync();
			const acts = host.querySelector<HTMLElement>('.acts.fills');
			if (!acts) throw new Error('no bar yet');
			return acts;
		});
	}

	it('draws the verbs as a bar with Info, and no fold under the picture', async () => {
		served.detail = detail();
		await show({});
		const acts = await bar();

		expect(acts.querySelector('[aria-label="Show info"]')).not.toBeNull();
		expect(acts.querySelector('[aria-label="More for this file"]')).not.toBeNull();
		expect(
			[...acts.querySelectorAll('button :is(.words, .label)')].map((one) => one.textContent?.trim())
		).toEqual(['Favorite', 'Rate', '0', 'Share', 'Add to', 'Info', 'More']);
		expect(host.textContent).not.toContain('Expand');
		expect(host.querySelector('.fold')).toBeNull();
	});

	it('keeps the reach of each press on its bar within its own column', () => {
		const css = readFileSync('src/lib/components/AssetView.svelte', 'utf8');
		const ring = /\.acts\.fills :global\(button::after\) \{([^}]+)\}/.exec(css)?.[1];
		expect(ring?.trim()).toBe('inset-inline: 0;');
	});

	it('gives up its words on the narrowest screens, keeping each as a name and the figure', async () => {
		served.detail = detail();
		await show({});
		const acts = await bar();
		const css = readFileSync('src/lib/components/AssetView.svelte', 'utf8');
		const [, selector, body] =
			/@container \(max-width: 350px\) \{\s*(\.acts\.fills [^{]+) \{([^}]+)\}/.exec(css) ?? [];
		const picked = selector.replace(/^\.acts\.fills :global\((.*)\)$/, '$1');

		expect([...acts.querySelectorAll(picked)].map((one) => one.textContent?.trim())).toEqual([
			'Favorite',
			'Rate',
			'Share',
			'Add to',
			'Info',
			'More'
		]);
		expect(body).toMatch(/position: absolute/);
		expect(body).toMatch(/clip-path: inset\(50%\)/);
		expect(body).not.toMatch(/display|visibility/);
		for (const press of acts.querySelectorAll('button')) {
			expect(
				press.getAttribute('aria-label') ?? press.querySelector('.label')?.textContent
			).toBeTruthy();
			expect(
				press.querySelector('.icon, svg, [class*="icon"]'),
				'a glyph to stand alone'
			).not.toBeNull();
		}
	});

	it('opens the sections in a sheet from Info, and Escape shuts only the sheet', async () => {
		served.detail = detail();
		const frameHeard: boolean[] = [];
		const frame = (event: KeyboardEvent) => {
			if (event.key === 'Escape') frameHeard.push(event.defaultPrevented);
		};
		window.addEventListener('keydown', frame);
		onTestFinished(() => window.removeEventListener('keydown', frame));
		await show({});
		const acts = await bar();

		(acts.querySelector('[aria-label="Show info"]') as HTMLButtonElement).click();
		flushSync();
		const sheet = await vi.waitFor(() => {
			flushSync();
			const open = document.querySelector<HTMLElement>('aside.drawer.open');
			if (!open?.querySelector('.record')) throw new Error('no sheet yet');
			return open;
		});
		expect(sheet.textContent).toContain('File info');

		const press = () => {
			const escape = { key: 'Escape', bubbles: true, cancelable: true };
			document.body.dispatchEvent(new KeyboardEvent('keydown', escape));
			flushSync();
		};
		const question = mount(ConfirmDialog, {
			target: host,
			props: { open: true, title: 'Remove?', consequence: '', confirmLabel: '', onconfirm() {} }
		});
		onTestFinished(() => void unmount(question));
		await vi.waitFor(() => expect(document.querySelector('[role="alertdialog"]')).not.toBeNull());
		press();
		expect(frameHeard).toEqual([true]);
		expect(document.querySelector('aside.drawer.open'), 'the sheet shut with it').not.toBeNull();
		await vi.waitFor(() => expect(document.querySelector('[role="alertdialog"]')).toBeNull());

		press();
		expect(frameHeard, 'the frame under the sheet heard an Escape nobody answered').toEqual([
			true,
			true
		]);
		expect(document.querySelector('aside.drawer.open')).toBeNull();
	});

	it('steps on a stroke up and draws no Previous or Next on the bar', async () => {
		served.detail = detail();
		const onnext = vi.fn();
		await show({ onnext, onprevious: () => {} });
		await bar();

		expect(host.querySelector('[aria-label="Next"]')).toBeNull();
		const picture = host.querySelector('.swipe .stage') as HTMLElement;
		for (const [type, y] of [
			['pointerdown', 300],
			['pointerup', 60]
		] as const) {
			picture.dispatchEvent(
				new PointerEvent(type, {
					bubbles: true,
					pointerType: 'touch',
					isPrimary: true,
					pointerId: 1,
					clientX: 100,
					clientY: y
				})
			);
		}

		expect(onnext).toHaveBeenCalledOnce();
	});
});
