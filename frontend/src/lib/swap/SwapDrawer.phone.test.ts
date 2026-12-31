/*
 * Swap mode on a phone: while somebody picks, the drawer is one bar over the tabs; pressing it or
 * pulling it up opens what is picked over the page. Back folds that first, then asks whether to
 * leave the mode. A wide window keeps the drawer at the right, beside the page.
 */
import { flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { afterNavigate } from '$app/navigation';
import { page } from '$app/state';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import { api } from '$lib/api/client';
import { hasCloseWatcher, pressBack, watching } from '$lib/shell/close-watcher.fixtures';
import { keyboard } from '$lib/shell/keyboard.svelte';
import { session } from '$lib/shell/session.svelte';
import { guide } from '$lib/tips/guide.svelte';
import layout from '../../routes/+layout.svelte?raw';
import { swapAsk } from './ask.svelte';
import { swapMode } from './mode.svelte';
import SwapDrawer from './SwapDrawer.svelte';
import source from './SwapDrawer.svelte?raw';

let drawn: ReturnType<typeof mount> | null = null;

const bar = () => document.querySelector<HTMLElement>('.folded');
const drawer = () => document.querySelector<HTMLElement>('.drawer')!;
const up = () => drawer().classList.contains('open');
const pull = () => bar()!.querySelector<HTMLElement>('.pull')!;
const question = () => document.querySelector<HTMLElement>('[role="alertdialog"]');

function press(name: string, within: ParentNode = document): void {
	const found = [...within.querySelectorAll<HTMLElement>('button')].find(
		(one) => words(one) === name || one.getAttribute('aria-label') === name
	);
	if (!found) throw new Error(`nothing to press says ${name}`);
	found.click();
	flushSync();
}

async function back(): Promise<boolean> {
	const taken = pressBack();
	flushSync();
	await tick();
	return taken;
}

function draw(picks = 3): void {
	swapMode.enter();
	for (let at = 0; at < picks; at += 1)
		swapMode.toggle({ kind: 'asset', id: `a${at}`, name: `clip-${at}.mp4` });
	drawn = mount(SwapDrawer, { target: document.body });
	flushSync();
}

beforeEach(() => {
	vi.spyOn(api, 'get').mockResolvedValue([]);
	vi.spyOn(api, 'post').mockResolvedValue({ files: 1, bytes: 1, left_out: [], left_out_other: 0 });
	vi.spyOn(guide, 'offer').mockResolvedValue();
	phoneWidth.yes = true;
	hasCloseWatcher();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	swapMode.leave();
	swapAsk.open = false;
	session.viewer = undefined;
	phoneWidth.yes = false;
	keyboard.up = false;
	page.state = {};
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

describe('picking on a phone', () => {
	it('folds the drawer to one bar that counts the picks', () => {
		draw();
		expect(up()).toBe(false);
		expect(words(pull())).toBe('3 selected \u00b7 Review');
		swapMode.drop('asset', 'a0');
		flushSync();
		expect(words(pull())).toBe('2 selected \u00b7 Review');
	});

	it('says so where nothing is picked yet', () => {
		draw(0);
		expect(words(pull())).toBe('Nothing selected \u00b7 Review');
	});

	it('gives the wall a row of its own to end above', () => {
		expect(source).toMatch(/\.folded \{\s*grid-area: swap;/);
		expect(layout).toMatch(/'content'\s*'swap'\s*'tabs';/);
	});

	it('stands down with the tabs while the keyboard is up', () => {
		draw();
		keyboard.up = true;
		flushSync();
		expect(bar()).toBeNull();
	});

	it('offers the first swap tour once what it points at is up', async () => {
		draw();
		await tick();
		expect(guide.offer).not.toHaveBeenCalled();
		press('3 selected \u00b7 Review');
		await vi.waitFor(() => expect(guide.offer).toHaveBeenCalledWith('tour.first_swap'));
	});
});

describe('the review', () => {
	it('opens from a press, over the page, with a handle and Close', () => {
		draw();
		press('3 selected \u00b7 Review');
		expect(up()).toBe(true);
		expect(drawer().classList.contains('beside')).toBe(false);
		expect(drawer().querySelector('.handle')).not.toBeNull();
		press('Close', drawer());
		expect(up()).toBe(false);
		expect(swapMode.picks, 'folding it lost the picks').toHaveLength(3);
	});

	it('opens from a stroke up', () => {
		draw();
		const at = (type: string, clientY: number) => {
			const event = new MouseEvent(type, { bubbles: true, clientX: 100, clientY });
			Object.assign(event, { pointerType: 'touch', isPrimary: true, pointerId: 1 });
			pull().dispatchEvent(event);
		};
		at('pointerdown', 700);
		at('pointerup', 600);
		flushSync();
		expect(up()).toBe(true);
	});

	it('folds when a pick opens its page', () => {
		draw();
		press('3 selected \u00b7 Review');
		const arrived = vi.mocked(afterNavigate).mock.calls.at(-1)![0];
		const by = (type: string) => arrived({ type } as Parameters<typeof arrived>[0]);
		by('goto');
		flushSync();
		expect(up(), 'the tour came here with it up').toBe(true);
		by('link');
		flushSync();
		expect(up()).toBe(false);
	});

	it("is not up over a file or Settings, whose Back is the page's", () => {
		page.state = { settings: 'sites' };
		swapMode.review();
		draw();
		expect(up()).toBe(false);
		expect(watching()).toBe(0);
	});
});

describe('Back in swap mode', () => {
	it('folds the review, then asks before leaving', async () => {
		draw();
		press('3 selected \u00b7 Review');

		expect(await back()).toBe(true);
		expect(up()).toBe(false);
		expect(question()).toBeNull();

		expect(await back()).toBe(true);
		expect(words(question()!)).toContain('Leave swap mode?');
		expect(swapMode.on).toBe(true);

		press('Deselect all and leave');
		expect(swapMode.on).toBe(false);
		expect(swapMode.picks).toEqual([]);
		expect(bar()).toBeNull();
	});

	it('keeps the picks where the answer is to go on', async () => {
		draw();
		await back();
		press('Keep picking');
		expect(swapMode.picks).toHaveLength(3);
	});
});

it("asks the same from the bar's Close, and not once the mode has ended", async () => {
	draw();
	press('Close', bar()!);
	expect(question()).not.toBeNull();
	swapMode.leave();
	flushSync();
	await vi.waitFor(() => expect(question()).toBeNull());
});

describe("a guest's picking", () => {
	beforeEach(() => {
		session.viewer = { id: 'guest-1', role: 'guest' } as typeof session.viewer;
	});

	it('asks for everything picked in one question, and starts no swap', () => {
		draw();
		press('3 selected \u00b7 Review');
		expect(guide.offer).not.toHaveBeenCalled();
		expect(document.body.textContent).not.toContain('Start the Swap');
		expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).not.toContain('/swap/tunnels');

		press('Ask for a Swap');
		expect(swapAsk.open).toBe(true);
		expect(swapAsk.asking.files).toEqual(['a0', 'a1', 'a2']);
		swapAsk.asking.done?.();
		expect(swapMode.on, 'the mode outlived the request').toBe(false);
	});

	it('ends where the window is no longer a phone', () => {
		draw();
		phoneWidth.yes = false;
		flushSync();
		expect(swapMode.on).toBe(false);
	});
});

it('stands at the right, beside the page, on a wider window', () => {
	phoneWidth.yes = false;
	draw();
	expect(bar()).toBeNull();
	expect(up()).toBe(true);
	expect(drawer().classList.contains('beside')).toBe(true);
	expect(drawer().dataset.side).toBe('right');
	expect(watching()).toBe(0);
});

/*
 * Each group (the picks of one kind, and starting the swap) is a section of its own in a column with
 * a gap between them. A heading owns only the space under it, so laid out loose in the drawer each
 * heading would stand on the chips above it with no room between.
 */
it('stands each group apart from the one above it', () => {
	const code = source.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '');
	// The heading says the exchange under Exchange, the swap otherwise; either way it heads a section.
	expect(code).toMatch(
		/<div class="groups">[\s\S]*<section>\s*<SectionHeading\s*>\s*\{direction === 'both'\s*\? 'Start the exchange'\s*: 'Start the Swap'\}/
	);
	expect(code).toMatch(/\{#each groups as group \(group\.kind\)\}\s*<section>/);
	expect(code).toMatch(
		/\.groups \{\s*display: flex;\s*flex-direction: column;\s*gap: var\(--space-6\);/
	);
});
