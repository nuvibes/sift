// SPDX-License-Identifier: AGPL-3.0-or-later
/* One group reviewed face by face: refusing the whole of it, an answer that did not land, a group
 * answered elsewhere, and turning its pages. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';

const mocks = vi.hoisted(() => ({
	faceGroup: vi.fn(),
	confirmGroups: vi.fn(),
	rejectFace: vi.fn(),
	rejectGroups: vi.fn(),
	one: vi.fn(),
	goto: vi.fn(),
	decided: vi.fn(),
	show: vi.fn(),
	opened: vi.fn()
}));

vi.mock('$app/navigation', () => ({ goto: mocks.goto, pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	page: {
		params: { person: 'person-1', pile: 'pile-1' },
		url: new URL('http://sift.test/organize/may-be/person-1/pile-1'),
		state: {}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$lib/people/faces.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	faceGroup: mocks.faceGroup,
	confirmGroups: mocks.confirmGroups,
	rejectFace: mocks.rejectFace,
	rejectGroups: mocks.rejectGroups
}));
vi.mock('$lib/people/people.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	people: { one: mocks.one }
}));
vi.mock('$lib/organize/organize.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	decided: mocks.decided,
	heldBoard: { found: null, ensure: async () => {}, refresh: async () => null }
}));
vi.mock('$lib/player/asset-view', async (original) => ({
	...(await original<Record<string, unknown>>()),
	openAsset: mocks.opened
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

import { ApiError } from '$lib/api/client';
import { libraryChanges } from '$lib/library/changes.svelte';
import MayBeReview from './MayBeReview.svelte';

const faces = (count: number, first = 0) =>
	Array.from({ length: count }, (_, n) => ({
		track_id: `f${first + n}`,
		asset_id: `asset-f${first + n}`,
		started_ms: 0,
		ended_ms: 0,
		picture_ms: 700,
		person_id: null,
		attribution: null
	}));

const group = (count: number, total = count, first = 0) => ({
	group: { id: 'pile-1', size: total, status: 'unidentified', faces: faces(count, first) },
	offset: first,
	total
});

/* The server's own pages of a group of `count`, without the faces answered No as this person. */
function serve(count: number): void {
	const no = new Set<string>();
	mocks.rejectFace.mockImplementation(async (id: string) => {
		no.add(id);
		return { changed: 1, decision_id: `no-${id}` };
	});
	/* What the shared message does with a press on its Undo. */
	mocks.decided.mockImplementation((_said, id: string | null, options) => {
		undo = async () => {
			no.delete(String(id).slice('no-'.length));
			await options?.after?.();
			await settle();
		};
	});
	mocks.faceGroup.mockImplementation(async (_id: string, page: { offset: number }) => {
		const left = faces(count).filter((one) => !no.has(one.track_id));
		return {
			group: {
				id: 'pile-1',
				size: left.length,
				status: 'unidentified',
				faces: left.slice(page.offset, page.offset + 60)
			},
			offset: page.offset,
			total: left.length
		};
	});
}

let undo: () => Promise<void> = async () => {};
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	for (const one of Object.values(mocks)) one.mockReset();
	mocks.one.mockResolvedValue({ id: 'person-1', name: 'Wren Halloway' });
	mocks.faceGroup.mockResolvedValue(group(3));
	mocks.rejectGroups.mockResolvedValue({ changed: 3, decision_id: 'receipt-2' });
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function render(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(MayBeReview, { target: host }) as Record<string, unknown>;
	flushSync();
	await settle();
}

const named = (label: string) =>
	host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
const lead = () => host.querySelector<HTMLButtonElement>('.answers .lead button');

