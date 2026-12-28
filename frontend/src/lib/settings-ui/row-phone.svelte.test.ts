/* A settings row at a phone's width: the control goes under the name and its help, the whole
 * width of the row. */
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it } from 'vitest';

import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import LabelledRow from '$lib/components/common/LabelledRow.svelte';
import labelledSource from '$lib/components/common/LabelledRow.svelte?raw';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import Switch from '$lib/components/common/Switch.svelte';
import switchSource from '$lib/components/common/Switch.svelte?raw';
import ActionRow from './ActionRow.svelte';
import actionSource from './ActionRow.svelte?raw';

const PHONE =
	'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';

/** The stylesheet as a window under the phone width applies it. */
function atPhoneWidth(source: string): string {
	expect(source, 'the row has no phone-width rule').toContain(PHONE);
	return source.replaceAll(PHONE, '@media screen');
}

let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
	removeStyles();
	document.body.innerHTML = '';
});

function labelled(props: { wide?: boolean; looseColumn?: boolean } = {}): HTMLElement {
	drawn = mount(LabelledRow, {
		target: document.body,
		props: {
			label: 'Where downloads go',
			help: 'The folder a finished download is saved in.',
			children: createRawSnippet(() => ({ render: () => '<span>a control</span>' })),
			...props
		}
	});
	flushSync();
	return document.body.querySelector<HTMLElement>('.row')!;
}

/** A row holding a switch, and a button beside it where asked. */
function switched(beside = false): HTMLElement {
	const children = createRawSnippet(() => ({
		render: () => `<span>${beside ? '<button>Check now</button>' : ''}</span>`,
		setup: (holder) => {
			const one = mount(Switch, { target: holder, props: { label: 'Ask first' } });
			return () => void unmount(one);
		}
	}));
	drawn = mount(LabelledRow, {
		target: document.body,
		props: { label: 'Ask first', help: 'Asks before it goes.', disclosure: 'More.', children }
	});
	flushSync();
	return document.body.querySelector<HTMLElement>('.row')!;
}

function action(): HTMLElement {
	drawn = mount(ActionRow, {
		target: document.body,
		props: {
			label: 'Sign out',
			help: 'Signs you out on this browser.',
			action: 'Sign out',
			onclick: () => {}
		}
	});
	flushSync();
	return document.body.querySelector<HTMLElement>('.row')!;
}

describe('LabelledRow', () => {
	it('keeps the control column beside the name on a desktop window', () => {
		const row = labelled();
		applyStyles(labelledSource, row);
		expect(getComputedStyle(row).gridTemplateColumns).toContain('--settings-control-col');
	});

	for (const kind of ['plain', 'wide', 'loose'] as const) {
		it(`puts a ${kind} row's control under its name, the full width, under the phone width`, () => {
			const row = labelled({ wide: kind === 'wide', looseColumn: kind === 'loose' });
			applyStyles(atPhoneWidth(labelledSource), row);
			expect(getComputedStyle(row).gridTemplateColumns).toBe('minmax(0, 1fr)');
			const control = row.querySelector<HTMLElement>('.control')!;
			expect(getComputedStyle(control).justifyContent).toBe('flex-start');
		});
	}
});

describe('a row whose one control is a switch', () => {
	const drawAtPhone = (beside = false) => {
		phoneWidth.yes = true;
		const row = switched(beside);
		applyStyles(atPhoneWidth(switchSource));
		applyStyles(atPhoneWidth(labelledSource), row);
		return row;
	};

	it('stands the switch at its end and makes the whole row its press', () => {
		const row = drawAtPhone();
		expect(getComputedStyle(row).gridTemplateColumns).toBe('minmax(0, 1fr) auto auto');
		expect(getComputedStyle(row).position).toBe('relative');
		/* The ring is placed against the row: nothing between the two is positioned. */
		expect(getComputedStyle(row.querySelector('.switch')!).position).toBe('static');
		expect(getComputedStyle(row.querySelector('.control')!).position).not.toBe('relative');
		expect(labelledSource).toMatch(/:global\(\.switch\)::before \{\s*inset: 0;/);
	});

	it('keeps "More about this" its own press, over the ring, before the switch', () => {
		const row = drawAtPhone();
		expect(row.querySelector('.fold button[aria-label="More about this"]')).not.toBeNull();
		const fold = getComputedStyle(row.querySelector('.fold')!);
		expect(fold.gridArea).toBe('1 / 2');
		expect(getComputedStyle(row.querySelector('.control')!).gridArea).toBe('1 / 3');
		expect(fold.position).toBe('relative');
		expect(fold.zIndex).toBe('1');
	});

	it('leaves a switch beside another press its own reach, under the name', () => {
		const row = drawAtPhone(true);
		expect(getComputedStyle(row).gridTemplateColumns).toBe('minmax(0, 1fr) auto');
		expect(getComputedStyle(row.querySelector('.switch')!).position).toBe('relative');
	});

	it('changes nothing on a desktop window', () => {
		const row = switched();
		applyStyles(labelledSource, row);
		expect(getComputedStyle(row).gridTemplateColumns).toContain('--settings-control-col');
	});
});

describe('ActionRow', () => {
	it('puts its press under its name under the phone width', () => {
		const row = action();
		applyStyles(atPhoneWidth(actionSource), row);
		expect(getComputedStyle(row).gridTemplateColumns).toBe('minmax(0, 1fr)');
		expect(getComputedStyle(row.querySelector('.control')!).justifyContent).toBe('flex-start');
	});

	it('keeps its press in the control column on a desktop window', () => {
		const row = action();
		applyStyles(actionSource, row);
		expect(getComputedStyle(row).gridTemplateColumns).toContain('--settings-control-col');
	});
});
