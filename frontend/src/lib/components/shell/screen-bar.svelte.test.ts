import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { page } from '$app/state';
import { LEAVE_MS } from '$lib/components/common/popover-leave.svelte';
import { FIELD_FLOOR, screenBar } from './screen-bar.svelte';

const FILTERS = 'filters';
const SORT = 'a second panel';
const SAVED = 'saved';

const AFTER_THE_GRACE = 1000;

beforeEach(() => {
	vi.useFakeTimers();
	screenBar.close();
});

afterEach(() => {
	screenBar.close();
	document.body.innerHTML = '';
	vi.useRealTimers();
});

describe('pressing', () => {
	it('opens what was pressed, and a second press on the same one shuts it', () => {
		screenBar.toggle(FILTERS);
		expect(screenBar.open).toBe(FILTERS);

		screenBar.toggle(FILTERS);
		expect(screenBar.open).toBe(null);
	});

	it('moves to the other menu rather than shutting, when a different one is pressed', () => {
		screenBar.toggle(FILTERS);
		screenBar.toggle(SORT);
		expect(screenBar.open).toBe(SORT);
	});

	it('leaves a PRESSED panel open however far the pointer goes', () => {
		screenBar.toggle(FILTERS);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);
	});
});

function placed(element: Element, top: number, bottom: number): void {
	element.getBoundingClientRect = () =>
		({ left: 100, right: 300, top, bottom, width: 200, height: bottom - top }) as DOMRect;
}

function pointerAt(x: number, y: number): void {
	window.dispatchEvent(new MouseEvent('pointermove', { clientX: x, clientY: y }));
}

describe('crossing from the row to what it opened', () => {
	function drawn(): void {
		const row = document.createElement('div');
		const panel = document.createElement('div');
		panel.className = 'bar-panel';
		document.body.append(row, panel);
		placed(row, 20, 55);
		placed(panel, 61, 400);
		screenBar.triggers = row;
	}

	it('stays open for as long as the pointer is in the gap between them', () => {
		drawn();
		screenBar.showByHover(FILTERS);
		pointerAt(200, 58);
		screenBar.leaving();

		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);

		pointerAt(900, 58);
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(null);
	});

	it('gives the pointer the same grace every other panel does', () => {
		drawn();
		screenBar.showByHover(FILTERS);
		pointerAt(900, 300);
		screenBar.leaving();

		vi.advanceTimersByTime(LEAVE_MS - 1);
		expect(screenBar.open).toBe(FILTERS);
		vi.advanceTimersByTime(2);
		expect(screenBar.open).toBe(null);
	});
});

describe('pointing', () => {
	it('opens, and shuts again once the pointer has been gone for the grace', () => {
		screenBar.showByHover(FILTERS);
		expect(screenBar.open).toBe(FILTERS);

		screenBar.leaving();
		vi.advanceTimersByTime(100);
		expect(screenBar.open).toBe(FILTERS);

		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(null);
	});

	it('is pinned by a press, and then shuts only when pressed', () => {
		screenBar.showByHover(FILTERS);
		expect(screenBar.pin(FILTERS)).toBe(true);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);
		expect(screenBar.pin(FILTERS), 'a pressed one is not pinned again').toBe(false);
	});

	it('stays open when the pointer comes back before the grace runs out', () => {
		screenBar.showByHover(FILTERS);
		screenBar.leaving();
		vi.advanceTimersByTime(100);
		screenBar.stillHere();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);
	});

	it('stays open while something inside it has a layer of its own up', () => {
		screenBar.showByHover(FILTERS);
		const list = document.createElement('div');
		list.setAttribute('role', 'listbox');
		document.body.append(list);

		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);

		list.remove();
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(null);
	});
});

describe('pointing and then pressing', () => {
	it('PINS what the pointer opened rather than shutting it', () => {
		screenBar.showByHover(FILTERS);
		screenBar.toggle(FILTERS);
		expect(screenBar.open).toBe(FILTERS);
	});

	it('and the pinned panel then survives the pointer leaving', () => {
		screenBar.showByHover(FILTERS);
		screenBar.toggle(FILTERS);

		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);
	});

	it('takes a second press to shut it, which is the only way left to ask', () => {
		screenBar.showByHover(FILTERS);
		screenBar.toggle(FILTERS);
		screenBar.toggle(FILTERS);
		expect(screenBar.open).toBe(null);
	});

	it('still moves to the other menu when the press is on a different one', () => {
		screenBar.showByHover(FILTERS);
		screenBar.toggle(SORT);
		expect(screenBar.open).toBe(SORT);
	});
});

