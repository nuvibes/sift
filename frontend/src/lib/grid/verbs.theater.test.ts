/*
 * Open in Theater, beside Play: offered over a pick wherever Play is, at a width the Theater draws,
 * whatever the picks are.
 */
import { afterEach, describe, expect, it } from 'vitest';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { fileVerbs, theaterOffered } from './verbs';

const NOTHING = () => undefined;
const HANDLERS = new Proxy({}, { get: () => NOTHING }) as Parameters<
	typeof fileVerbs
>[0]['handlers'];
const SAVING = {
	label: (_type: string, count: number) => (count === 1 ? 'Save' : 'Save all'),
	icon: () => 'download' as const
};

function theater(count: number, subject: string | null = null) {
	return fileVerbs(
		{
			isAdmin: false,
			canSave: true,
			showingHidden: false,
			count,
			subject: subject ? { media_type: subject, favorite: false, concealed: false } : null,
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
		expect(verb?.note, 'a second line, with nothing to say').toBeUndefined();
	});

	it('is absent on a phone, where the Theater is not drawn', () => {
		phoneWidth.yes = true;
		expect(theaterOffered()).toBe(false);
		expect(theater(12)).toBeUndefined();
	});

	it('is offered on the one file a menu was opened on, a picture included, where Play is not', () => {
		expect(theater(1, 'video')?.label).toBe('Open in Theater');
		expect(theater(1, 'image')?.label).toBe('Open in Theater');
	});
});
