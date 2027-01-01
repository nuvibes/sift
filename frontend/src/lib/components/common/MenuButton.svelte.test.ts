import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { createRawSnippet } from 'svelte';
import { reactiveProps, words as readable } from '$lib/design/testing.svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { WHOLE_MENU } from './menu-whole';

import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import Button from './Button.svelte';
import buttonSource from './Button.svelte?raw';
import contextMenuSource from './ContextMenu.svelte?raw';
import MenuButton from './MenuButton.svelte';
import { phoneWidth } from './phone-width.svelte';
import source from './MenuButton.svelte?raw';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

const rows = createRawSnippet(() => ({ render: () => '<span>a row</span>' }));

function draw(props: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	const reactive = reactiveProps({
		label: 'More for orla',
		open: false,
		children: rows,
		...props
	});
	mount(MenuButton, { target: host, props: reactive });
	flushSync();
	return reactive;
}

function door(): HTMLButtonElement {
	const found = host.querySelector('button');
	if (!found) throw new Error('there is no door');
	return found;
}

function press(button: HTMLElement) {
	button.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
}

describe('the door', () => {
	it('is three dots at the end of a row, named for whose row it is', () => {
		draw();

		expect(door().getAttribute('aria-label')).toBe('More for orla');
		expect(readable(door()), 'the glyph door grew words').toBe('');
	});

	it('names the three dots in a tooltip as well as out loud', async () => {
		draw();

		door()
			.closest('.wrap')
			?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		await vi.waitFor(() =>
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe('More for orla')
		);
	});

	it('wears words where a floating glyph would say nothing', () => {
		draw({ words: 'Options' });

		expect(door().textContent).toContain('Options');
	});

	it('says it opens a menu', () => {
		draw();
		expect(door().getAttribute('aria-haspopup')).toBe('menu');
	});

	it('offers nothing while it is unavailable', () => {
		draw({ disabled: true });
		expect(door().disabled).toBe(true);
	});
});

describe('a trigger the caller draws', () => {
	it('uses the caller-s element and draws no door of its own', () => {
		const trigger = createRawSnippet<[{ props: Record<string, unknown> }]>(() => ({
			render: () => '<button type="button" data-mine="yes">mine</button>'
		}));
		draw({ trigger });

		const buttons = host.querySelectorAll('button');
		expect(buttons).toHaveLength(1);
		expect(buttons[0].getAttribute('data-mine')).toBe('yes');
	});
});

describe('opening it', () => {
	it('tells a caller holding the state each time it opens and closes', () => {
		const onOpenChange = vi.fn();
		draw({ onOpenChange });

		press(door());
		expect(onOpenChange.mock.calls.map(([open]) => open)).toEqual([true]);

		press(door());
		expect(onOpenChange.mock.calls.map(([open]) => open)).toEqual([true, false]);
	});

	it('hands the open state back to a caller that bound it', () => {
		const props = draw();

		press(door());

		expect(props.open, 'the caller was never told it opened').toBe(true);
	});

	it('opens nothing while it is unavailable', () => {
		const onOpenChange = vi.fn();
		draw({ disabled: true, onOpenChange });

		press(door());

		expect(onOpenChange).not.toHaveBeenCalled();
	});
});

describe('the menu it opens', () => {
	it('puts its rows in the shared scrolling region', () => {
		draw();
		press(door());

		const menu = document.querySelector('.ui-menu');
		expect(menu, 'the menu never opened').toBeTruthy();
		expect(menu?.querySelector('.scroll-root'), 'the rows are not in a Scroller').toBeTruthy();
		expect(menu?.textContent).toContain('a row');
	});
});

describe('the three dots', () => {
	afterEach(removeStyles);

	it("are a square of the one press height, and another file's `more` button is not made one", () => {
		draw();
		applyStyles(source);

		const panel = document.createElement('div');
		document.body.append(panel);
		mount(Button, {
			target: panel,
			props: {
				tone: 'quiet',
				class: 'more',
				children: createRawSnippet(() => ({ render: () => '<span>View 4 more</span>' }))
			}
		});
		flushSync();
		const viewMore = panel.querySelector('button') as HTMLElement;
		applyStyles(buttonSource, viewMore);

		const dots = getComputedStyle(door());
		expect(dots.blockSize).toBe('var(--control-height)');
		expect(dots.inlineSize).toBe('var(--control-height)');
		expect(getComputedStyle(viewMore).blockSize).not.toBe(dots.blockSize);
		expect(getComputedStyle(viewMore).inlineSize).not.toBe(dots.inlineSize);
	});
});

