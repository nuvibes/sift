/*
 * What stands at the foot of the window, bottom first: a phone's swap bar, the Audio player's
 * strip, the selection bar, the toasts. Each sits clear of everything under it, so a later one never draws over an earlier.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { FOOT, standsAtTheFoot } from './foot-stack';

/* jsdom lays nothing out and has no ResizeObserver: the height is told, the observer stood in. */
const watching = new Map<Element, () => void>();
class Observer {
	#call: () => void;
	constructor(call: () => void) {
		this.#call = call;
	}
	observe(node: Element) {
		watching.set(node, this.#call);
	}
	disconnect() {}
}
vi.stubGlobal('ResizeObserver', Observer);

function block(height: number): HTMLElement {
	const node = document.createElement('div');
	Object.defineProperty(node, 'offsetHeight', { value: height, configurable: true });
	document.body.append(node);
	return node;
}

function under(layer: string): string {
	return document.documentElement.style.getPropertyValue(`--foot-under-${layer}`);
}

const stands = () => document.documentElement.style.getPropertyValue('--foot-stands');

const gone: (() => void)[] = [];
afterEach(() => {
	for (const leave of gone.splice(0)) leave();
	watching.clear();
	document.body.innerHTML = '';
});

describe('the foot of the window', () => {
	it('stacks swap mode, the player, the selection bar, then the toasts', () => {
		expect(FOOT).toEqual(['swap', 'player', 'selection', 'toasts']);
	});

	it('lifts the selection bar and the toasts clear of the Audio player', () => {
		gone.push(standsAtTheFoot('player')(block(60)) as () => void);

		expect(under('player')).toBe('0px');
		expect(under('selection')).toBe('calc(60px + 1 * var(--space-2))');
		expect(under('toasts')).toBe('calc(60px + 1 * var(--space-2))');
	});

	it('lifts the toasts clear of both, and lets them down as each goes', () => {
		const player = standsAtTheFoot('player')(block(60)) as () => void;
		const bar = standsAtTheFoot('selection')(block(50)) as () => void;
		expect(under('toasts')).toBe('calc(110px + 2 * var(--space-2))');

		player();
		expect(stands()).toBe('1');
		expect(under('selection')).toBe('0px');
		expect(under('toasts')).toBe('calc(50px + 1 * var(--space-2))');
		bar();
		expect(under('toasts')).toBe('0px');
		expect(stands()).toBe('0');
	});

	it('lifts the Audio player clear of the swap bar', () => {
		gone.push(standsAtTheFoot('swap')(block(52)) as () => void);
		expect(under('swap')).toBe('0px');
		expect(under('player')).toBe('calc(52px + 1 * var(--space-2))');
	});

	it('follows a layer that grows', () => {
		const strip = block(60);
		gone.push(standsAtTheFoot('player')(strip) as () => void);
		Object.defineProperty(strip, 'offsetHeight', { value: 90, configurable: true });
		watching.get(strip)?.();

		expect(under('selection')).toBe('calc(90px + 1 * var(--space-2))');
	});

	it('counts nothing for a layer with nothing in it', () => {
		gone.push(standsAtTheFoot('player')(block(0)) as () => void);
		expect(under('selection')).toBe('0px');
	});
});