describe('opened from somewhere else on the screen', () => {
	it('is a press, not a point: a cell on the wall opens the panel and it stays', () => {
		screenBar.show(FILTERS);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);
	});
});

describe('shutting', () => {
	it('cancels a close already counting down, so nothing reopens behind it', () => {
		screenBar.showByHover(FILTERS);
		screenBar.leaving();
		screenBar.close();
		expect(screenBar.open).toBe(null);

		screenBar.toggle(SORT);
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(SORT);
	});

	it('forgets that the pointer was what opened it', () => {
		screenBar.showByHover(FILTERS);
		screenBar.close();
		screenBar.toggle(FILTERS);

		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);
	});
});

describe('a panel somebody is typing in has not been left', () => {
	function aPanelHolding(what: HTMLElement): void {
		const panel = document.createElement('div');
		panel.className = 'bar-panel';
		panel.append(what);
		document.body.append(panel);
		what.focus();
	}

	it('stays open while the caret is in a box inside it', () => {
		const box = document.createElement('input');
		aPanelHolding(box);

		screenBar.showByHover(SAVED);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);

		expect(screenBar.open, 'the box was taken away mid-word').toBe(SAVED);
	});

	it('shuts once the box has gone, so it is not pinned for ever', () => {
		const box = document.createElement('input');
		aPanelHolding(box);
		screenBar.showByHover(SAVED);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(SAVED);

		box.blur();
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);

		expect(screenBar.open).toBe(null);
	});

	it('does not count a box that is somewhere else on the page', () => {
		const elsewhere = document.createElement('input');
		document.body.append(elsewhere);
		elsewhere.focus();

		screenBar.showByHover(SAVED);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);

		expect(screenBar.open).toBe(null);
	});

	it('does not count a BUTTON inside the panel, only something that takes text', () => {
		const pressed = document.createElement('button');
		aPanelHolding(pressed);

		screenBar.showByHover(SAVED);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);

		expect(screenBar.open).toBe(null);
	});
});

describe('a panel with a dialog it opened over it', () => {
	it.each(['dialog', 'alertdialog'])('stays open under the %s role', (role) => {
		const over = document.createElement('div');
		over.setAttribute('role', role);
		document.body.append(over);
		screenBar.showByHover(FILTERS);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);
		over.remove();
	});
});

describe('a panel holding something unfinished', () => {
	function panelHolding(markup: string) {
		const panel = document.createElement('div');
		panel.className = 'bar-panel';
		panel.innerHTML = markup;
		document.body.append(panel);
	}

	it('does not fall shut on the pointer leaving', () => {
		panelHolding('<div data-unfinished><button>Save</button></div>');
		screenBar.showByHover(FILTERS);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);

		expect(screenBar.open).toBe(FILTERS);
	});

	it('still falls shut when nothing in it is half done', () => {
		panelHolding('<div><button>Save</button></div>');
		screenBar.showByHover(FILTERS);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);

		expect(screenBar.open).toBeNull();
	});

	it('is shut outright by anything that asks, mode or not', () => {
		panelHolding('<div data-unfinished><button>Save</button></div>');
		screenBar.showByHover(FILTERS);
		screenBar.close();

		expect(screenBar.open).toBeNull();
	});

	it('ignores something unfinished OUTSIDE the panel', () => {
		const stray = document.createElement('div');
		stray.setAttribute('data-unfinished', '');
		document.body.append(stray);
		screenBar.showByHover(FILTERS);
		screenBar.leaving();
		vi.advanceTimersByTime(AFTER_THE_GRACE);

		expect(screenBar.open).toBeNull();
	});
});

describe('a draft keeps the panel its box', () => {
	afterEach(() => {
		screenBar.drafting(false);
		screenBar.leaving();
		screenBar.close();
	});

	it('holds while a draft is open, whatever the pointer does', () => {
		screenBar.showByHover(FILTERS);
		screenBar.stillHere();
		screenBar.drafting(true);
		expect(screenBar.shapeHeld).toBe(true);

		screenBar.leaving();
		expect(screenBar.shapeHeld).toBe(true);
	});

	it('holds past Cancel or Save while the pointer is still inside, and lets go when it leaves', () => {
		screenBar.showByHover(FILTERS);
		screenBar.stillHere();
		screenBar.drafting(true);
		screenBar.drafting(false);
		expect(screenBar.shapeHeld).toBe(true);
		vi.advanceTimersByTime(AFTER_THE_GRACE);
		expect(screenBar.open).toBe(FILTERS);

		screenBar.leaving();
		expect(screenBar.shapeHeld).toBe(false);
	});

	it('lets go immediately when the draft ends with the pointer elsewhere', () => {
		screenBar.showByHover(FILTERS);
		screenBar.drafting(true);
		screenBar.leaving();
		screenBar.drafting(false);
		expect(screenBar.shapeHeld).toBe(false);
	});

	it('holds nothing when no draft was ever open', () => {
		screenBar.showByHover(FILTERS);
		screenBar.stillHere();
		expect(screenBar.shapeHeld).toBe(false);
	});
});

