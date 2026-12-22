import { describe, expect, it, vi } from 'vitest';
import { browseFolderVerbs, type BrowseFolderHandlers } from './browse-folder-verbs';

const handlers: BrowseFolderHandlers = {
	move: vi.fn(),
	relocate: vi.fn(),
	rename: vi.fn(),
	renameFiles: vi.fn(),
	enrich: vi.fn(),
	scan: vi.fn(),
	properties: vi.fn(),
	remove: vi.fn(),
	swap: vi.fn(),
	createSet: vi.fn()
};

const ids = (isAdmin: boolean, inside: boolean) =>
	browseFolderVerbs({ isAdmin, inside, inSwap: false, handlers }).map((verb) => verb.id);

describe("a folder's own rows on Browse", () => {
	it('gives a User only Properties', () => {
		expect(ids(false, true)).toEqual(['properties']);
	});

	it('never moves, renames or deletes a library folder itself', () => {
		expect(ids(true, false)).toEqual(['properties', 'create-set', 'enrich', 'scan', 'swap']);
	});

	it('gives an admin every row for a folder inside one, the delete marked as destroying', () => {
		const verbs = browseFolderVerbs({ isAdmin: true, inside: true, inSwap: false, handlers });
		expect(verbs.map((verb) => verb.id)).toEqual([
			'properties',
			'create-set',
			'enrich',
			'scan',
			'swap',
			'move',
			'relocate',
			'rename',
			'rename-files',
			'delete'
		]);
		expect(verbs.find((verb) => verb.id === 'relocate')?.label).toBe('Move folder\u2026');
		expect(verbs.filter((verb) => verb.destructive).map((verb) => verb.id)).toEqual(['delete']);
	});

	it('offers a folder in a swap, or takes it back out once it is in one', () => {
		const label = (inSwap: boolean) =>
			browseFolderVerbs({ isAdmin: true, inside: true, inSwap, handlers }).find(
				(verb) => verb.id === 'swap'
			)?.label;
		expect(label(false)).toBe('Offer in a swap');
		expect(label(true)).toBe('Remove from the swap');
	});
});

describe('Create a Photo Set', () => {
	it("is an admin's row, worded as the screen says it, for a library folder and one inside", () => {
		for (const inside of [false, true]) {
			const row = browseFolderVerbs({ isAdmin: true, inside, inSwap: false, handlers }).find(
				(verb) => verb.id === 'create-set'
			);
			expect(row?.label).toBe('Create a Photo Set');
			row?.run?.([]);
		}
		expect(handlers.createSet).toHaveBeenCalledTimes(2);
		expect(ids(false, true)).not.toContain('create-set');
	});
});
