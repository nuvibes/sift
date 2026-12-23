import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { goto } from '$app/navigation';
import { words } from '$lib/design/testing.svelte';
import { noteAddress } from '$lib/shell/navigation.svelte';
import Breadcrumbs, { type Crumb } from './Breadcrumbs.svelte';

let mounted: Record<string, unknown> | undefined;

beforeEach(() => {
	vi.mocked(goto).mockClear();
	sessionStorage.clear();
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = undefined;
	document.body.innerHTML = '';
});

async function openFold(crumbs: Crumb[]): Promise<HTMLElement[]> {
	const host = document.body.appendChild(document.createElement('div'));
	mounted = mount(Breadcrumbs, { target: host, props: { crumbs } }) as Record<string, unknown>;
	flushSync();
	host
		.querySelector('button.fold')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	await tick();
	return [...document.querySelectorAll<HTMLElement>('[role="menu"] [role="menuitem"]')];
}

function visit(address: string): void {
	noteAddress(new URL(address, window.location.origin));
}

function click(row: Element, init: MouseEventInit = {}): MouseEvent {
	const event = new MouseEvent('click', { bubbles: true, cancelable: true, ...init });
	row.dispatchEvent(event);
	return event;
}

const TRAIL: Crumb[] = [
	{ label: 'Library', href: '/browse' },
	{ label: 'Studios', href: '/studios' },
	{ label: 'northlight', href: '/studios/s1' },
	{ label: 'shorts' }
];

describe('a step behind the fold', () => {
	it('goes to the address its wall was left at, as a step in the trail does', async () => {
		visit('/studios?from=abc');
		visit('/studios/s2');
		const [row] = await openFold(TRAIL);
		expect(words(row)).toBe('Studios');

		const event = click(row);

		expect(goto).toHaveBeenCalledExactlyOnceWith('/studios?from=abc');
		expect(event.defaultPrevented).toBe(true);
	});

	it('follows its own link for a click with Ctrl held', async () => {
		visit('/studios?from=abc');
		visit('/studios/s2');
		const [row] = await openFold(TRAIL);

		click(row, { ctrlKey: true });

		expect(row.getAttribute('href')).toBe('/studios');
		expect(goto).not.toHaveBeenCalled();
	});

	it('is listed only where it leads somewhere', async () => {
		const [first, ...rest] = TRAIL;
		const rows = await openFold([first, { label: 'no address' }, ...rest]);

		expect(rows.map(words)).toEqual(['Studios']);
	});
});
