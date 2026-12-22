// SPDX-License-Identifier: AGPL-3.0-or-later
/* A card things are dropped on: which drags it lights for, and what a drop files where. */
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
	ASSIGN_TYPE,
	carriesALink,
	dropTarget,
	overADropZone,
	readLink,
	type DropTarget
} from './drag-assign.svelte';

function drag(store: Record<string, string>, target: EventTarget = document.body): DragEvent {
	const dataTransfer = {
		dropEffect: 'none',
		types: Object.keys(store),
		getData: (type: string) => store[type] ?? ''
	};
	return {
		dataTransfer,
		target,
		preventDefault: vi.fn(),
		stopPropagation: vi.fn()
	} as unknown as DragEvent;
}

const files = (kind = 'asset') => ({ [ASSIGN_TYPE]: JSON.stringify({ kind, ids: ['f1', 'f2'] }) });
const LINK = { 'text/uri-list': 'https://example.test/clip' };

function card(over: Partial<DropTarget> = {}) {
	const onassign = vi.fn();
	const onlink = vi.fn();
	return {
		onassign,
		onlink,
		target: dropTarget({ kind: 'asset', targetId: 'p1', onassign, onlink, ...over })
	};
}

afterEach(() => {
	document.body.innerHTML = '';
});

describe('a card under a drag', () => {
	it('stays lit while the pointer crosses what is inside it, and goes out as it leaves', () => {
		const { target } = card();
		target.handlers.ondragenter(drag(files()));
		target.handlers.ondragenter(drag(files()));
		target.handlers.ondragleave();
		expect(target.over).toBe(true);
		target.handlers.ondragleave();
		target.handlers.ondragleave();
		expect(target.over).toBe(false);

		target.handlers.ondragenter(drag(files()));
		target.reset();
		expect(target.over).toBe(false);
	});

	it('says it is linking, so the browser allows the drop', () => {
		const { target } = card();
		const over = drag(files());
		target.handlers.ondragover(over);
		expect(over.preventDefault).toHaveBeenCalled();
		expect(over.dataTransfer?.dropEffect).toBe('link');
	});

	it('takes no notice of what it does not take', () => {
		const { target } = card({ onassign: undefined, onlink: undefined });
		for (const event of [drag(files()), drag(LINK), drag({ Files: '' })]) {
			target.handlers.ondragenter(event);
			target.handlers.ondragover(event);
			expect(event.preventDefault).not.toHaveBeenCalled();
		}
		expect(target.over).toBe(false);
		expect(target.zone).toBeUndefined();
		expect(card().target.zone).toBe('link');
	});
});

describe('a drop', () => {
	it('files what was dragged under this card, and puts the light out', () => {
		const { target, onassign, onlink } = card();
		target.handlers.ondragenter(drag(files()));
		target.handlers.ondrop(drag(files()));
		expect(onassign).toHaveBeenCalledWith(['f1', 'f2'], 'p1');
		expect(onlink).not.toHaveBeenCalled();
		expect(target.over).toBe(false);
	});

	it('of another kind of thing does nothing', () => {
		const { target, onassign } = card();
		const dropped = drag(files('person'));
		target.handlers.ondrop(dropped);
		expect(onassign).not.toHaveBeenCalled();
		expect(dropped.preventDefault).not.toHaveBeenCalled();
	});

	it('of a link is fetched for this card alone, never by the window too', () => {
		const { target, onlink } = card();
		const dropped = drag(LINK);
		target.handlers.ondrop(dropped);
		expect(onlink).toHaveBeenCalledWith('https://example.test/clip', 'p1');
		expect(dropped.stopPropagation).toHaveBeenCalled();
	});

	it('of a link is left for the window by a card that takes none', () => {
		const { target } = card({ onlink: undefined });
		const dropped = drag(LINK);
		target.handlers.ondrop(dropped);
		expect(dropped.stopPropagation).not.toHaveBeenCalled();
		const empty = drag({ 'text/uri-list': '' });
		card().target.handlers.ondrop(empty);
		expect(empty.preventDefault).not.toHaveBeenCalled();
	});
});

describe('a link in a drag', () => {
	it('is the first line of a list, and never a comment in one', () => {
		expect(readLink(drag({ 'text/uri-list': ' https://a.test \r\nhttps://b.test' }))).toBe(
			'https://a.test'
		);
		expect(readLink(drag({ 'text/uri-list': '# a comment\nhttps://b.test' }))).toBeNull();
		expect(readLink(drag({ 'text/plain': 'https://c.test' }))).toBe('https://c.test');
		expect(readLink({ dataTransfer: null } as DragEvent)).toBeNull();
	});

	it("is not one of Sift's own drags", () => {
		expect(carriesALink(drag(LINK))).toBe(true);
		expect(carriesALink(drag({ ...files(), 'text/plain': 'x' }))).toBe(false);
		expect(carriesALink(drag({ Files: '' }))).toBe(false);
		expect(carriesALink({ dataTransfer: null } as DragEvent)).toBe(false);
	});
});

describe('a place that takes a drop itself', () => {
	function inside(zone: string | null): Element {
		const card = document.createElement('div');
		if (zone !== null) card.setAttribute('data-drop-zone', zone);
		const child = card.appendChild(document.createElement('span'));
		document.body.append(card);
		return child;
	}

	it('is any zone for a file, and one marked for links only for a link', () => {
		expect(overADropZone(drag({ Files: '' }, inside('')))).toBe(true);
		expect(overADropZone(drag(LINK, inside('link')))).toBe(true);
		expect(overADropZone(drag({ Files: '' }, inside('link')))).toBe(false);
		expect(overADropZone(drag(LINK, inside(null)))).toBe(false);
		expect(overADropZone(drag(LINK, window))).toBe(false);
	});
});
