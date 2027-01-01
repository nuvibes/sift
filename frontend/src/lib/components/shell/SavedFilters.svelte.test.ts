import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import SavedFilters from './SavedFilters.svelte';
import { savedSearches, type SavedSearch } from '$lib/search/saved-searches.svelte';

const KEPT: SavedSearch[] = [
	{ id: 'one', name: 'Runway clips', query: 'tags=runway', kind: 'asset' },
	{ id: 'two', name: 'Remix', query: 'tags=Remix&sites=Lanternfield', kind: 'asset' },
	{ id: 'theirs', name: 'Blondes', query: 'hair_color=BLONDE', kind: 'person' }
];

let host: HTMLDivElement;
let mounted: Record<string, unknown> | null = null;

function draw(props: Record<string, unknown> = {}) {
	mounted = mount(SavedFilters, {
		target: host,
		props: { current: 'tags=beach', onapply: () => {}, ...props }
	}) as Record<string, unknown>;
	flushSync();
}

function editingRegion(): Element | null {
	return host.querySelector('[aria-label="Editing a saved filter"]');
}

function pressing(words: string): HTMLButtonElement | undefined {
	return [...host.querySelectorAll('button')].find((one) => one.textContent?.includes(words));
}

it("draws the filters kept on THIS wall, and none of another wall's", () => {
	draw({ kind: 'person' });

	expect(host.textContent).toContain('Blondes');
	expect(host.textContent).not.toContain('Runway clips');
});

it("does not open another wall's edit over these columns", () => {
	savedSearches.editing = {
		id: 'theirs',
		name: 'Blondes',
		draft: 'hair_color=BLONDE',
		kind: 'person'
	};
	draw();

	expect(editingRegion()).toBeNull();
});

it('says nothing is kept HERE when this wall has none, with other walls full', () => {
	draw({ kind: 'tag' });

	expect(host.textContent).toContain('No saved filters yet');
});

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	savedSearches.items = [...KEPT];
	savedSearches.loaded = true;
	savedSearches.editing = null;
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host.remove();
	savedSearches.items = [];
	savedSearches.loaded = false;
	savedSearches.editing = null;
});

function pillNames(): string[] {
	return [...host.querySelectorAll('.name')].map((pill) =>
		[...pill.childNodes]
			.filter((node) => !(node instanceof Element && node.classList.contains('icon')))
			.map((node) => node.textContent ?? '')
			.join('')
			.trim()
	);
}

it('draws one pill per kept filter', () => {
	draw();

	expect(pillNames()).toEqual(['Runway clips', 'Remix']);
});

it('names the control that saves a filter when nothing has been kept', () => {
	savedSearches.items = [];
	draw();

	expect(host.querySelector('[role="status"]')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
		'No saved filters yet. Select some filters, then click Add to saved filters on the filters bar.'
	);
});

it('draws nothing about editing until something is being edited', () => {
	draw();

	expect(editingRegion()).toBeNull();
});

it('starts the draft as what the filter holds, and does NOT touch the screen', () => {
	const applied = vi.fn();
	draw({ onapply: applied });

	const pill = host.querySelectorAll('.kept')[1];
	expect(pill).toBeTruthy();
	savedSearches.editing = {
		id: 'two',
		name: 'Remix',
		draft: 'tags=Remix&sites=Lanternfield',
		kind: 'asset'
	};
	flushSync();

	expect(applied).not.toHaveBeenCalled();
	expect(editingRegion()?.querySelector('h3')?.textContent).toContain('Remix');
});

it('draws the DRAFT, not what is narrowing the screen', () => {
	savedSearches.editing = {
		id: 'two',
		name: 'Remix',
		draft: 'tags=Remix&sites=Lanternfield',
		kind: 'asset'
	};
	draw({ current: 'tags=beach&rating=8' });

	const words = editingRegion()?.textContent ?? '';
	expect(words).toContain('Lanternfield');
	expect(words).not.toContain('beach');
});

it('leaves the screen alone on Cancel, and stops editing', () => {
	const applied = vi.fn();
	savedSearches.editing = { id: 'two', name: 'Remix', draft: 'tags=Remix', kind: 'asset' };
	draw({ onapply: applied });

	pressing('Cancel')?.click();
	flushSync();

	expect(savedSearches.editing).toBeNull();
	expect(applied).not.toHaveBeenCalled();
});

it('keeps the DRAFT on Save, and still leaves the screen alone', () => {
	const applied = vi.fn();
	const update = vi.spyOn(savedSearches, 'update').mockResolvedValue(undefined);
	savedSearches.editing = {
		id: 'two',
		name: 'Remix',
		draft: 'tags=Remix&sites=Lanternfield',
		kind: 'asset'
	};
	draw({ current: 'tags=beach', onapply: applied });

	pressing('Save')?.click();

	return vi.waitFor(() => {
		expect(update).toHaveBeenCalledWith('Remix', 'tags=Remix&sites=Lanternfield', 'asset');
		expect(savedSearches.editing).toBeNull();
		expect(applied).not.toHaveBeenCalled();
		update.mockRestore();
	});
});

it('leaves the edit standing when the save is refused', () => {
	const update = vi.spyOn(savedSearches, 'update').mockRejectedValue(new Error('no'));
	savedSearches.editing = { id: 'two', name: 'Remix', draft: 'tags=Remix', kind: 'asset' };
	draw();

	pressing('Save')?.click();

	return vi.waitFor(() => {
		expect(savedSearches.editing).not.toBeNull();
		update.mockRestore();
	});
});

it('says a kept filter was picked, which is what shuts the panel behind it', () => {
	const applied = vi.fn();
	draw({ onapply: applied });

	host.querySelector<HTMLElement>('.name')?.click();

	expect(applied).toHaveBeenCalledWith('tags=runway');
});

