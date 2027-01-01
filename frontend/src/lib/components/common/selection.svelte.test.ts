import { describe, expect, it } from 'vitest';
import { Selection } from './selection.svelte';

const items = ['a', 'b', 'c', 'd', 'e'];

const plain = { shiftKey: false, ctrlKey: false, metaKey: false };
const shift = { shiftKey: true, ctrlKey: false, metaKey: false };
const ctrl = { shiftKey: false, ctrlKey: true, metaKey: false };
const meta = { shiftKey: false, ctrlKey: false, metaKey: true };

describe('picking', () => {
	it('starts with nothing picked', () => {
		const selection = new Selection();

		expect(selection.count).toBe(0);
		expect(selection.isEmpty).toBe(true);
	});

	it('a plain click ADDS, rather than starting a new selection', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('c', plain, items);

		expect(selection.ordered(items)).toEqual(['a', 'c']);
	});

	it('and a plain click on something already picked takes it away', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('c', plain, items);
		selection.pick('a', plain, items);

		expect(selection.ordered(items)).toEqual(['c']);
	});

	it('a pick the screen no longer shows is still picked, after the visible ones', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('c', plain, items);

		expect(selection.ordered(['c', 'd'])).toEqual(['c', 'a']);
		expect(selection.ordered([])).toEqual(['a', 'c']);
	});

	it('starting from nothing is the long press, not a click', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('c', plain, items);

		selection.only('e');

		expect(selection.ordered(items)).toEqual(['e']);
	});

	it('ctrl-click adds without dropping what is already picked', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('c', ctrl, items);

		expect(selection.ordered(items)).toEqual(['a', 'c']);
	});

	it('the same on a mac, where the key is cmd', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('c', meta, items);

		expect(selection.ordered(items)).toEqual(['a', 'c']);
	});

	it('ctrl-click on something already picked takes it away again', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('b', ctrl, items);
		selection.pick('a', ctrl, items);

		expect(selection.ordered(items)).toEqual(['b']);
	});
});

describe('ranges', () => {
	it('shift-click takes everything between', () => {
		const selection = new Selection();
		selection.pick('b', plain, items);
		selection.pick('d', shift, items);

		expect(selection.ordered(items)).toEqual(['b', 'c', 'd']);
	});

	it('and it works backwards', () => {
		const selection = new Selection();
		selection.pick('d', plain, items);
		selection.pick('b', shift, items);

		expect(selection.ordered(items)).toEqual(['b', 'c', 'd']);
	});

	it('a range dragged too far can be dragged back', () => {
		const selection = new Selection();
		selection.pick('b', plain, items);
		selection.pick('e', shift, items);

		expect(selection.ordered(items)).toEqual(['b', 'c', 'd', 'e']);

		selection.pick('c', shift, items);

		expect(selection.ordered(items)).toEqual(['b', 'c']);
	});

	it('and a range does not swallow what was picked before it', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.pick('c', ctrl, items);
		selection.pick('e', shift, items);

		expect(selection.ordered(items)).toEqual(['a', 'c', 'd', 'e']);
	});

	it('shift-click with nothing picked yet is just a click', () => {
		const selection = new Selection();
		selection.pick('c', shift, items);

		expect(selection.ordered(items)).toEqual(['c']);
	});

	it('shift-click onto something not in the list changes nothing', () => {
		const selection = new Selection();
		selection.pick('b', plain, items);
		selection.pick('gone', shift, items);

		expect(selection.ordered(items)).toEqual(['b']);
	});

	it('ranges from an anchor that has left the list start over', () => {
		const selection = new Selection();
		selection.pick('b', plain, items);
		selection.retain(['c', 'd', 'e']);
		selection.pick('d', shift, ['c', 'd', 'e']);

		expect(selection.ordered(['c', 'd', 'e'])).toEqual(['d']);
	});
});

describe('what comes out', () => {
	it('is in the order on screen, not the order clicked', () => {
		const selection = new Selection();
		selection.pick('d', plain, items);
		selection.pick('a', ctrl, items);
		selection.pick('c', ctrl, items);

		expect(selection.ordered(items)).toEqual(['a', 'c', 'd']);
	});
});

