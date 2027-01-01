import { readFileSync } from 'node:fs';
import { flushSync, mount, unmount, type Component } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { suggestionsFor } = vi.hoisted(() => ({ suggestionsFor: vi.fn() }));
vi.mock('$lib/search/search.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/search/search.svelte')>()),
	suggestionsFor
}));

import { stage } from '$lib/components/shell/stage.svelte';
import { pressWithMouse } from '../../../test-setup';
import DateRange from './DateRange.svelte';
import NumberInput from './NumberInput.svelte';
import RowMenu from './RowMenu.svelte';
import SuggestInput from './SuggestInput.svelte';
import type { Verb } from './verbs';

function source(file: string): string {
	return readFileSync(`src/lib/components/common/${file}`, 'utf8');
}

const DOORS = [
	'ContextMenu.svelte',
	'MenuButton.svelte',
	'RowMenu.svelte',
	'Select.svelte',
	'Popover.svelte'
];

describe('the doors', () => {
	it.each(DOORS)('%s can be told where its layer is drawn', (file) => {
		expect(source(file)).toMatch(/portalTo\?: Element \| null;/);
	});

	it('hands the answer to the portal AND to the rows inside the menu', () => {
		const menuButton = source('MenuButton.svelte');
		expect(menuButton).toContain('<DropdownMenu.Portal to={portalTo ?? undefined}>');
		expect(menuButton).toContain('ownsTheMenu({ where: () => portalTo,');
	});

	it('is handed down by the door that composes another', () => {
		expect(source('RowMenu.svelte')).toMatch(/<MenuButton[^>]*\{portalTo\}/);
	});
});

describe('a kept pill, a door drawn inside a filled screen', () => {
	const pill = source('KeptPill.svelte');

	it('asks the shell which box is filling the window', () => {
		expect(pill).toContain("import { stage } from '$lib/components/shell/stage.svelte'");
	});

	it('tells BOTH of its doors, because it has two', () => {
		expect(pill.match(/portalTo=\{stage\.whatFillsTheWindow\}/g)).toHaveLength(2);
	});
});

describe('a box that opens a layer of its own inside a filled screen', () => {
	const filled = document.createElement('section');
	let mounted: ReturnType<typeof mount> | null = null;

	beforeEach(() => {
		document.body.append(filled);
		stage.register(filled);
		stage.filling = true;
	});

	afterEach(() => {
		if (mounted) unmount(mounted);
		mounted = null;
		stage.filling = false;
		stage.register(null);
		document.body.innerHTML = '';
	});

	function within<Given extends Record<string, unknown>>(
		box: Component<Given>,
		props: Given
	): HTMLElement {
		const host = document.createElement('div');
		filled.append(host);
		mounted = mount(box, { target: host, props });
		flushSync();
		return host;
	}

	const arrives = (what: string) =>
		vi.waitFor(() => {
			flushSync();
			expect(document.querySelector(what), `${what} was never drawn`).not.toBeNull();
			expect(filled.querySelector(what), `${what} is outside the filled box`).not.toBeNull();
		});

	it('draws the calendar of a date range in it', async () => {
		within(DateRange, {});
		document.querySelector<HTMLElement>('.open')?.click();
		await arrives('.date-content');
	});

	it('draws the units of a number in it', async () => {
		const units = [
			{ unit: 'MB', per: 1, places: 0 },
			{ unit: 'GB', per: 1000, places: 1 }
		];
		const host = within(NumberInput, { value: 5, units, onchange: () => {} });
		pressWithMouse(host.querySelector('.unit-door'));
		await arrives('[role="menuitemradio"], [role="menuitem"]');
	});

	it('draws the suggestions of a text box in it', async () => {
		suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
		const host = within(SuggestInput, { value: '', suggests: 'site', oninput: () => {} });
		const typed = host.querySelector('input')!;
		typed.value = 'Nor';
		typed.dispatchEvent(new Event('input', { bubbles: true }));
		await arrives('[role="option"]');
	});
});

describe('where the rows actually arrive', () => {
	const VERBS: Verb[] = [{ id: 'scan', label: 'Scan now', icon: 'cached', run: () => {} }];

	let mounted: ReturnType<typeof mount> | null = null;

	afterEach(() => {
		if (mounted) unmount(mounted);
		mounted = null;
		document.body.innerHTML = '';
	});

	function open(portalTo: Element | null) {
		const host = document.createElement('div');
		document.body.append(host);
		mounted = mount(RowMenu, {
			target: host,
			props: { verbs: VERBS, ids: ['r1'], label: 'More', portalTo }
		});
		flushSync();
		host.querySelector('button')?.click();
		return host;
	}

	it('puts the menu inside the box it was given', async () => {
		const box = document.createElement('section');
		document.body.append(box);
		open(box);

		await vi.waitFor(() => {
			expect(box.querySelector('[role="menuitem"]')).not.toBeNull();
		});
	});

	it('leaves it at the end of the document when it was given nothing', async () => {
		const host = open(null);

		await vi.waitFor(() => {
			expect(document.querySelector('[role="menuitem"]')).not.toBeNull();
		});
		expect(host.querySelector('[role="menuitem"]')).toBeNull();
	});
});
