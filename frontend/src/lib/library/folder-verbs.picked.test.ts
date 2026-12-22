import { describe, expect, it, vi } from 'vitest';
import { barShape } from '$lib/components/common/verbs';
import { pickedFolderVerbs, type PickedFolderHandlers } from '$lib/library/folder-verbs';

/* The rows over several picked folders, from the one place the folder rows are declared. */

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

function handlers(): Required<PickedFolderHandlers> {
	return {
		enrich: vi.fn(),
		scan: vi.fn(),
		hide: vi.fn(),
		share: vi.fn(),
		ask: vi.fn(),
		keepLocal: vi.fn(),
		keepFromSwaps: vi.fn()
	};
}

const context = (over: Partial<Parameters<typeof pickedFolderVerbs>[0]> = {}) => ({
	isAdmin: true,
	ids: ['a', 'b'],
	hidden: false,
	keptLocal: false,
	keptFromSwaps: false,
	handlers: handlers(),
	...over
});

const labels = (verbs: ReturnType<typeof pickedFolderVerbs>) => verbs.map((verb) => verb.label);

describe('several picked folders', () => {
	it('offer every verb that means something for several, and never Visibility', () => {
		const verbs = pickedFolderVerbs(context());
		expect(labels(verbs)).toEqual(
			expect.arrayContaining([
				'Auto-enrich',
				'Scan now',
				'Hide',
				'Share',
				"Don't enrich",
				"Don't swap"
			])
		);
		expect(verbs.some((verb) => verb.id === 'visibility')).toBe(false);
	});

	it('a mixed pick offers the way that moves the rest, as on the walls', () => {
		/* Some hidden and some not reads as not: the press hides the lot. */
		const mixed = pickedFolderVerbs(context({ hidden: false, keptLocal: false }));
		expect(labels(mixed)).toContain('Hide');
		expect(labels(mixed)).toContain("Don't enrich");
		const all = pickedFolderVerbs(context({ hidden: true, keptLocal: true, keptFromSwaps: true }));
		expect(labels(all)).toEqual(
			expect.arrayContaining(['Unhide', 'Allow enrichment', 'Allow swapping'])
		);
	});

	it('hand every picked folder to the handler, with the state wanted', () => {
		const given = handlers();
		const verbs = pickedFolderVerbs(context({ handlers: given, keptLocal: true }));
		verbs.find((verb) => verb.id === 'keep-local')?.run?.(['a', 'b']);
		expect(given.keepLocal).toHaveBeenCalledWith(['a', 'b'], false);
		verbs.find((verb) => verb.id === 'hide')?.run?.(['a', 'b']);
		expect(given.hide).toHaveBeenCalledWith(['a', 'b'], true);
	});

	it('name Hide and Share on the bar, the rest behind its dots', () => {
		const shape = barShape(pickedFolderVerbs(context()), Number.POSITIVE_INFINITY);
		expect(shape.named.map((verb) => verb.id).sort()).toEqual(['hide', 'share']);
	});

	it('leave Auto-enrich and the marks to an admin', () => {
		const verbs = pickedFolderVerbs(context({ isAdmin: false }));
		expect([...labels(verbs)].sort()).toEqual(['Ask for a swap', 'Hide', 'Scan now']);
	});
});

describe('Ask for a swap on folders', () => {
	it('is a guest row that hands over the picked folders, and no row for an admin', () => {
		const given = handlers();
		const guest = pickedFolderVerbs(context({ isAdmin: false, handlers: given }));
		const ask = guest.find((verb) => verb.id === 'ask');
		expect(ask?.label).toBe('Ask for a swap');
		ask?.run?.([]);
		expect(given.ask).toHaveBeenCalledWith(['a', 'b']);
		expect(labels(pickedFolderVerbs(context()))).not.toContain('Ask for a swap');
	});
});