describe('the room on the top bar', () => {
	let reporters: ResizeObserverCallback[] = [];
	let disconnected = 0;

	beforeEach(() => {
		reporters = [];
		disconnected = 0;
		vi.stubGlobal(
			'ResizeObserver',
			class {
				#report: ResizeObserverCallback;
				constructor(report: ResizeObserverCallback) {
					this.#report = report;
				}
				observe(): void {
					reporters.push(this.#report);
				}
				unobserve(): void {}
				disconnect(): void {
					disconnected += 1;
				}
			}
		);
	});

	afterEach(() => {
		vi.unstubAllGlobals();
		screenBar.barEnd = 0;
		screenBar.centreFloor = FIELD_FLOOR;
		screenBar.compact = false;
		Reflect.deleteProperty(page, 'route');
	});

	function barWithEnds(...widths: number[]): { bar: HTMLElement; parts: HTMLElement[] } {
		const bar = document.createElement('header');
		const actions = document.createElement('div');
		actions.className = 'actions';
		const parts = widths.map((width) => {
			const part = document.createElement('div');
			part.getBoundingClientRect = () => ({ width }) as DOMRect;
			return part;
		});
		actions.append(...parts);
		bar.append(actions);
		return { bar, parts };
	}

	function measured(): void {
		for (const report of reporters)
			report([] as unknown as ResizeObserverEntry[], null as unknown as ResizeObserver);
	}

	const onto = (id: string) => {
		Object.assign(page, { route: { id } });
		screenBar.publish(Symbol(id), {});
	};

	it('caps the centre group by the end group as drawn', () => {
		const { bar } = barWithEnds(100, 204);
		screenBar.watchRoom(bar);
		measured();
		expect(screenBar.barEnd).toBe(304);
	});

	it('hands nothing down to the row below, however short the bar', () => {
		const owner = Symbol('a wall');
		screenBar.watchRoom(barWithEnds(100, 204).bar);
		screenBar.publish(owner, { panels: [] });
		measured();
		expect(screenBar.tools.panels, 'a press was added to the row below').toEqual([]);
		for (const gone of ['roomOnTopBar', 'sizeOnBar', 'pasteOnBar', 'sizeHome'])
			expect(gone in screenBar, `the bar still decides ${gone}`).toBe(false);
		screenBar.release(owner);
	});

	it("adds the screen's menus to the field's floor, and only the field's where there are none", () => {
		const bar = document.createElement('header');
		const centre = document.createElement('div');
		centre.className = 'centre';
		const menus = document.createElement('div');
		menus.className = 'menus';
		menus.getBoundingClientRect = () => ({ width: 80 }) as DOMRect;
		centre.append(menus);
		bar.append(centre);
		screenBar.watchRoom(bar);
		measured();
		expect(screenBar.centreFloor).toBe(FIELD_FLOOR + 80);

		menus.remove();
		measured();
		expect(screenBar.centreFloor).toBe(FIELD_FLOOR);
	});

	it('lays every screen out for the widest end met, so moving between screens moves nothing', () => {
		const { bar, parts } = barWithEnds(100, 204);
		screenBar.watchRoom(bar);

		onto('/theater-wide');
		parts[1].getBoundingClientRect = () => ({ width: 292 }) as DOMRect;
		measured();
		expect(screenBar.barEnd).toBe(392);

		parts[1].getBoundingClientRect = () => ({ width: 204 }) as DOMRect;
		onto('/browse-narrow');
		expect(screenBar.barEnd, 'the centre widened between two screens').toBe(392);
		measured();
		expect(screenBar.barEnd, 'the narrower screen measured its own end over the widest').toBe(392);
	});

	it("remembers each screen's end across sittings, in this browser", async () => {
		localStorage.setItem(
			'sift.screen-bar.ends.1',
			JSON.stringify({ '/kept': 500, '/broken': 'x' })
		);
		vi.resetModules();
		const fresh = (await import('./screen-bar.svelte')).screenBar;
		fresh.watchRoom(barWithEnds(100, 204).bar);
		Object.assign(page, { route: { id: '/kept' } });
		fresh.publish(Symbol('kept'), {});
		expect(fresh.barEnd, 'the centre waited for a measurement').toBe(500);
		localStorage.removeItem('sift.screen-bar.ends.1');
	});

	function barIs(bar: HTMLElement, inlineSize: number): void {
		for (const report of reporters)
			report(
				[
					{
						target: bar,
						contentBoxSize: [{ inlineSize, blockSize: 56 }],
						contentRect: { width: inlineSize }
					}
				] as unknown as ResizeObserverEntry[],
				null as unknown as ResizeObserver
			);
	}

	function barNeeding611(): { bar: HTMLElement; parts: HTMLElement[] } {
		const built = barWithEnds(80, 268);
		const lead = document.createElement('div');
		lead.className = 'lead';
		const toggle = document.createElement('button');
		toggle.getBoundingClientRect = () => ({ width: 36 }) as DOMRect;
		lead.append(toggle);
		built.bar.prepend(lead);
		return built;
	}

	it('draws the end group tight where the field would go under its floor, and whole again', () => {
		const { bar, parts } = barNeeding611();
		screenBar.watchRoom(bar);
		barIs(bar, 700);
		expect(screenBar.compact).toBe(false);

		barIs(bar, 600);
		expect(screenBar.compact, 'the field was left under its floor').toBe(true);
		parts[1].getBoundingClientRect = () => ({ width: 168 }) as DOMRect;
		barIs(bar, 600);
		expect(screenBar.compact).toBe(true);
		expect(screenBar.barEnd, 'the centre is capped by the end as drawn').toBe(248);
		barIs(bar, 605);
		expect(screenBar.compact, 'it came back before the whole group fitted').toBe(true);

		barIs(bar, 611);
		expect(screenBar.compact, 'it stayed tight with room for the whole group').toBe(false);
	});

	it('drops the paste half where drawing the group tight is not enough, and brings it back', () => {
		const { bar, parts } = barNeeding611();
		const drawnAt = (width: number) =>
			(parts[1].getBoundingClientRect = () => ({ width }) as DOMRect);
		screenBar.watchRoom(bar);
		barIs(bar, 700);
		barIs(bar, 500);
		expect(screenBar.compact).toBe(true);
		expect(screenBar.tight, 'it went before the first saving was measured').toBe(false);

		drawnAt(168);
		barIs(bar, 500);
		expect(screenBar.tight, 'the field was left under its floor').toBe(true);
		drawnAt(132);
		barIs(bar, 500);
		expect(screenBar.tight).toBe(true);
		expect(screenBar.barEnd).toBe(212);
		barIs(bar, 510);
		expect(screenBar.tight, 'it came back before it fitted').toBe(true);

		barIs(bar, 511);
		expect(screenBar.tight, 'it stayed away with room for it').toBe(false);
		expect(screenBar.compact).toBe(true);
		drawnAt(168);
		barIs(bar, 611);
		expect(screenBar.compact).toBe(false);
	});

	it('measures what giving up saves again once the tile size comes or goes', () => {
		const { bar, parts } = barNeeding611();
		const drawnAt = (width: number) =>
			(parts[1].getBoundingClientRect = () => ({ width }) as DOMRect);
		screenBar.watchRoom(bar);
		barIs(bar, 700);
		barIs(bar, 500);
		drawnAt(168);
		barIs(bar, 500);
		drawnAt(68);
		barIs(bar, 500);
		expect(screenBar.tight).toBe(true);

		const size = document.createElement('label');
		size.className = 'size';
		parts[1].append(size);
		drawnAt(132);
		barIs(bar, 500);
		expect(screenBar.tight, 'it kept a saving that was measured without the tile size').toBe(false);
		drawnAt(168);
		barIs(bar, 500);
		expect(screenBar.tight).toBe(true);
		drawnAt(132);
		barIs(bar, 500);
		barIs(bar, 511);
		expect(screenBar.tight, 'it stayed away with room for it').toBe(false);
		drawnAt(168);
		barIs(bar, 611);
		expect(screenBar.compact, 'the whole group was taken for wider than it is').toBe(false);
	});

	it('gives back a teardown that stops watching', () => {
		const stop = screenBar.watchRoom(document.createElement('header'));
		stop();

		expect(disconnected).toBe(1);
	});

	it('does nothing at all where there is no ResizeObserver, rather than throwing', () => {
		vi.stubGlobal('ResizeObserver', undefined);

		expect(() => screenBar.watchRoom(document.createElement('header'))()).not.toThrow();
	});
});