async function refuseTheGroup(): Promise<void> {
	host
		.querySelector<HTMLButtonElement>('.answers .trail button')
		?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	[...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')]
		.find((one) => words(one) === 'No, none of this group')
		?.click();
	await settle();
}

describe('No, none of this group', () => {
	it('refuses this group alone, says how many, and goes back to Faces', async () => {
		await render();
		await refuseTheGroup();
		expect(mocks.rejectGroups).toHaveBeenCalledWith('person-1', ['pile-1']);
		expect(mocks.decided).toHaveBeenCalledWith(
			"Sift won't suggest those 3 faces for this Person again",
			'receipt-2'
		);
		expect(mocks.goto).toHaveBeenCalledWith('/organize/faces');
	});

	it('stays on the page, saying so, when it was refused', async () => {
		mocks.rejectGroups.mockRejectedValue(new Error('no'));
		await render();
		await refuseTheGroup();
		expect(mocks.show).toHaveBeenCalledWith("Sift couldn't discard those suggestions", {
			tone: 'error'
		});
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(lead()?.disabled).toBe(false);
	});
});

it('takes a face off the page when it is not them, leaving the rest to answer', async () => {
	serve(3);
	await render();
	named("No, this face isn't Wren Halloway")?.click();
	await settle();
	expect(mocks.rejectFace).toHaveBeenCalledWith('f0', 'person-1');
	expect(host.querySelectorAll('.faces li')).toHaveLength(2);
});

describe('Undo on a No', () => {
	const no = async () => {
		named("No, this face isn't Wren Halloway")!.click();
		await settle();
		await settle();
	};
	const heading = () => words(host.querySelector('.page-header h1'));
	const drawnIds = () => {
		for (const one of host.querySelectorAll<HTMLButtonElement>('.faces .face')) one.click();
		return mocks.opened.mock.calls.splice(0).map(([asset]: unknown[]) => String(asset));
	};

	it('offers the face again in its place, and counts it again', async () => {
		serve(3);
		await render();
		await no();
		const [said, receipt] = mocks.decided.mock.calls[0];
		expect(said).toEqual([
			"Sift won't suggest that face for ",
			expect.objectContaining({ kind: 'person', id: 'person-1' }),
			' again'
		]);
		expect(receipt).toBe('no-f0');
		expect(heading()).toBe('2 faces that could be Wren Halloway');

		await undo();

		expect(drawnIds()).toEqual(['asset-f0', 'asset-f1', 'asset-f2']);
		expect(heading()).toBe('3 faces that could be Wren Halloway');
	});

	it('brings back the last face of a group with nothing left to review', async () => {
		serve(1);
		await render();
		await no();
		expect(words(host)).toContain('Nothing left to review');
		await undo();
		expect(drawnIds()).toEqual(['asset-f0']);
	});

	it('is not offered where the server wrote nothing to take back', async () => {
		mocks.rejectFace.mockResolvedValue({ changed: 0, decision_id: null });
		await render();
		await no();
		expect(mocks.decided.mock.calls[0][1]).toBeNull();
	});
});

describe('an answer that did not land', () => {
	it('leaves the face on the page to answer again', async () => {
		mocks.rejectFace.mockRejectedValue(new Error('no'));
		await render();
		named("No, this face isn't Wren Halloway")?.click();
		await settle();
		expect(mocks.show).toHaveBeenCalledWith("Sift couldn't save that answer", { tone: 'error' });
		expect(host.querySelectorAll('.faces li')).toHaveLength(3);
	});

	it('says a Yes did not work and goes nowhere', async () => {
		mocks.confirmGroups.mockRejectedValue(new Error('no'));
		await render();
		lead()?.click();
		await settle();
		expect(mocks.show).toHaveBeenCalledWith("Sift couldn't confirm those faces", { tone: 'error' });
		expect(mocks.goto).not.toHaveBeenCalled();
		expect(lead()?.disabled).toBe(false);
	});

	it('takes one answer at a time', async () => {
		mocks.confirmGroups.mockReturnValue(new Promise(() => {}));
		await render();
		named('Yes, this face is Wren Halloway')?.click();
		flushSync();
		named("No, this face isn't Wren Halloway")?.click();
		await settle();
		expect(mocks.rejectFace).not.toHaveBeenCalled();
	});
});

describe('a Yes with nobody left to ask about', () => {
	it('goes back to Faces and counts what was named', async () => {
		mocks.confirmGroups.mockResolvedValue({ changed: 3, offered: 0 });
		await render();
		lead()?.click();
		await settle();
		expect(mocks.decided).toHaveBeenCalledWith('3 faces are named', null);
		expect(mocks.goto).toHaveBeenCalledWith('/organize/faces');
	});
});

describe('the page', () => {
	it('asks about them, not a name, where the person could not be read', async () => {
		mocks.one.mockRejectedValue(new Error('no'));
		await render();
		expect(words(host.querySelector('.page-header h1'))).toBe('Faces that could be one Person');
		expect(named('Yes, this face is them')).not.toBeNull();
	});

	it('says a group already answered is gone, and any other failure as one', async () => {
		mocks.faceGroup.mockRejectedValue(new ApiError(404, 'not_found', 'gone'));
		await render();
		expect(words(host)).toContain('You already answered this group');
		void unmount(drawn!);
		mocks.faceGroup.mockRejectedValue(new Error('no'));
		await render();
		expect(words(host)).toContain("Sift couldn't load this page. Try again in a moment.");
	});

	it('opens the file at the moment the face was found', async () => {
		await render();
		named('Open the file where this face was found')?.click();
		expect(mocks.opened).toHaveBeenCalledWith('asset-f0', [], 700);
	});

	it('answers for the faces on it where the group is longer, and turns to the next', async () => {
		mocks.faceGroup.mockImplementation(async (_id: string, page: { offset: number }) =>
			page.offset === 0 ? group(60, 130) : group(10, 130, 120)
		);
		await render();
		expect(words(lead())).toBe('Yes, these 60');

		named('Go to the last page')?.click();
		flushSync();
		await settle();
		expect(mocks.faceGroup).toHaveBeenLastCalledWith(
			'pile-1',
			{ limit: 60, offset: 120 },
			'person-1'
		);
		expect(words(lead())).toBe('Yes, these 10');
	});

	it('steps back a page, goes to the page a place is on, and back to the first', async () => {
		mocks.faceGroup.mockImplementation(async (_id: string, page: { offset: number }) =>
			group(10, 200, page.offset)
		);
		await render();
		const turn = async (label: string) => {
			named(label)!.click();
			await settle();
		};
		const asked = () => mocks.faceGroup.mock.calls.at(-1)![1].offset;

		await turn('Go to the last page');
		expect(asked()).toBe(180);
		await turn('Previous page');
		expect(asked()).toBe(120);

		await turn('Go to a position');
		const box = host.querySelector<HTMLInputElement>('input[aria-label="Go to position"]')!;
		box.value = '75';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await settle();
		expect(asked()).toBe(60);

		await turn('Go to the first page');
		expect(asked()).toBe(0);
	});

	it('follows a change made elsewhere, and says when the group went', async () => {
		vi.useFakeTimers();
		try {
			await render();
			mocks.faceGroup.mockResolvedValue(group(1));
			mocks.one.mockResolvedValue({ id: 'person-1', name: 'Wren Hale' });
			libraryChanges.changed();
			await vi.advanceTimersByTimeAsync(2000);
			flushSync();
			expect(words(host.querySelector('.page-header h1'))).toBe('One face that could be Wren Hale');

			mocks.faceGroup.mockRejectedValue(new Error('dropped'));
			libraryChanges.changed();
			await vi.advanceTimersByTimeAsync(2000);
			flushSync();
			expect(host.querySelectorAll('.faces li')).toHaveLength(1);

			mocks.faceGroup.mockRejectedValue(new ApiError(404, 'not_found', 'gone'));
			libraryChanges.changed();
			await vi.advanceTimersByTimeAsync(2000);
			flushSync();
			expect(words(host)).toContain('You already answered this group');
		} finally {
			vi.useRealTimers();
		}
	});
});

describe('a group longer than a page', () => {
	const refuseNext = async () => {
		named("No, this face isn't Wren Halloway")!.click();
		await settle();
		await settle();
	};
	const crops = () => host.querySelectorAll('.faces li').length;

	const heading = () => words(host.querySelector('.page-header h1'));
	const drawnIds = () => {
		host
			.querySelectorAll<HTMLButtonElement>(
				'button[aria-label="Open the file where this face was found"]'
			)
			.forEach((one) => one.click());
		return mocks.opened.mock.calls.splice(0).map(([asset]: unknown[]) => String(asset));
	};

	beforeEach(() => serve(62));

	it('closes up after a No, so the next page starts at the face after this one ends', async () => {
		await render();
		await refuseNext();
		expect(crops()).toBe(60);
		expect(drawnIds().at(-1)).toBe('asset-f60');
		expect(heading()).toBe('61 faces that could be Wren Halloway');

		named('Go to the last page')!.click();
		await settle();
		expect(drawnIds()).toEqual(['asset-f61']);
	});

	it('goes back to the first page once the last one is answered', async () => {
		await render();
		named('Go to the last page')!.click();
		await settle();
		await refuseNext();
		await refuseNext();
		expect(words(host)).not.toContain('Nothing left to review');
		expect(crops()).toBe(60);
		expect(words(lead())).toBe('Yes, all 60');
	});

	it('says nothing is left after the last No, and again when it is opened again', async () => {
		serve(2);
		await render();
		await refuseNext();
		await refuseNext();
		expect(words(host)).toContain('Nothing left to review');
		void unmount(drawn!);
		host.remove();
		await render();
		expect(words(host)).toContain('Nothing left to review');
	});

	it('keeps a face answered No off the page until a read that knows of it lands', async () => {
		serve(3);
		await render();
		mocks.faceGroup.mockRejectedValue(new Error('dropped'));
		await refuseNext();
		expect(crops()).toBe(2);
		expect(heading()).toBe('2 faces that could be Wren Halloway');

		/* A read asked for before the last No, and answered after it, holds that face. */
		const landing: ((answer: unknown) => void)[] = [];
		mocks.faceGroup.mockImplementation(
			() => new Promise((land: (answer: unknown) => void) => landing.push(land))
		);
		await refuseNext();
		await refuseNext();
		expect(landing).toHaveLength(1);
		landing[0](group(1, 1, 2));
		await settle();
		expect(words(host)).toContain('Nothing left to review');
	});

	it('draws nothing from a read a No has overtaken', async () => {
		vi.useFakeTimers();
		try {
			serve(3);
			await render();
			const fresh = mocks.faceGroup.getMockImplementation()!;
			const old = await fresh('pile-1', { offset: 0 });
			let late: (answer: unknown) => void = () => {};
			mocks.faceGroup.mockImplementationOnce(
				() => new Promise((land: (answer: unknown) => void) => (late = land))
			);
			libraryChanges.changed();
			await vi.advanceTimersByTimeAsync(2000);
			await refuseNext();
			late(old);
			await settle();
			expect(crops()).toBe(2);
			expect(heading()).toBe('2 faces that could be Wren Halloway');
		} finally {
			vi.useRealTimers();
		}
	});

	it('draws the page asked for last, whichever answers last', async () => {
		await render();
		const landing: Record<number, (answer: unknown) => void> = {};
		mocks.faceGroup.mockImplementation(
			(_id: string, page: { offset: number }) =>
				new Promise((land: (answer: unknown) => void) => (landing[page.offset] = land))
		);
		named('Go to the last page')!.click();
		await settle();
		named('Go to the first page')!.click();
		await settle();
		landing[0](group(60, 62));
		await settle();
		landing[60](group(2, 62, 60));
		await settle();
		expect(crops()).toBe(60);
	});
});