describe('select all', () => {
	it('takes everything on screen', () => {
		const selection = new Selection();
		selection.toggleAll(items);

		expect(selection.count).toBe(5);
	});

	it('and drops it all when everything is already picked', () => {
		const selection = new Selection();
		selection.toggleAll(items);
		selection.toggleAll(items);

		expect(selection.isEmpty).toBe(true);
	});

	it('a partial selection becomes everything rather than nothing', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.toggleAll(items);

		expect(selection.count).toBe(5);
	});

	it('on an empty list it picks nothing rather than claiming to have picked everything', () => {
		const selection = new Selection();
		selection.toggleAll([]);

		expect(selection.isEmpty).toBe(true);
	});
});

describe('when the list changes underneath', () => {
	it('anything no longer on screen is forgotten', () => {
		const selection = new Selection();
		selection.toggleAll(items);

		selection.retain(['a', 'b']);

		expect(selection.ordered(['a', 'b'])).toEqual(['a', 'b']);
		expect(selection.count).toBe(2);
	});

	it('and a list that lost nothing leaves the selection alone', () => {
		const selection = new Selection();
		selection.pick('a', plain, items);
		selection.retain(items);

		expect(selection.ordered(items)).toEqual(['a']);
	});
});

describe('taking back a click', () => {
	const ITEMS = ['a', 'b', 'c', 'd', 'e'];

	it('undoes a whole shift-run in one press, not one tile at a time', () => {
		const selection = new Selection();
		selection.only('a');
		selection.extendTo('e', ITEMS);
		expect(selection.count).toBe(5);

		expect(selection.undo()).toBe(true);

		expect([...selection.ids]).toEqual(['a']);
		expect(selection.undo()).toBe(true);
		expect(selection.isEmpty).toBe(true);
		expect(selection.canUndo).toBe(false);
	});

	it('brings a whole selection back after a mis-hit Clear', () => {
		const selection = new Selection();
		selection.only('a');
		selection.toggle('c');
		selection.clear();
		expect(selection.isEmpty).toBe(true);

		expect(selection.undo()).toBe(true);

		expect([...selection.ids].sort()).toEqual(['a', 'c']);
	});

	it('puts back whatever undo just took away', () => {
		const selection = new Selection();
		selection.only('a');
		selection.toggle('b');
		selection.undo();
		expect([...selection.ids]).toEqual(['a']);

		expect(selection.redo()).toBe(true);

		expect([...selection.ids].sort()).toEqual(['a', 'b']);
	});

	it('drops what was taken back once a new click carries on from there', () => {
		const selection = new Selection();
		selection.only('a');
		selection.toggle('b');
		selection.undo();
		selection.toggle('d');

		expect(selection.canRedo).toBe(false);
		expect(selection.redo()).toBe(false);
	});

	it('does nothing, and says so, with nothing to take back', () => {
		const selection = new Selection();
		expect(selection.canUndo).toBe(false);
		expect(selection.undo()).toBe(false);
		expect(selection.redo()).toBe(false);
	});

	it('empties the steps when the screen underneath does', () => {
		const selection = new Selection();
		selection.only('a');
		selection.toggle('b');
		expect(selection.canUndo).toBe(true);

		selection.retain(['c', 'd']);

		expect(selection.canUndo).toBe(false);
		expect(selection.undo()).toBe(false);
	});

	it('keeps the steps while the screen holds still', () => {
		const selection = new Selection();
		selection.only('a');
		selection.toggle('b');

		selection.retain(ITEMS);

		expect(selection.canUndo).toBe(true);
		expect(selection.undo()).toBe(true);
		expect([...selection.ids]).toEqual(['a']);
	});
});

