/* An affirmative that opens a chooser and has no other answer beside it: one button, no chevron. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type ComponentProps } from 'svelte';
import Answers, { type Door } from './Answers.svelte';
import { words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../../test-setup';

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

const DOOR: Door = {
	label: 'Add as person',
	icon: 'person',
	menuLabel: 'Choose a person',
	menu: createRawSnippet(() => ({ render: () => '<p class="chooser">quillmoss</p>' }))
};

function draw(over: Partial<ComponentProps<typeof Answers>> = {}) {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(Answers, {
		target: host,
		props: { yes: DOOR, about: 'this name', ...over }
	}) as Record<string, unknown>;
	flushSync();
}

const buttons = () => [...host.querySelectorAll<HTMLButtonElement>('button')];

describe('a door with no other answer', () => {
	it('is one button that opens the chooser under its own name', async () => {
		draw();
		expect(buttons().map(words)).toEqual(['Add as person']);
		expect(document.querySelector('.chooser')).toBeNull();

		pressWithMouse(buttons()[0]);

		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="menu"] .chooser')?.textContent).toBe('quillmoss');
		});
		expect(document.querySelector('[role="menu"]')?.getAttribute('aria-label')).toBe(
			'Choose a person'
		);
	});

	it('opens a chooser that scrolls itself just the same', async () => {
		draw({ yes: { ...DOOR, scrolls: false } });

		pressWithMouse(buttons()[0]);

		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="menu"] .chooser')).not.toBeNull();
		});
		expect(document.querySelector('[role="menu"] [data-scroll-area-viewport]')).toBeNull();
	});

	it('says it is answering and opens nothing while its answer is on its way', () => {
		draw({ busy: true });
		expect(words(buttons()[0])).toBe('Answering\u2026');

		pressWithMouse(buttons()[0]);
		flushSync();

		expect(document.querySelector('[role="menu"]')).toBeNull();
	});

	it('opens nothing where it is greyed, and says why on the pointer', async () => {
		draw({ yes: { ...DOOR, disabled: true, why: 'Unlock the vault first.' } });

		pressWithMouse(buttons()[0]);
		flushSync();
		expect(document.querySelector('[role="menu"]')).toBeNull();

		buttons()[0].dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent).toContain(
				'Unlock the vault first.'
			);
		});
	});
});
