/*
 * Open in Theater, beside Play: offered over a pick wherever Play is, at a width the Theater draws,
 * and saying before the press how many pictures it leaves out.
 */
import { afterEach, describe, expect, it } from 'vitest';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { fileVerbs, picturesLeftOut, theaterOffered } from './verbs';

const NOTHING = () => undefined;
const HANDLERS = new Proxy({}, { get: () => NOTHING }) as Parameters<
	typeof fileVerbs
>[0]['handlers'];
const SAVING = {
	label: (_type: string, count: number) => (count === 1 ? 'Save' : 'Save all'),
	icon: () => 'download' as const
};

function theater(count: number, pictures = 0, subject = false) {
	return fileVerbs(
		{
			isAdmin: false,
			canSave: true,
			showingHidden: false,
			count,
			pictures,
			subject: subject ? { media_type: 'video', favorite: false, concealed: false } : null,
			handlers: HANDLERS
		},
		SAVING
	).find((verb) => verb.id === 'theater');
}

afterEach(() => {
	phoneWidth.yes = false;
});

describe('Open in Theater', () => {
	it('is offered over a pick, to a guest as to an admin, in the open group beside Play', () => {
		const verb = theater(12);
		expect(verb?.label).toBe('Open in Theater');
		expect(verb?.group).toBe('open');
		expect(verb?.note, 'a note with no picture left out').toBeUndefined();
	});

	it('counts the pictures it leaves out, in one sentence, only when some are', () => {
		expect(theater(12, 3)?.note).toBe(
			'3 pictures are left out, because Theater plays videos and GIFs only'
		);
		expect(picturesLeftOut(1)).toBe(
			'1 picture is left out, because Theater plays videos and GIFs only'
		);
		expect(picturesLeftOut(0)).toBeUndefined();
	});

	it('is absent where every pick is a picture, never greyed', () => {
		expect(theater(4, 4)).toBeUndefined();
	});

	it('is absent on a phone, where the Theater is not drawn', () => {
		phoneWidth.yes = true;
		expect(theaterOffered()).toBe(false);
		expect(theater(12)).toBeUndefined();
	});

	it('is offered on the one video a menu was opened on, where Play is not', () => {
		expect(theater(1, 0, true)?.label).toBe('Open in Theater');
		expect(theater(1, 1, true), 'the one file is a picture').toBeUndefined();
	});
});
