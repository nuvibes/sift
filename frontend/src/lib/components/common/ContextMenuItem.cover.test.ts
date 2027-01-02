import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
	createRawSnippet,
	flushSync,
	getAllContexts,
	mount,
	unmount,
	type ComponentProps
} from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import ContextMenu from './ContextMenu.svelte';
import ContextMenuItem from './ContextMenuItem.svelte';
import { RESTING_MS } from './menu-resting.svelte';
import { phoneWidth } from './phone-width.svelte';

type Row = ComponentProps<typeof ContextMenuItem>;

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
const stay = (event: Event) => event.preventDefault();

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
	window.addEventListener('click', stay);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	window.removeEventListener('click', stay);
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

const rows = (...given: Row[]) =>
	createRawSnippet(() => ({
		render: () => '<div></div>',
		setup: (target) => {
			const context = getAllContexts();
			const made = given.map((props) => mount(ContextMenuItem, { target, props, context }));
			return () => made.forEach((one) => void unmount(one, { outro: false }));
		}
	}));

async function open(...given: Row[]): Promise<void> {
	const children = createRawSnippet(() => ({ render: () => '<div>a file</div>' }));
	drawn = mount(ContextMenu, {
		target: host,
		props: { children, items: rows(...given) }
	}) as Record<string, unknown>;
	flushSync();
	host
		.querySelector('[data-context-menu-trigger]')!
		.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	await until(() => expect(menus()).toHaveLength(1));
}

const until = (holds: () => void) =>
	vi.waitFor(() => {
		flushSync();
		holds();
	});

const menus = () => [...document.querySelectorAll<HTMLElement>('.ui-menu')];
const find = (label: string) => {
	const found = [...document.querySelectorAll<HTMLElement>('.ui-menu .item')].find((one) =>
		words(one).startsWith(label)
	);
	if (!found) throw new Error(`no row called ${label}`);
	return found;
};

describe('a row that goes somewhere', () => {
	const row = (more: Partial<Row> = {}): Row =>
		({ label: 'Open marram', icon: 'settings', href: '/tags/t1', ...more }) as Row;

	it('is a real link, with its glyph and the line under it', async () => {
		await open(row({ note: 'Last: yesterday' }));
		const link = find('Open marram');
		expect(link.tagName).toBe('A');
		expect(link.getAttribute('href')).toBe('/tags/t1');
		expect(link.getAttribute('role')).toBe('menuitem');
		expect(link.querySelector('.note')?.textContent).toBe('Last: yesterday');
		expect(link.querySelector('.said')?.previousElementSibling).not.toBeNull();
	});

	it('is its words alone where it has neither', async () => {
		await open(row({ icon: undefined }));
		expect(find('Open marram').querySelector('.note')).toBeNull();
		expect(find('Open marram').querySelector('.said')?.previousElementSibling).toBeNull();
	});

	it('says it is being followed, with the press, and shuts the menu', async () => {
		const onfollow = vi.fn();
		const onselect = vi.fn();
		await open(row({ onfollow, onselect } as Partial<Row>));
		const press = new MouseEvent('click', { bubbles: true, cancelable: true });
		find('Open marram').dispatchEvent(press);
		expect(onfollow).toHaveBeenCalledOnce();
		expect(onfollow.mock.calls[0][0] === press, 'it was not handed the press').toBe(true);
		expect(onselect).toHaveBeenCalledOnce();
		await until(() => expect(menus()).toHaveLength(0));
	});
});

describe('a row that holds rows', () => {
	const onselect = vi.fn();
	const holder: Row = { label: 'Add to', children: rows({ label: 'marram', onselect }) };

	beforeEach(() => {
		onselect.mockReset();
	});

	const press = (name: string) =>
		menus().at(-1)!.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!;

	async function pushed(): Promise<void> {
		phoneWidth.yes = true;
		hasCloseWatcher();
		await open(holder);
		find('Add to').click();
		await until(() => expect(menus()).toHaveLength(2));
	}

	it('goes back to the rows it came from by the arrow, and by Back', async () => {
		await pushed();
		expect(menus()[1].classList.contains('pushed')).toBe(true);
		press('Back').click();
		await until(() => expect(menus()).toHaveLength(1));
		find('Add to').click();
		await until(() => expect(menus()).toHaveLength(2));
		expect(pressBack()).toBe(true);
		await until(() => expect(menus()).toHaveLength(1));
		expect(pressBack()).toBe(true);
		await until(() => expect(menus()).toHaveLength(0));
		expect(pressBack(), 'Back is still taken with nothing open').toBe(false);
	});

	it('closes the whole menu by its Close', async () => {
		await pushed();
		press('Close').click();
		await until(() => expect(menus()).toHaveLength(0));
	});

	it('takes the place of the sheet under it on a phone, and a stroke closes both', async () => {
		phoneWidth.yes = true;
		await open(holder);
		find('Add to').click();
		await until(() => expect(menus()).toHaveLength(2));
		const sheet = menus()[1];
		expect(sheet.classList.contains('menu-sheet')).toBe(true);
		const head = sheet.querySelector('.menu-sheet-head')!;
		expect(words(head)).toBe('Add to');
		expect(sheet.contains(find('marram'))).toBe(true);

		const finger = { bubbles: true, pointerType: 'touch', isPrimary: true, pointerId: 1 };
		head.dispatchEvent(new PointerEvent('pointerdown', { ...finger, clientY: 300 }));
		head.dispatchEvent(new PointerEvent('pointerup', { ...finger, clientY: 500 }));
		await until(() => expect(menus()).toHaveLength(0));
		expect(onselect).not.toHaveBeenCalled();
	});

	it('holds nothing on a phone but what a menu may hold, its Close and Back too', async () => {
		phoneWidth.yes = true;
		await open(holder);
		find('Add to').click();
		await until(() => expect(menus()).toHaveLength(2));
		const named = menus().map((menu) =>
			[...menu.querySelectorAll('button')].map((one) => [
				one.getAttribute('aria-label'),
				one.getAttribute('role')
			])
		);
		expect(named).toEqual([
			[['Close', 'menuitem']],
			[
				['Back', 'menuitem'],
				['Close', 'menuitem']
			]
		]);
	});

	it('shuts once a mouse has come to rest on another row, and not before', async () => {
		await open(holder, { label: 'Open', onselect: vi.fn() });
		find('Add to').click();
		await until(() => expect(menus()).toHaveLength(2));

		menus()[0].addEventListener('pointermove', (event) => event.stopPropagation(), true);
		vi.useFakeTimers();
		try {
			const over = (row: HTMLElement) =>
				row.dispatchEvent(
					new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse', clientX: 10 })
				);
			over(find('Open'));
			await vi.advanceTimersByTimeAsync(RESTING_MS - 1);
			flushSync();
			expect(find('Add to').getAttribute('aria-expanded')).toBe('true');
			await vi.advanceTimersByTimeAsync(1);
			flushSync();
			expect(find('Add to').getAttribute('aria-expanded')).toBe('false');
		} finally {
			vi.useRealTimers();
		}
	});
});
