import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

import GuideStep from './GuideStep.svelte';

let mounted: Record<string, unknown> | undefined;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = undefined;
	document.body.innerHTML = '';
});

function draw(at: number, count = 3) {
	const control = document.createElement('button');
	document.body.append(control);
	control.getBoundingClientRect = () => new DOMRect(300, 0, 40, 20);
	const calls = { onnext: vi.fn(), onback: vi.fn(), ondismiss: vi.fn() };
	mounted = mount(GuideStep, {
		target: document.body,
		props: {
			mark: 'search',
			heading: 'Search',
			sentence: 'Type what you remember.',
			at,
			count,
			anchor: control,
			...calls
		}
	}) as Record<string, unknown>;
	flushSync();
	const card = document.querySelector<HTMLElement>('[role="dialog"]');
	if (!card) throw new Error('no step drawn');
	return { card, ...calls };
}

const press = (target: EventTarget, key: string) =>
	target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));

it('is a dialog named by its heading that points at its control and says how far along', () => {
	const { card } = draw(1);
	expect(document.getElementById(card.getAttribute('aria-labelledby') ?? '')?.textContent).toBe(
		'Search'
	);
	expect(card.dataset.tipSide).toBe('bottom');
	expect(card.querySelector('[role="img"]')?.getAttribute('aria-label')).toBe('Step 2 of 3');
});

it('puts focus on Next, says Done on the last step and offers Back after the first', () => {
	const first = draw(0);
	expect(document.activeElement?.textContent?.trim()).toBe('Next');
	expect(
		[...first.card.querySelectorAll('button')].some((b) => b.textContent?.trim() === 'Back')
	).toBe(false);
	unmount(mounted!);
	mounted = undefined;
	const last = draw(2);
	const words = [...last.card.querySelectorAll('button')].map((b) => b.textContent?.trim());
	expect(words).toContain('Back');
	expect(words).toContain('Done');
});

it('walks on the arrow keys from inside it, and Escape ends it from anywhere', () => {
	const { card, onnext, onback, ondismiss } = draw(1);
	const next = document.activeElement ?? card;
	press(next, 'ArrowRight');
	press(next, 'ArrowLeft');
	expect(onnext).toHaveBeenCalledOnce();
	expect(onback).toHaveBeenCalledOnce();
	press(document.body, 'ArrowRight');
	expect(onnext, 'the page keeps its own arrow keys').toHaveBeenCalledOnce();
	press(document.body, 'Escape');
	expect(ondismiss).toHaveBeenCalledOnce();
});