describe('picking a whole question', () => {
	const page = ['a', 'b'];
	const everything = ['a', 'b', 'c', 'd', 'e'];

	it('hands the verb every id, not the ones that happen to be drawn', () => {
		const selection = new Selection();

		selection.pickWholeQuery(everything);

		expect(selection.count).toBe(5);
		expect(selection.ordered(page)).toEqual(everything);
		expect(selection.ordered(page)).toHaveLength(selection.count);
	});

	it('keeps them when the page underneath is re-read', () => {
		const selection = new Selection();
		selection.pickWholeQuery(everything);

		selection.retain(page);

		expect(selection.count).toBe(5);
		expect(selection.ordered(page)).toEqual(everything);
	});

	it('does not clear itself when it is pressed a second time', () => {
		const selection = new Selection();

		selection.pickWholeQuery(everything);
		selection.pickWholeQuery(everything);

		expect(selection.count).toBe(5);
	});

	it('is a pick of the SCREEN again the moment a tile is clicked', () => {
		const selection = new Selection();
		selection.pickWholeQuery(everything);

		selection.pick('c', plain, everything);

		expect(selection.beyondScreen).toBe(false);
		selection.retain(page);
		expect(selection.ordered(page)).toEqual(page);
	});

	it('and a select-all over the page is a pick of the screen too', () => {
		const selection = new Selection();
		selection.pickWholeQuery(everything);

		selection.toggleAll(page);

		expect(selection.beyondScreen).toBe(false);
		expect(selection.count).toBe(0);

		selection.toggleAll(page);
		expect(selection.beyondScreen).toBe(false);
		expect(selection.ordered(page)).toEqual(page);
	});

	it('takes the whole thing back in one step, under its own rules', () => {
		const selection = new Selection();
		selection.only('a');

		selection.pickWholeQuery(everything);
		expect(selection.undo()).toBe(true);
		expect(selection.beyondScreen).toBe(false);
		expect(selection.ordered(page)).toEqual(['a']);

		expect(selection.redo()).toBe(true);
		expect(selection.beyondScreen).toBe(true);
		expect(selection.ordered(page)).toEqual(everything);
	});

	it('lets go of everything on a clear, like any other pick', () => {
		const selection = new Selection();
		selection.pickWholeQuery(everything);

		selection.clear();

		expect(selection.count).toBe(0);
		expect(selection.beyondScreen).toBe(false);
	});
});

describe('a run, and which way it paints', () => {
	it('picks everything it crosses when it began on a tile nobody had picked', () => {
		const selection = new Selection();
		selection.toggle('a');

		selection.beginRun('b');
		selection.extendTo('d', items);

		expect(selection.ordered(items)).toEqual(['a', 'b', 'c', 'd']);
	});

	it('UNPICKS everything it crosses when it began on a tile that was picked', () => {
		const selection = new Selection();
		selection.toggleAll(['a', 'b', 'c', 'd']);

		selection.beginRun('b');
		selection.extendTo('d', items);

		expect(selection.ordered(items)).toEqual(['a']);
	});

	it('gives back what a PICK run overshot when the hand comes back', () => {
		const selection = new Selection();

		selection.beginRun('b');
		selection.extendTo('d', items);
		selection.extendTo('c', items);

		expect(selection.ordered(items)).toEqual(['b', 'c']);
	});

	it('gives back what an UNPICK run overshot when the hand comes back', () => {
		const selection = new Selection();
		selection.toggleAll(['a', 'b', 'c', 'd']);

		selection.beginRun('b');
		selection.extendTo('d', items);
		selection.extendTo('c', items);

		expect(selection.ordered(items)).toEqual(['a', 'd']);
	});

	it('leaves a tile the run crossed and left exactly as it found it', () => {
		const selection = new Selection();
		selection.toggle('c');

		selection.beginRun('a');
		selection.extendTo('d', items);
		selection.extendTo('a', items);

		expect(selection.ordered(items)).toEqual(['a', 'c']);
	});

	it('takes the whole movement back in one press, onto a selection that was on screen', () => {
		const selection = new Selection();
		selection.toggleAll(['a', 'b', 'c', 'd']);

		selection.beginRun('b');
		selection.extendTo('d', items);

		expect(selection.undo()).toBe(true);
		expect(selection.ordered(items)).toEqual(['a', 'b', 'c', 'd']);
	});

	it('forgets the direction when the hand is lifted', () => {
		const selection = new Selection();
		selection.toggleAll(['a', 'b', 'c', 'd']);
		selection.beginRun('b');
		selection.extendTo('d', items);
		selection.endRun();

		selection.extendTo('d', items);

		expect(selection.ordered(items)).toEqual(['a', 'b', 'c', 'd']);
	});
});

it('gives an act the order things were picked in, and leaves a list it did not pick alone', () => {
	const picks = new Selection();
	for (const id of ['c', 'a', 'b', 'd']) picks.toggle(id);
	expect(picks.ordered(['a', 'b', 'c', 'd'])).toEqual(['a', 'b', 'c', 'd']);
	expect(picks.asPicked(['a', 'b', 'c', 'd'])).toEqual(['c', 'a', 'b', 'd']);
	expect(picks.asPicked(['b', 'c'])).toEqual(['c', 'b']);
	expect(picks.asPicked(['b', 'x', 'a'])).toEqual(['b', 'x', 'a']);
});
