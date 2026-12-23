/* The words in an entity wall's search box, by the room the box has for them. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import WallControls from './WallControls.svelte';

/** The box's width inside its border, which a test sets as a squeezed row would. */
let width: number;
let measure: (() => void) | null;
let watched: Element[];
let drawn: Record<string, unknown> | null = null;

/* Ten to the letter in the box's own face, and far wider in any other. */
const pen = {
	font: '',
	measureText(text: string) {
		return { width: text.length * (this.font === '16px a-face' ? 10 : 1000) };
	}
};

beforeEach(() => {
	measure = null;
	watched = [];
	vi.stubGlobal(
		'ResizeObserver',
		class {
			constructor(private readonly told: () => void) {}
			observe(element: Element) {
				watched.push(element);
				measure = this.told;
			}
			unobserve() {}
			disconnect() {
				measure = null;
			}
		}
	);
	vi.spyOn(HTMLInputElement.prototype, 'clientWidth', 'get').mockImplementation(() => width);
	vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(pen as never);
	const styles = window.getComputedStyle.bind(window);
	vi.spyOn(window, 'getComputedStyle').mockImplementation((element, pseudo) =>
		element instanceof HTMLInputElement
			? ({
					font: '16px a-face',
					paddingInlineStart: '30px',
					paddingInlineEnd: '10px'
				} as CSSStyleDeclaration)
			: styles(element, pseudo)
	);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

const box = () => document.querySelector('input')!;

function draw(at: number) {
	width = at;
	drawn = mount(WallControls, {
		target: document.body.appendChild(document.createElement('div')),
		props: { noun: 'site', plural: 'sites', term: '' }
	}) as Record<string, unknown>;
	flushSync();
}

function resized(to: number) {
	width = to;
	measure?.();
	flushSync();
}

it('says the whole of it where the words fit inside the padding, and the noun where they do not', () => {
	draw(160);
	expect(watched).toEqual([box()]);
	expect(box().placeholder).toBe('Search sites');

	resized(159);
	expect(box().placeholder).toBe('Sites');

	resized(300);
	expect(box().placeholder).toBe('Search sites');
});

it('opens on the noun alone in a row already short, still named in full', () => {
	draw(100);

	expect(box().placeholder).toBe('Sites');
	expect(box().getAttribute('aria-label')).toBe('Search sites');
});

it('keeps its words while the wall is out of sight and has no width to read', () => {
	draw(100);

	resized(0);

	expect(box().placeholder).toBe('Sites');
});

it('is watched no longer once it goes', () => {
	draw(160);

	void unmount(drawn!);
	drawn = null;
	flushSync();

	expect(measure).toBeNull();
});
