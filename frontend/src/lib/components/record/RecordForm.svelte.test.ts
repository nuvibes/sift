import { readFileSync } from 'node:fs';

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { words as wordsOn } from '$lib/design/testing.svelte';
import codepoints from '$lib/generated/icon-codepoints.json';
import type { FieldDescription } from '$lib/entity/records.svelte';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	all: [] as FieldDescription[],
	get: vi.fn(),
	post: vi.fn(),
	put: vi.fn(),
	del: vi.fn()
}));

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	class Standing extends real.Fields {
		override of(): FieldDescription[] {
			return mocks.all;
		}
	}
	return { ...real, fields: new Standing() };
});

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, put: mocks.put, del: mocks.del }
}));

import { appearance } from '$lib/theme/appearance.svelte';
import RecordForm from './RecordForm.svelte';
import { ApiError } from '$lib/api/client';
import { SaveRefused, saveProblem } from '$lib/entity/records.svelte';

function field(over: Partial<FieldDescription> = {}): FieldDescription {
	return {
		key: 'aliases',
		subject: 'person',
		label: 'Aliases',
		kind: 'names',
		shown: 'record',
		group: 'record',
		editable: true,
		links_to: null,
		help: null,
		imported: false,
		suggests: null,
		entry: 'another name',
		ordered: false,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

beforeEach(() => {
	vi.clearAllMocks();
	mocks.get.mockResolvedValue({ items: [], total: 0 });
	mocks.all = [];
});

interface Drawn {
	saved: ReturnType<typeof vi.fn>;
	cancelled: ReturnType<typeof vi.fn>;
	props: Record<string, unknown>;
}

function draw(values: Record<string, unknown>, onsave?: (draft: unknown) => Promise<void>): Drawn {
	const saved = vi.fn(onsave ?? (async () => {}));
	const cancelled = vi.fn();
	host = document.createElement('div');
	document.body.append(host);
	const props = $state({
		subject: 'person' as const,
		values,
		onsave: saved,
		oncancel: cancelled,
		label: 'Edit Jane'
	});
	drawn = mount(RecordForm, { target: host, props }) as Record<string, unknown>;
	flushSync();
	return { saved, cancelled, props };
}

function adder(): HTMLInputElement {
	return host.querySelector('.adding input') as HTMLInputElement;
}

function entries(): HTMLInputElement[] {
	return [...host.querySelectorAll('.entries input')] as HTMLInputElement[];
}

function type(box: HTMLInputElement, text: string) {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function press(label: string) {
	const button = [...host.querySelectorAll('button')].find((one) => wordsOn(one) === label);
	if (!button) throw new Error(`no button labelled ${label}`);
	button.click();
	flushSync();
}

it('wears the save glyph on Save, and none on Cancel', () => {
	mocks.all = [field()];
	draw({});
	const named = (label: string) =>
		[...host.querySelectorAll('button')].find((one) => wordsOn(one) === label);

	expect(named('Save')?.querySelector(':scope > .icon')?.textContent).toBe(
		String.fromCodePoint(parseInt(codepoints.save, 16))
	);
	expect(named('Cancel')?.querySelector(':scope > .icon')).toBeNull();
});

it('does not write anything until Save', async () => {
	mocks.all = [field()];
	const { saved } = draw({ aliases: ['Janet'] });

	type(adder(), 'Jan');
	press('Add');

	expect(host.querySelectorAll('.entries li')).toHaveLength(2);
	expect(saved, 'adding a name wrote it to the page').not.toHaveBeenCalled();
});

it('keeps what is being typed when the page behind it re-fetches', async () => {
	mocks.all = [field()];
	const { props } = draw({ aliases: ['Janet'] });

	type(adder(), 'half typ');
	props.values = { aliases: ['Janet', 'Somebody Else'] };
	await tick();
	flushSync();

	expect(adder().value, 'a re-fetch threw away what was being typed').toBe('half typ');
	expect(entries().map((one) => one.value)).toEqual(['Janet']);
});

it('adds on Enter without saving the record', async () => {
	mocks.all = [field()];
	const { saved } = draw({ aliases: [] });

	const box = adder();
	type(box, 'Jan');
	const key = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
	box.dispatchEvent(key);
	flushSync();

	expect(entries().map((one) => one.value)).toEqual(['Jan']);
	expect(key.defaultPrevented, 'Enter submitted the whole form').toBe(true);
	expect(saved).not.toHaveBeenCalled();
});

it("says in the adder's empty box what one entry of THIS list is, from the field itself", () => {
	mocks.all = [field({ key: 'tattoos', label: 'Tattoos', entry: 'a tattoo' })];
	draw({ tattoos: [] });
	expect(adder().placeholder).toBe('a tattoo');
});

it('will not add the same name twice however it was capitalised', () => {
	mocks.all = [field()];
	draw({ aliases: ['Janet'] });

	type(adder(), '  janet  ');
	press('Add');

	expect(entries().map((one) => one.value)).toEqual(['Janet']);
	expect(adder().value).toBe('');
});

it('will not add an empty name', () => {
	mocks.all = [field()];
	draw({ aliases: [] });

	type(adder(), '   ');
	press('Add');

	expect(entries()).toHaveLength(0);
});

it('corrects an entry in place rather than making somebody retype it', () => {
	mocks.all = [field()];
	draw({ aliases: ['Jane', 'Other'] });

	type(entries()[0], 'Janet');

	expect(entries().map((one) => one.value)).toEqual(['Janet', 'Other']);
});

it('removes the entry that was pressed and not the first one', () => {
	mocks.all = [field()];
	draw({ aliases: ['Jane', 'Janet', 'Other'] });

	const remove = [...host.querySelectorAll('button')].filter((one) =>
		one.getAttribute('aria-label')?.startsWith('Remove')
	);
	remove[1].click();
	flushSync();

	expect(entries().map((one) => one.value)).toEqual(['Jane', 'Other']);
});

it('drops the boxes somebody emptied and trims the rest on the way out', async () => {
	mocks.all = [field()];
	const { saved } = draw({ aliases: ['Jane', 'Other'] });

	type(entries()[0], '  Janet  ');
	type(entries()[1], '');
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await tick();
	await tick();

	expect(saved).toHaveBeenCalledWith(expect.objectContaining({ aliases: ['Janet'] }));
});

it('leaves the form up with what was typed still in it when the save is refused', async () => {
	mocks.all = [field()];
	draw({ aliases: ['Jane'] }, async () => {
		throw new Error('no');
	});

	type(adder(), 'Janet');
	press('Add');
	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await tick();
	await tick();
	flushSync();

	expect(host.textContent).toContain("Sift couldn't save your changes.");
	expect(entries().map((one) => one.value)).toEqual(['Jane', 'Janet']);
});

it("says a route's refusal in its own words, whichever page saved, and brings it into view", async () => {
	mocks.all = [field()];
	const shown = vi.fn();
	const was = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = shown;
	try {
		draw({ aliases: ['Jane'] }, async () => {
			throw new ApiError(
				422,
				"Some of those details aren't valid.",
				'Choose a Site from another branch.'
			);
		});
		(host.querySelector('form') as HTMLFormElement).requestSubmit();
		for (let turn = 0; turn < 4; turn++) await tick();
		flushSync();

		expect(host.textContent).toContain('Choose a Site from another branch.');
		expect(host.textContent).not.toContain("Sift couldn't save your changes.");
		expect(shown).toHaveBeenCalled();
	} finally {
		Element.prototype.scrollIntoView = was;
	}
});

it('says a refusal under the field the route names, and at the foot when it names none', async () => {
	mocks.all = [
		field({ key: 'details', label: 'Details', kind: 'paragraph' }),
		field({ key: 'parent', label: 'Part of', kind: 'text', suggests: 'site' })
	];
	const said = 'A Site cannot be part of itself.';
	const refuse = async (named?: string) => {
		draw({ details: '', parent: '' }, async () => {
			throw new ApiError(422, "Some of those details aren't valid.", said, named);
		});
		(host.querySelector('form') as HTMLFormElement).requestSubmit();
		for (let turn = 0; turn < 4; turn++) await tick();
		flushSync();
	};
	const was = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = vi.fn();
	try {
		await refuse('parent');
		const fields = [...host.querySelectorAll('.fields > .field')];
		expect(fields[1].textContent).toContain(said);
		expect(fields[0].textContent).not.toContain(said);
		expect(host.querySelector('.fields + div')?.textContent ?? '').not.toContain(said);

		unmount(drawn!);
		drawn = null;
		host.remove();
		await refuse(undefined);
		expect(host.querySelector('.fields')?.textContent).not.toContain(said);
		expect(host.textContent).toContain(said);
	} finally {
		Element.prototype.scrollIntoView = was;
	}
});

it('keeps the flat sentence for a failure that is not a refusal in words', () => {
	const flat = "Sift couldn't save your changes.";
	expect(
		saveProblem(new ApiError(500, 'Something went wrong. Try again in a moment.', 'Traceback'))
	).toBe(flat);
	expect(saveProblem(new ApiError(422, "Some of those details aren't valid."))).toBe(flat);
	expect(saveProblem(new Error('no'))).toBe(flat);
});

it("puts a page's own sentence and a route's refusal in words in front of the reader", () => {
	expect(saveProblem(new SaveRefused('Enter a name for the tag.'))).toBe(
		'Enter a name for the tag.'
	);
	expect(saveProblem(new ApiError(422, 'x', 'Choose a tag from another branch.'))).toBe(
		'Choose a tag from another branch.'
	);
	const pace = 'Too many requests. Try again in a moment.';
	expect(saveProblem(new ApiError(429, pace, pace, undefined, false, true))).toBe(pace);
	expect(saveProblem(new Error('no'), "Sift couldn't save the tag.")).toBe(
		"Sift couldn't save the tag."
	);
});

it('throws the whole draft away on Cancel', () => {
	mocks.all = [field()];
	const { cancelled, saved } = draw({ aliases: ['Jane'] });

	type(adder(), 'Janet');
	press('Add');
	press('Cancel');

	expect(cancelled).toHaveBeenCalled();
	expect(saved).not.toHaveBeenCalled();
});

it('shows a field the server will not take an edit for, and does not offer a box for it', () => {
	mocks.all = [
		field({ key: 'size', label: 'Size', kind: 'bytes', editable: false }),
		field({ key: 'name', label: 'Name', kind: 'text', editable: true })
	];
	draw({ size: 1500, name: 'Jane' });

	expect(host.querySelector('.fixed')?.textContent).toContain('1.5 kB');
	expect(host.querySelectorAll('input')).toHaveLength(1);
});

it('takes a tag into the draft rather than writing it to the library', async () => {
	mocks.all = [field({ key: 'tags', label: 'Tags', kind: 'tags' })];
	const { saved } = draw({ tags: [{ id: 't1', name: 'runway' }] });
	await tick();
	flushSync();

	expect(host.textContent).toContain('runway');
	expect(mocks.post, 'attaching a tag wrote it before Save').not.toHaveBeenCalled();
	expect(saved).not.toHaveBeenCalled();
});

it('edits several lines in a box that takes several lines', () => {
	mocks.all = [field({ key: 'details', label: 'Details', kind: 'paragraph' })];
	draw({ details: 'a note' });

	const box = host.querySelector('textarea') as HTMLTextAreaElement;
	expect(box).not.toBeNull();
	expect(box.value).toBe('a note');
});

function heightField() {
	return field({ key: 'height_cm', label: 'Height', kind: 'length' });
}

function part(named: string): HTMLInputElement {
	return host.querySelector(`input[aria-label="Height, ${named}"]`) as HTMLInputElement;
}

function typeAndLeave(box: HTMLInputElement, text: string) {
	type(box, text);
	box.dispatchEvent(new Event('blur', { bubbles: true }));
	flushSync();
}

afterEach(() => {
	appearance.units = 'metric';
});

it('types a height in centimetres for an account reading metric', () => {
	appearance.units = 'metric';
	mocks.all = [heightField()];
	draw({ height_cm: 175 });

	const boxes = [...host.querySelectorAll('input')] as HTMLInputElement[];
	expect(boxes).toHaveLength(1);
	expect(boxes[0].value).toBe('175');
});

it('types a height in feet and inches for an account reading imperial, and saves centimetres', async () => {
	appearance.units = 'imperial';
	mocks.all = [heightField()];
	const { saved } = draw({ height_cm: 175 });

	expect(part('feet').value).toBe('5');
	expect(part('inches').value).toBe('9');

	typeAndLeave(part('feet'), '6');

	expect(part('feet').value).toBe('6');
	expect(part('inches').value).toBe('9');

	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await tick();
	await tick();
	expect(saved).toHaveBeenCalledWith(expect.objectContaining({ height_cm: 206 }));
});

it('draws a height nobody has filled in as an empty measurement', async () => {
	appearance.units = 'imperial';
	mocks.all = [heightField()];
	const { saved } = draw({ height_cm: null });

	expect(part('feet').value).toBe('0');
	expect(part('inches').value).toBe('0');

	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await tick();
	await tick();
	expect(saved).toHaveBeenCalledWith(expect.objectContaining({ height_cm: null }));
});

it('saves a height zeroed away as nothing, rather than as a person of no height', async () => {
	appearance.units = 'imperial';
	mocks.all = [heightField()];
	const { saved } = draw({ height_cm: 175 });

	typeAndLeave(part('feet'), '0');
	typeAndLeave(part('inches'), '0');

	(host.querySelector('form') as HTMLFormElement).requestSubmit();
	await tick();
	await tick();
	expect(saved).toHaveBeenCalledWith(expect.objectContaining({ height_cm: '' }));
});

it('names the form for anybody who cannot see whose record it is', () => {
	mocks.all = [field()];
	draw({ aliases: [] });

	expect(host.querySelector('form')?.getAttribute('aria-label')).toBe('Edit Jane');
});

it('closes with Cancel and then Save, at the right-hand edge', () => {
	mocks.all = [field()];
	draw({ aliases: [] });

	const close = host.querySelector('.close') as HTMLElement;
	const words = [...close.querySelectorAll('button')].map((one) =>
		one.querySelector('.label')?.textContent?.trim()
	);
	expect(words).toEqual(['Cancel', 'Save']);
	expect(close.querySelector('button[type="submit"]')).toBe(close.querySelectorAll('button')[1]);

	const source = readFileSync('src/lib/components/record/RecordForm.svelte', 'utf8');
	const rule = source.slice(source.indexOf('\t.close {'));
	expect(rule.slice(0, rule.indexOf('}'))).toContain('justify-content: flex-end');
});
