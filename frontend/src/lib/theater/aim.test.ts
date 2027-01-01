import { describe, expect, it } from 'vitest';

import { aims, aimsAtChosen } from './aim';
import type { Wall } from './wall.svelte';

function aWall(everyCell = false): Wall {
	return { aiming: null, everyCell } as unknown as Wall;
}

describe('pointing at a control that names a cell', () => {
	it('marks that cell, and lets it go again', () => {
		const wall = aWall();
		const handlers = aims(wall, 2);

		handlers.onmouseenter();

		expect(wall.aiming).toBe(2);

		handlers.onmouseleave();

		expect(wall.aiming).toBeNull();
	});

	it('answers the keyboard the same way it answers the pointer', () => {
		const wall = aWall();
		const handlers = aims(wall, 0);

		handlers.onfocus();

		expect(wall.aiming).toBe(0);

		handlers.onblur();

		expect(wall.aiming).toBeNull();
	});

	it('marks the whole wall for a control that means all of them', () => {
		const wall = aWall();

		aims(wall, 'every').onmouseenter();

		expect(wall.aiming).toBe('every');
	});
});

describe('a control that acts on whatever is chosen', () => {
	it('asks when the pointer arrives, not when it was built', () => {
		let chosen = 1;
		const wall = aWall();
		const handlers = aims(
			wall,
			aimsAtChosen(wall, () => chosen)
		);

		chosen = 4;
		handlers.onmouseenter();

		expect(wall.aiming, 'the mark was captured at setup and is on a stale cell').toBe(4);
	});

	it('marks every cell while the whole wall is selected', () => {
		const wall = aWall(true);

		aims(
			wall,
			aimsAtChosen(wall, () => 2)
		).onmouseenter();

		expect(wall.aiming).toBe('every');
	});
});

describe('a control taken off the page while it is pointed at', () => {
	function onto(handlers: ReturnType<typeof aims>) {
		const [key] = Object.getOwnPropertySymbols(handlers);
		const node = document.createElement('button');
		const cleanup = handlers[key](node);
		return {
			point: () => handlers.onmouseenter({ currentTarget: node } as unknown as Event),
			remove: () => {
				if (typeof cleanup === 'function') cleanup();
			}
		};
	}

	it('takes its mark with it', () => {
		const wall = aWall();
		const control = onto(aims(wall, 1));
		control.point();

		control.remove();

		expect(wall.aiming, 'the wash outlived the control that put it there').toBeNull();
	});

	it("leaves another control's mark alone", () => {
		const wall = aWall();
		const going = onto(aims(wall, 1));
		const staying = onto(aims(wall, 'every'));
		going.point();
		staying.point();

		going.remove();

		expect(wall.aiming).toBe('every');
	});

	it('leaves a neighbour spreading the SAME handlers alone', () => {
		const wall = aWall();
		const shared = aims(wall, 2);
		const pointed = onto(shared);
		const neighbour = onto(shared);
		pointed.point();

		neighbour.remove();

		expect(wall.aiming, 'a neighbour going took the mark off the control still pointed at').toBe(2);
	});
});
