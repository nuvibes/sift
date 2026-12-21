import { describe, expect, it } from 'vitest';
import { isNewLibrary, shellOffers, standsAside, tourOf } from './tours';

/* The first look around says where Add is: somebody whose library already holds folders is not
   walked through it after an update, and still starts it again from Get to know Sift. */
describe('who is offered a tour', () => {
	it('the shell leaves the first look around to Browse', () => {
		expect(shellOffers('admin', '/browse')).not.toContain('tour.first_run');
		expect(shellOffers('guest', '/browse')).toEqual(['tour.guest']);
	});

	const asked = { loading: false, failed: null, canManage: true, roots: [] };

	it('leaves the Theater tour to the wall, which offers it while it waits for a start', () => {
		const theater = tourOf('tour.theater');
		expect(theater.on).toBe(true);
		expect(theater.pageOffers).toBe(true);
		expect(shellOffers('admin', '/theater')).not.toContain('tour.theater');
		expect(theater.steps.map((step) => step.at)).toEqual([
			'theater-start',
			'theater-cell',
			'theater-cell',
			'theater-all',
			'filter'
		]);
	});

	it("leaves the first swap tour to swap mode's drawer, over the tunnel and Start", () => {
		const swap = tourOf('tour.first_swap');
		expect(swap.on).toBe(true);
		expect(swap.pageOffers).toBe(true);
		expect(shellOffers('admin', '/browse')).not.toContain('tour.first_swap');
		expect(swap.steps.map((step) => step.at)).toEqual(['swap-tunnel', 'swap-start']);
	});

	it('Browse offers it to an admin whose library has no folder', () => {
		expect(isNewLibrary(asked)).toBe(true);
	});

	it.each([
		['a library with a folder', { ...asked, roots: [{}] }],
		['a library still loading', { ...asked, loading: true }],
		['a read that failed', { ...asked, failed: 'no' }],
		['an account that may not manage it', { ...asked, canManage: false }]
	])('never for %s', (_, library) => {
		expect(isNewLibrary(library)).toBe(false);
	});
});

/* A step's card is drawn over everything, so over a file's view it would cover the player. */
describe('a tour under an open panel', () => {
	it('stands aside for a file and for Settings, and for nothing else', () => {
		expect(standsAside({ asset: 'a1' })).toBe(true);
		expect(standsAside({ settings: 'general' })).toBe(true);
		expect(standsAside({})).toBe(false);
	});
});
