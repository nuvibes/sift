/* What a card says while something is held over it, and what its marks and corners do. */

import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type ComponentProps } from 'svelte';

import EntityCard from './EntityCard.svelte';

type Props = ComponentProps<typeof EntityCard>;

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

function draw(over: Partial<Props>): void {
	drawn = mount(EntityCard, {
		target: host,
		props: { href: '/people/p1', name: 'Bryn Calloway', ...over }
	});
	flushSync();
}

async function hint(on: Element | null): Promise<string> {
	on?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	return vi.waitFor(() => {
		flushSync();
		const said = document.querySelector('[role="tooltip"]')?.textContent;
		expect(said).toBeTruthy();
		return said!;
	});
}

it.each([
	['a Site', 'site', 'Drop to add. Sift also keeps the Site the link came from'],
	['a person', 'person', 'Drop to add'],
	['something it was not told', undefined, 'Drop to add']
] as const)('says what a drop does on %s', (_on, droppingKind, words) => {
	draw({ dropping: true, droppingKind });
	expect(host.querySelector('.taking')?.textContent?.trim()).toBe(words);
	expect(host.querySelector('.card')?.classList.contains('dropping')).toBe(true);
});

it('says nothing about dropping while nothing is held over it', () => {
	draw({});
	expect(host.textContent).not.toContain('Drop to add');
});

it('says it is pinned to the top of its wall, only where it is', async () => {
	draw({});
	expect(host.querySelector('.pinned')).toBeNull();
	unmount(drawn!);
	draw({ pinned: true });
	expect(await hint(host.querySelector('.pinned'))).toContain('Pinned to the top');
});

it('names the mark of a person who makes the edits', async () => {
	draw({ pmvCreator: true });
	const mark = host.querySelector('.creator-mark [aria-label="PMV creator"]');
	expect(mark).not.toBeNull();
	expect(await hint(mark)).toContain('PMV creator');
});

it('hands the heart and the rating to the wall without opening the card', async () => {
	const onfavorite = vi.fn();
	const onrate = vi.fn();
	const onpick = vi.fn();
	draw({ favorite: false, rating: null, onfavorite, onrate, onpick });

	host.querySelector<HTMLButtonElement>('button[aria-label="Add to favorites"]')?.click();
	expect(onfavorite).toHaveBeenCalledExactlyOnceWith(true);

	host.querySelector<HTMLButtonElement>('button[aria-label="Bryn Calloway: not rated"]')?.click();
	await settle();
	const choices = document.querySelectorAll<HTMLButtonElement>('.choices button');
	expect(choices[0].getAttribute('aria-label')).toMatch(/stars$/);
	choices[0].click();
	expect(onrate).toHaveBeenCalledExactlyOnceWith(10);
	expect(onpick).not.toHaveBeenCalled();
});

it("draws the file's own still where the chosen moment cannot be drawn", async () => {
	/** An image that never loads: every address answers with an error. */
	class NoImage extends EventTarget {
		complete = false;
		naturalWidth = 0;
		onerror: (() => void) | null = null;
		onload: (() => void) | null = null;
		#at = '';
		get src(): string {
			return this.#at;
		}
		set src(at: string) {
			this.#at = at;
			if (at.includes('/cover')) {
				queueMicrotask(() => {
					this.onerror?.();
					this.dispatchEvent(new Event('error'));
				});
			}
		}
	}
	vi.stubGlobal('Image', NoImage);
	draw({ coverAssetId: 'a1', coverAtMs: 2500 });
	const src = () => host.querySelector('img.picture')?.getAttribute('src');
	expect(src()).toContain('/api/people/p1/cover');
	await vi.waitFor(() => {
		flushSync();
		expect(src()).toBe('/api/assets/a1/thumb');
	});
});

it("gives the tile's portrait shape to a tile, and never to the round picture of a row", () => {
	const css = readFileSync('src/lib/components/entity/EntityCard.svelte', 'utf8');
	const [, written] = /\n\t(\.card [^{\n]*) \{[^}]*aspect-ratio: 2 \/ 3;/.exec(css)!;
	const portrait = written.replace(/:global\((.*)\)$/, '$1');

	draw({});
	expect(host.querySelectorAll(portrait)).toHaveLength(1);
	unmount(drawn!);

	draw({ row: true });
	expect(host.querySelector('.card .avatar.face')).not.toBeNull();
	expect(host.querySelectorAll(portrait)).toHaveLength(0);
});
