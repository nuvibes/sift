/* The rating in a right-click menu, and the rows a surface puts beside its verbs. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, getAllContexts, mount, unmount, type Snippet } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import ContextMenu from './ContextMenu.svelte';
import { phoneWidth } from './phone-width.svelte';
import VerbMenuItems from './VerbMenuItems.svelte';
import type { Verb } from './verbs';

const rate = vi.fn();
const PICKED = ['f1', 'f2'];

const rating = (more: Partial<Verb> = {}): Verb => ({
	id: 'rate',
	label: 'Rating',
	icon: 'star',
	stars: true,
	rating: null,
	rate,
	...more
});
const plain = (id: string, more: Partial<Verb> = {}): Verb => ({
	id,
	label: id,
	icon: 'settings',
	run: vi.fn(),
	...more
});

interface Given {
	verbs: Verb[];
	subjectId?: string;
	extra?: Snippet;
	extraGrouped?: boolean;
	heading?: string;
}

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	rate.mockReset();
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

/** Right-clicks a thing whose menu is these verbs, and waits for the menu. */
async function open(given: Given): Promise<HTMLElement> {
	const children = createRawSnippet(() => ({ render: () => '<div>a file</div>' }));
	/* The rows are the menu's own only with its contexts, so they are handed on. */
	const items = createRawSnippet(() => ({
		render: () => '<div></div>',
		setup: (target) => {
			const rows = mount(VerbMenuItems, {
				target,
				props: { ids: PICKED, ...given },
				context: getAllContexts()
			});
			return () => void unmount(rows, { outro: false });
		}
	}));
	drawn = mount(ContextMenu, { target: host, props: { children, items } }) as Record<
		string,
		unknown
	>;
	flushSync();
	host
		.querySelector('[data-context-menu-trigger]')!
		.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	return shown('.ui-menu');
}

function shown(selector: string): Promise<HTMLElement> {
	return vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLElement>(selector);
		if (!found) throw new Error(`${selector} is not shown yet`);
		return found;
	});
}

const choice = (label: string) => shown(`.choice[aria-label="${label}"]`);

describe('a rating in the row', () => {
	it('says what it is and what is given, and rates everything picked', async () => {
		const menu = await open({ verbs: [rating({ rating: 8 })] });
		const row = menu.querySelector('[role="group"][aria-label="Rating"]');
		expect(row?.querySelector('.what')?.textContent).toBe('Rating');
		const mark = row?.querySelector<HTMLButtonElement>('button');
		expect(mark?.getAttribute('aria-label')).toBe('Rating: 4 out of 5');

		mark?.click();
		(await choice('3 stars')).click();
		expect(rate).toHaveBeenCalledExactlyOnceWith(PICKED, 6);
	});

	it('says nothing is given yet, and rates only the one it was opened on where it means one', async () => {
		const menu = await open({
			verbs: [rating({ rating: undefined, singleOnly: true })],
			subjectId: 'f2'
		});
		const mark = menu.querySelector<HTMLButtonElement>('.rating button');
		expect(mark?.getAttribute('aria-label')).toBe('Rating: not rated');

		mark?.click();
		(await choice('1 star')).click();
		expect(rate).toHaveBeenCalledExactlyOnceWith(['f2'], 2);
	});
});

describe('a rating that opens to the side', () => {
	async function openAside(verb: Verb): Promise<void> {
		const menu = await open({ verbs: [verb] });
		const row = menu.querySelector<HTMLElement>('[aria-haspopup="menu"]');
		expect(words(row)).toBe('Rating');
		expect(document.querySelector('.choice')).toBeNull();
		row?.click();
		flushSync();
	}

	it('marks the one given and hands back the one pressed, for everything picked', async () => {
		await openAside(rating({ flyout: true, rating: 8 }));
		expect((await choice('4 stars')).getAttribute('aria-checked')).toBe('true');
		(await choice('5 stars')).click();
		expect(rate).toHaveBeenCalledExactlyOnceWith(PICKED, 10);
	});

	it('marks none where the files share no rating', async () => {
		await openAside(rating({ flyout: true, rating: undefined }));
		await choice('5 stars');
		expect(document.querySelector('.choice[aria-checked="true"]')).toBeNull();
		expect(document.querySelectorAll('.choice')).toHaveLength(5);
	});
});

describe("the one that destroys, in a phone's sheet", () => {
	const runs = (menu: HTMLElement) =>
		[...menu.querySelectorAll('.menu-group')].map((one) => words(one));
	const erase = plain('erase', { destructive: true });

	it('stands in a run of its own over the last one, never at the foot', async () => {
		phoneWidth.yes = true;
		const verbs = [
			erase,
			plain('open', { group: 'open' }),
			plain('edit', { group: 'change' }),
			plain('share', { group: 'share' })
		];
		expect(runs(await open({ verbs, heading: '3 files' }))).toEqual([
			'3 files open',
			'edit',
			'erase',
			'share'
		]);
	});

	it('goes first where there is one other run, and stands alone where there is none', async () => {
		phoneWidth.yes = true;
		expect(runs(await open({ verbs: [erase, plain('open')] }))).toEqual(['erase', 'open']);
		await unmount(drawn!, { outro: false });
		document.body.innerHTML = '';
		host = document.body.appendChild(document.createElement('div'));
		const alone = await open({ verbs: [erase] });
		expect(words(alone)).toContain('erase');
	});
});

describe('the rows a surface adds', () => {
	const extra = createRawSnippet(() => ({ render: () => '<b class="own">its own</b>' }));
	/** Each run of the menu, by the words in it. */
	const runs = (menu: HTMLElement) =>
		[...menu.querySelectorAll('.menu-group')].map((one) => words(one));

	it('stand as a run of their own, before the one that destroys', async () => {
		const menu = await open({
			verbs: [plain('erase', { destructive: true }), plain('open')],
			extra
		});
		expect(runs(menu)).toEqual(['open', 'its own', 'erase']);
	});

	it('are drawn as they come where they arrive already in runs', async () => {
		const menu = await open({ verbs: [plain('open')], extra, extraGrouped: true });
		expect(runs(menu)).toEqual(['open']);
		expect(menu.querySelector('.own')?.closest('.menu-group')).toBeNull();
	});

	it('are fenced by nothing where they are the whole menu', async () => {
		const menu = await open({ verbs: [], extra });
		expect(runs(menu)).toEqual([]);
		expect(menu.querySelector('.own')?.textContent).toBe('its own');
	});
});
