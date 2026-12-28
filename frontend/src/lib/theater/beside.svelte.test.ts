/* The foot a Theater wall shares with the Audio player standing at one end of its bar. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';
import { beside, endAt, footOf, FULL_WIDE, standsBeside, tightAt } from './beside.svelte';

class Observer {
	observe() {}
	disconnect() {}
}
vi.stubGlobal('ResizeObserver', Observer);

afterEach(() => {
	beside.foot = null;
	beside.dragged = 0;
});

describe('how much of the Audio player stands beside the bar', () => {
	it('is the whole of it only where the wall spares its width and the gap', () => {
		expect(tightAt(FULL_WIDE + 12)).toBe(false);
		expect(tightAt(FULL_WIDE + 11)).toBe(true);
	});
});

describe("where a wall's foot is", () => {
	it('is where the page lays the wall out, though it is drawn elsewhere on its way there', () => {
		const laid = (node: HTMLElement, box: Record<string, unknown>) => {
			for (const [name, value] of Object.entries(box)) Object.defineProperty(node, name, { value });
			return node;
		};
		const page = laid(document.createElement('div'), {
			offsetLeft: 208,
			offsetTop: 8,
			clientLeft: 1,
			clientTop: 1,
			scrollTop: 10
		});
		const wall = laid(document.createElement('div'), {
			offsetParent: page,
			offsetLeft: 24,
			offsetTop: 150,
			offsetWidth: 800,
			offsetHeight: 500
		});
		page.append(wall);
		wall.getBoundingClientRect = () => new DOMRect(0, 70, 1600, 830);

		expect(footOf(wall)).toEqual({ centre: 633, below: window.innerHeight - 649 });
	});
});

describe('where a let-go lands', () => {
	it('is the end on the side of the wall the pointer is on', () => {
		expect(endAt(100, 500)).toBe('left');
		expect(endAt(900, 500)).toBe('right');
		expect(endAt(500, 500)).toBe('right');
	});
});

describe('the Audio player standing beside the bar', () => {
	function wear() {
		const node = document.createElement('section');
		Object.defineProperty(node, 'offsetWidth', { value: 320 });
		let drop: (() => void) | void = undefined;
		const stop = $effect.root(() => {
			drop = standsBeside(node);
		});
		flushSync();
		return {
			node,
			off: () => {
				drop?.();
				stop();
			}
		};
	}

	it('tells the bar how wide it stands, and stops when it is taken off', () => {
		const { off } = wear();
		expect(beside.wide).toBe(320);
		off();
		expect(beside.wide).toBe(0);
	});

	it("is placed by the wall's foot, and follows a hand dragging it", () => {
		beside.foot = { centre: 1000, below: 40, barWide: 600, barTall: 64, spare: 900 };
		const { node, off } = wear();
		const read = (name: string) => node.style.getPropertyValue(name);
		expect([read('--wall-centre'), read('--wall-below'), read('--bar-wide')]).toEqual([
			'1000px',
			'40px',
			'600px'
		]);
		expect([read('--bar-tall'), read('--beside-wide')]).toEqual(['64px', '320px']);
		beside.dragged = -48;
		flushSync();
		expect(read('--dragged')).toBe('-48px');
		expect(read('--side'), 'the left end, until the account says the right').toBe('-1');
		off();
		expect(beside.dragged).toBe(0);
	});
});
