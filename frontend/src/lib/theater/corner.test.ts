import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { takePlace } from '$lib/components/player/motion';
import { stage } from '$lib/components/shell/stage.svelte';
import { mini } from '$lib/player/mini.svelte';
import { toCorner } from './corner';
import { Wall, showing } from './wall.svelte';

beforeEach(() => {
	showing.wall = null;
	stage.filling = false;
	mini.close();
	vi.restoreAllMocks();
	vi.spyOn(api, 'get').mockImplementation(async () => ({ items: [], total: 0 }));
});

describe('sending the wall to the corner', () => {
	it('leaves full screen BEFORE the panel opens, not after', () => {
		const order: string[] = [];
		stage.filling = true;
		vi.spyOn(stage, 'toggle').mockImplementation(() => {
			order.push('left full screen');
			stage.filling = false;
		});
		vi.spyOn(mini, 'openWall').mockImplementation(() => void order.push('opened the panel'));

		toCorner();

		expect(order).toEqual(['left full screen', 'opened the panel']);
	});

	it('does not leave full screen when it was not filling it', () => {
		const left = vi.spyOn(stage, 'toggle');
		vi.spyOn(mini, 'openWall').mockImplementation(() => {});

		toCorner();

		expect(left).not.toHaveBeenCalled();
	});

	it('brings the wall back rather than opening a second panel', () => {
		const opened = vi.spyOn(mini, 'openWall');
		const closed = vi.spyOn(mini, 'close');
		mini.openWall({ width: 1400, height: 900 }, null);
		opened.mockClear();

		toCorner();

		expect(closed).toHaveBeenCalled();
		expect(opened, 'the control is one control, and it reads as a toggle').not.toHaveBeenCalled();
	});

	it('hands the panel the shape of the whole wall, so it fits it the way it fits a clip', () => {
		const wall = new Wall();
		wall.setLayout('side_by_side');
		showing.wall = wall;
		let handed: number | null | undefined;
		vi.spyOn(mini, 'openWall').mockImplementation((_within, shape) => void (handed = shape));

		toCorner();

		expect(handed).toBeNull();
	});

	it('hands the panel the box the wall stands in, so it grows from there', () => {
		const wall = document.createElement('div');
		wall.setAttribute('data-theater-wall', '');
		const box = new DOMRect(40, 60, 900, 500);
		wall.getBoundingClientRect = () => box;
		document.body.append(wall);
		vi.spyOn(mini, 'openWall').mockImplementation(() => {});

		toCorner();
		wall.remove();

		expect(takePlace()).toBe(box);
	});

	it('asks for no shape at all when there is no wall to take', () => {
		let handed: number | null | undefined = 0;
		vi.spyOn(mini, 'openWall').mockImplementation((_within, shape) => void (handed = shape));

		toCorner();

		expect(handed).toBeNull();
	});
});
