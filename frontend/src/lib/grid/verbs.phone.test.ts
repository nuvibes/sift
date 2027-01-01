import { afterEach, describe, expect, it } from 'vitest';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { clipEditsOffered, fileVerbs } from './verbs';

const NOTHING = () => undefined;
const A_CLIP = { media_type: 'video', favorite: false, concealed: false };
const A_PHOTOGRAPH = { media_type: 'image', favorite: false, concealed: false };

const HANDLERS = new Proxy({}, { get: () => NOTHING }) as Parameters<
	typeof fileVerbs
>[0]['handlers'];
const SAVING = {
	label: (_type: string, count: number) => (count === 1 ? 'Save' : 'Save all'),
	icon: () => 'download' as const
};

function ids(subject: typeof A_CLIP): string[] {
	return fileVerbs(
		{
			isAdmin: true,
			canSave: true,
			showingHidden: false,
			count: 1,
			canMove: true,
			canCompress: true,
			subject,
			handlers: HANDLERS
		},
		SAVING
	).map((verb) => verb.id);
}

afterEach(() => {
	phoneWidth.yes = false;
});

describe('cutting a clip on a phone', () => {
	it('is offered on a desktop window, Trim and Create GIF both', () => {
		expect(clipEditsOffered()).toBe(true);
		expect(ids(A_CLIP)).toEqual(expect.arrayContaining(['edit', 'gif']));
	});

	it('is not offered at a phone width: the clip gets Compress instead of Trim, and no GIF', () => {
		phoneWidth.yes = true;
		expect(clipEditsOffered()).toBe(false);
		const offered = ids(A_CLIP);
		expect(offered).not.toContain('edit');
		expect(offered).not.toContain('gif');
		expect(offered).toContain('compress');
	});

	it("leaves a picture's Modify alone at a phone width", () => {
		phoneWidth.yes = true;
		expect(ids(A_PHOTOGRAPH)).toContain('edit');
	});
});
