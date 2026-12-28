/* Rows or cards on a phone's wall: which a wall opens in, the press that changes it, and that it is kept. */
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { WallLook } from './wall-look.svelte';

const SORTS = [{ value: 'name', label: 'Name' }];

beforeEach(() => {
	localStorage.clear();
	phoneWidth.yes = true;
});

afterEach(() => {
	phoneWidth.yes = false;
});

describe("a wall's look", () => {
	it('opens in the look its wall ships with', () => {
		expect(new WallLook('tags', 'rows').rows).toBe(true);
		expect(new WallLook('sites', 'cards').rows).toBe(false);
	});

	it('is cards on a wide window, with nothing offered after the orders', () => {
		phoneWidth.yes = false;
		const look = new WallLook('tags', 'rows');
		expect(look.rows).toBe(false);
		expect(look.offered(SORTS)).toEqual(SORTS);
	});

	it('offers the other look as a press after the orders, and takes it', () => {
		const look = new WallLook('tags', 'rows');
		const press = look.offered(SORTS)[1];
		expect(press).toMatchObject({ label: 'Show as cards', action: true });

		expect(look.took(press.value)).toBe(true);
		expect(look.rows).toBe(false);
		expect(look.offered(SORTS)[1].label).toBe('Show as rows');
		look.took(press.value);
		expect(look.rows).toBe(true);
	});

	it('leaves an order to the wall', () => {
		const look = new WallLook('tags', 'rows');
		expect(look.took('name')).toBe(false);
		expect(look.rows).toBe(true);
	});

	it('is kept for the next visit, one wall at a time', () => {
		const look = new WallLook('tags', 'rows');
		look.took(look.offered(SORTS)[1].value);
		expect(new WallLook('tags', 'rows').rows).toBe(false);
		expect(new WallLook('people', 'rows').rows).toBe(true);
	});
});