describe('where the menu opens', () => {
	const WINDOW = { width: 1600, height: 1000 };

	beforeEach(() => {
		const root = document.documentElement;
		Object.defineProperty(root, 'clientWidth', { configurable: true, value: WINDOW.width });
		Object.defineProperty(root, 'clientHeight', { configurable: true, value: WINDOW.height });
	});

	afterEach(() => {
		removeStyles();
		const root = document.documentElement;
		delete (root as unknown as Record<string, unknown>).clientWidth;
		delete (root as unknown as Record<string, unknown>).clientHeight;
	});

	async function opened(props: Record<string, unknown> = {}): Promise<HTMLElement> {
		draw(props);
		press(door());
		let menu: HTMLElement | null = null;
		await vi.waitFor(
			() => {
				menu = document.querySelector<HTMLElement>(
					'[data-bits-floating-content-wrapper] > .ui-menu'
				);
				expect(menu, 'the menu never opened').toBeTruthy();
				const room = menu?.parentElement?.style.getPropertyValue(
					'--bits-floating-available-height'
				);
				expect(room).toMatch(/^\d+px$/);
			},
			{ timeout: 5000 }
		);
		applyStyles(contextMenuSource);
		return menu as unknown as HTMLElement;
	}

	it('opens whole like the right-click menu, taking the room the library measures as its ceiling', async () => {
		const menu = await opened();
		const room = menu.parentElement?.style.getPropertyValue('--bits-floating-available-height');

		expect(menu.classList.contains('whole'), 'the door opens at the shared list ceiling').toBe(
			true
		);
		expect(room).toBe(`${WINDOW.height - 2 * WHOLE_MENU.collisionPadding}px`);
		expect(getComputedStyle(menu).getPropertyValue('max-block-size')).toBe(
			'var(--bits-floating-available-height, var(--menu-max-height))'
		);
	});

	it('keeps the shared ceiling for a chooser that scrolls its own list', async () => {
		const menu = await opened({ scrolls: false });

		expect(menu.classList.contains('whole')).toBe(false);
		expect(menu.classList.contains('ui-menu')).toBe(true);
	});
});

describe('which side a chooser opens on', () => {
	const HEIGHT = 1000;
	let was: number;

	beforeEach(() => {
		was = window.innerHeight;
		Object.defineProperty(window, 'innerHeight', { configurable: true, value: HEIGHT });
		const root = document.documentElement;
		Object.defineProperty(root, 'clientWidth', { configurable: true, value: 1600 });
		Object.defineProperty(root, 'clientHeight', { configurable: true, value: HEIGHT });
	});

	afterEach(() => {
		Object.defineProperty(window, 'innerHeight', { configurable: true, value: was });
		const root = document.documentElement;
		delete (root as unknown as Record<string, unknown>).clientWidth;
		delete (root as unknown as Record<string, unknown>).clientHeight;
	});

	async function sideAt(top: number, props: Record<string, unknown> = {}): Promise<string> {
		draw({ scrolls: false, ...props });
		const button = door();
		button.getBoundingClientRect = () =>
			({ top, bottom: top + 32, left: 400, right: 500, width: 100, height: 32 }) as DOMRect;
		press(button);
		let side = '';
		await vi.waitFor(
			() => {
				const menu = document.querySelector<HTMLElement>('.ui-menu[data-side]');
				expect(menu, 'the chooser never opened').toBeTruthy();
				const room = menu?.parentElement?.style.getPropertyValue(
					'--bits-floating-available-height'
				);
				expect(room).toMatch(/^\d+(\.\d+)?px$/);
				side = menu?.dataset.side ?? '';
			},
			{ timeout: 5000 }
		);
		return side;
	}

	it('opens upwards from a press near the foot when there is more room above', async () => {
		expect(await sideAt(785)).toBe('top');
	});

	it('opens downwards from a press with the room for it below', async () => {
		expect(await sideAt(120)).toBe('bottom');
	});

	it('keeps the side a caller asks for', async () => {
		expect(await sideAt(785, { side: 'bottom' })).toBe('bottom');
	});
});

describe('at a phone width', () => {
	const close = () => document.querySelector<HTMLButtonElement>('button[aria-label="Close"]')!;

	it.each([
		['its Close', () => close().click()],
		['Back', () => void pressBack()]
	])('is put away by %s, and tells its caller', (_name, goes) => {
		phoneWidth.yes = true;
		hasCloseWatcher();
		try {
			const onOpenChange = vi.fn();
			const props = draw({ open: true, onOpenChange });
			goes();
			flushSync();
			expect(props.open).toBe(false);
			expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false);
		} finally {
			phoneWidth.yes = false;
			vi.unstubAllGlobals();
		}
	});
});