it('the chips under Editing answer to the three verbs the host handed down', () => {
	const flipped = vi.fn();
	const dropped = vi.fn();
	const switched = vi.fn();
	savedSearches.editing = {
		id: 'one',
		name: 'Runway clips',
		draft: 'tags=runway|Edited',
		kind: 'asset'
	};
	draw({ onflip: flipped, ondrop: dropped, onswitchmatch: switched });

	const editing = editingRegion()!;
	editing.querySelectorAll<HTMLElement>('.chip .body')[1]?.click();
	editing.querySelector<HTMLElement>('.chip .remove')?.click();
	editing.querySelector<HTMLElement>('.aside button')?.click();

	expect(flipped).toHaveBeenCalledWith('tags', 'Edited');
	expect(dropped).toHaveBeenCalledWith('tags', 'runway');
	expect(switched).toHaveBeenCalledWith('tags', 'runway|Edited');
});

it('draws two values of one dimension as two chips, exactly as the bar does', () => {
	savedSearches.editing = {
		id: 'one',
		name: 'Runway clips',
		draft: 'tags=runway|Edited&tags=-Remix',
		kind: 'asset'
	};
	draw({ onflip: vi.fn(), ondrop: vi.fn(), onswitchmatch: vi.fn() });

	const chips = [...editingRegion()!.querySelectorAll('.chip')].map((one) =>
		(one.textContent ?? '').replace(/\s+/g, ' ').trim()
	);
	expect(chips).toHaveLength(3);
	expect(chips[0]).toContain('runway');
	expect(chips[0]).not.toContain('Edited');
	expect(chips[1]).toContain('Edited');
	expect(chips[2]).toContain('not');
	expect(chips[2]).toContain('Remix');
});

it('the chips only DESCRIBE where the host offered no verbs', () => {
	savedSearches.editing = { id: 'one', name: 'Runway clips', draft: 'tags=runway', kind: 'asset' };
	draw();

	expect(editingRegion()!.querySelector('button.remove')).toBeNull();
});

it('draws ONE box, with the edit inside it rather than under it', () => {
	savedSearches.editing = { id: 'one', name: 'Runway clips', draft: 'tags=runway', kind: 'asset' };
	draw();

	const section = host.querySelector('section[aria-label="Saved filters"]')!;
	expect(section.querySelector('[aria-label="Editing a saved filter"]')).not.toBeNull();
	expect(host.querySelectorAll('section')).toHaveLength(1);
});

it('lets the panel fall shut while an edit is open', () => {
	savedSearches.editing = { id: 'one', name: 'Runway clips', draft: 'tags=runway', kind: 'asset' };
	draw();

	expect(editingRegion()!.hasAttribute('data-unfinished')).toBe(false);
});

it('offers no Edit where the host cannot edit', () => {
	draw({ editable: false });

	expect(host.querySelector('.kept')).not.toBeNull();
	expect(host.textContent).not.toContain('No saved filters yet');
});

it('draws Everything when the draft narrows to nothing at all', () => {
	savedSearches.editing = { id: 'one', name: 'Runway clips', draft: '', kind: 'asset' };
	draw();

	expect(editingRegion()?.textContent).toContain('Everything');
});

function held(): { promise: Promise<void>; finish: () => void } {
	let finish: () => void = () => {};
	const promise = new Promise<void>((resolve) => {
		finish = resolve;
	});
	return { promise, finish };
}

it('turns the Save while it is being written, and refuses a second press', async () => {
	const waiting = held();
	const update = vi.spyOn(savedSearches, 'update').mockReturnValue(waiting.promise);
	savedSearches.editing = { id: 'two', name: 'Remix', draft: 'tags=Remix', kind: 'asset' };
	draw();

	const save = pressing('Save')!;
	save.click();
	flushSync();

	expect(save.getAttribute('aria-busy')).toBe('true');
	expect(save.disabled).toBe(true);
	expect(pressing('Cancel')?.disabled).toBe(true);

	save.click();
	waiting.finish();

	await vi.waitFor(() => {
		expect(savedSearches.editing).toBeNull();
	});
	expect(update).toHaveBeenCalledTimes(1);
	update.mockRestore();
});

it('turns the pill that "Update from current filters" was asked about, and only that one', async () => {
	const waiting = held();
	const update = vi.spyOn(savedSearches, 'update').mockReturnValue(waiting.promise);
	draw({ current: 'tags=beach' });

	host.querySelector<HTMLElement>('.kept button.more')?.click();
	const row = await vi.waitFor(() => {
		const found = [...document.querySelectorAll('[role="menuitem"]')].find((one) =>
			(one.textContent ?? '').includes('Update from current filters')
		);
		expect(found).toBeTruthy();
		return found as HTMLElement;
	});
	row.click();

	await vi.waitFor(() => {
		expect(host.querySelector('.kept .spinner')).not.toBeNull();
	});
	expect(host.querySelectorAll('.kept .spinner')).toHaveLength(1);

	host.querySelector<HTMLElement>('.kept button.more')?.click();
	const again = await vi.waitFor(() => {
		const found = [...document.querySelectorAll('[role="menuitem"]')].find((one) =>
			(one.textContent ?? '').includes('Update from current filters')
		);
		expect(found).toBeTruthy();
		return found as HTMLElement;
	});
	again.click();
	flushSync();
	expect(update).toHaveBeenCalledTimes(1);

	waiting.finish();

	await vi.waitFor(() => {
		expect(host.querySelector('.kept .spinner')).toBeNull();
	});
	expect(update).toHaveBeenCalledWith('Runway clips', 'tags=beach', 'asset');
	update.mockRestore();
});
