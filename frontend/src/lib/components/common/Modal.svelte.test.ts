import { afterEach, describe, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import Modal from './Modal.svelte';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

const written = createRawSnippet(() => ({
	render: () => '<span>Everything inside it goes too.</span>'
}));

const body = createRawSnippet(() => ({ render: () => '<p class="inside">contents</p>' }));

function render(overrides: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);

	const props = reactiveProps({
		open: true,
		title: 'Add a folder',
		description: 'What is on the disk, inside the folders your library covers.',
		children: body,
		onback: undefined as (() => void) | undefined,
		held: false,
		...overrides
	});

	mount(Modal, { target: host, props: props as never });
	flushSync();

	return {
		props,
		sheet: document.querySelector('.sheet') as HTMLElement,
		title: document.querySelector('.title') as HTMLElement,
		description: document.querySelector('.consequence') as HTMLElement
	};
}

describe('what the sheet carries', () => {
	it('draws the heading it was given', () => {
		const { title } = render();

		expect(title.textContent?.trim()).toBe('Add a folder');
	});

	it('draws the sentence under it', () => {
		const { description } = render();

		expect(description.textContent).toContain('inside the folders your library covers');
	});

	it('takes the sentence as markup where a caller writes one', () => {
		const { description } = render({ description: written });

		expect(description.textContent).toContain('Everything inside it goes too');
	});

	it('leaves the sentence out entirely when there is none', () => {
		render({ description: undefined });

		expect(document.querySelector('.consequence')).toBeNull();
	});

	it('draws what it was handed', () => {
		render();

		expect(document.querySelector('.inside')?.textContent).toBe('contents');
	});
});

describe('the classes a sheet is dressed by', () => {
	it('puts the sheet class the caller asked for beside the shared one', () => {
		const { sheet } = render({ sheetClass: 'pick-sheet' });

		expect(sheet.classList.contains('sheet')).toBe(true);
		expect(sheet.classList.contains('pick-sheet')).toBe(true);
	});

	it('puts the sentence class the caller asked for beside the shared one', () => {
		const { description } = render({ descriptionClass: 'subject' });

		expect(description.classList.contains('consequence')).toBe(true);
		expect(description.classList.contains('subject')).toBe(true);
	});
});

describe('the two flavours', () => {
	it('is an ordinary dialog by default', () => {
		render();

		expect(document.querySelector('[role="dialog"]')).not.toBeNull();
		expect(document.querySelector('[role="alertdialog"]')).toBeNull();
	});

	it('says it interrupted on purpose when it is insistent', () => {
		render({ insistent: true });

		expect(document.querySelector('[role="alertdialog"]')).not.toBeNull();
	});
});

describe('Escape', () => {
	function escape() {
		document.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
		);
		flushSync();
	}

	it('closes a sheet that has no step to go back to', () => {
		const { props } = render();

		escape();

		expect(props.open).toBe(false);
	});

	it('goes back a step instead, and stays open, when the sheet has one', () => {
		let backs = 0;
		const { props } = render({ onback: () => (backs += 1) });

		escape();

		expect(backs).toBe(1);
		expect(props.open).toBe(true);
	});

	it('closes again once the sheet takes its way back away', () => {
		let backs = 0;
		const { props } = render({ onback: () => (backs += 1) });

		props.onback = undefined;
		flushSync();
		escape();

		expect(backs).toBe(0);
		expect(props.open).toBe(false);
	});
});

describe('where it is drawn', () => {
	it('is drawn inside the box it is handed, which is what shows while a screen fills the window', () => {
		const filled = document.createElement('section');
		document.body.append(filled);

		const { sheet } = render({ portalTo: filled });

		expect(filled.contains(sheet), 'the sheet was drawn outside the filled box').toBe(true);
	});

	it('is drawn at the end of the document when handed nothing', () => {
		const { sheet } = render();

		expect(host.contains(sheet)).toBe(false);
		expect(sheet.parentElement?.closest('section')).toBeNull();
	});
});

describe('a sheet held up by its work', () => {
	it('answers neither Escape nor a step back until it is let go', () => {
		let backs = 0;
		const { props } = render({ held: true, onback: () => (backs += 1) });
		const escape = () => {
			document.dispatchEvent(
				new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
			);
			flushSync();
		};

		escape();
		expect(props.open).toBe(true);
		expect(backs).toBe(0);

		props.held = false;
		props.onback = undefined;
		flushSync();
		escape();
		expect(props.open).toBe(false);
	});
});
