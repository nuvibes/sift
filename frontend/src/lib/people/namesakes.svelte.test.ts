/* "Create a Person" from facial fingerprints whose name somebody here has: the question is asked,
 * nothing is sent until it is answered, and the answer is what is sent. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError, api } from '$lib/api/client';
import NamesakeDialog from '$lib/components/faces/NamesakeDialog.svelte';
import { NamesakeQuestion } from './namesakes.svelte';
import { noServerAt } from '../../test-setup';

noServerAt('/api/creator-art');

const post = vi.spyOn(api, 'post');
const PRESS = '/faces/fingerprints/e1/person';

let question: NamesakeQuestion;
let drawn: Record<string, unknown>;

function person(id: string, name: string, files = 0) {
	return { id, name, files };
}

function taken(...people: ReturnType<typeof person>[]): ApiError {
	return new ApiError(409, 'taken', 'taken', undefined, false, false, { detail: 'taken', people });
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

const dialog = () => document.querySelector<HTMLElement>('[role="alertdialog"]');
const heading = () => dialog()?.querySelector('.title')?.textContent?.trim();
const sentence = () => dialog()?.querySelector('.consequence')?.textContent?.trim();

function button(words: string): HTMLButtonElement {
	const found = [...(dialog()?.querySelectorAll('button') ?? [])].find(
		(one) => one.textContent?.trim() === words
	);
	if (!found) throw new Error(`no ${words} in the question`);
	return found;
}

beforeEach(() => {
	post.mockReset();
	question = new NamesakeQuestion();
	drawn = mount(NamesakeDialog, { target: document.body, props: { question } });
});

afterEach(() => {
	unmount(drawn);
	document.body.innerHTML = '';
});

it('creates without a question where nobody has the name', async () => {
	post.mockResolvedValue({ person_id: 'p9' });

	expect(await question.create('e1', 'Wren Halloway')).toEqual({
		id: 'p9',
		name: 'Wren Halloway',
		joined: false
	});
	expect(post.mock.calls).toEqual([[PRESS]]);
	expect(dialog()).toBeNull();
});

it('asks about the person who has it, and adds the faces to them', async () => {
	post.mockRejectedValueOnce(taken(person('p1', 'Wren Halloway')));
	const answer = question.create('e1', 'wren halloway');
	await settle();

	expect(heading()).toBe(
		'Add these faces to Wren Halloway, or create another Person with the same name?'
	);
	expect(sentence()).toBe(
		'Two People can have the same name, so check that these faces are the same Person.'
	);
	expect(post).toHaveBeenCalledTimes(1);

	post.mockResolvedValueOnce({ person_id: 'p1' });
	button('Add to Wren Halloway').click();

	expect(await answer).toEqual({ id: 'p1', name: 'Wren Halloway', joined: true });
	expect(post).toHaveBeenLastCalledWith(PRESS, { body: { join: 'p1' } });
});

it('creates another person of the name when told to', async () => {
	post.mockRejectedValueOnce(taken(person('p1', 'Wren Halloway')));
	const answer = question.create('e1', 'Wren Halloway');
	await settle();

	post.mockResolvedValueOnce({ person_id: 'p9' });
	button('Create another person').click();

	expect(await answer).toEqual({ id: 'p9', name: 'Wren Halloway', joined: false });
	expect(post).toHaveBeenLastCalledWith(PRESS, { body: { another: true } });
});

it('sends nothing more when it is canceled', async () => {
	post.mockRejectedValueOnce(taken(person('p1', 'Wren Halloway')));
	const answer = question.create('e1', 'Wren Halloway');
	await settle();

	button('Cancel').click();

	expect(await answer).toBeNull();
	expect(post).toHaveBeenCalledTimes(1);
});

it('says the alias somebody was found by', async () => {
	post.mockRejectedValueOnce(taken(person('p1', 'Neve Arbor')));
	void question.create('e1', 'Wren Halloway');
	await settle();

	expect(heading()).toBe('Add these faces to Neve Arbor, or create a Person called Wren Halloway?');
	expect(sentence()).toBe('Neve Arbor is also known as Wren Halloway.');
});

it('lists everybody of the name, and adds to nobody until one is chosen', async () => {
	post.mockRejectedValueOnce(
		taken(person('p1', 'Wren Halloway', 1), person('p2', 'Wren Halloway', 1204))
	);
	const answer = question.create('e1', 'Wren Halloway');
	await settle();

	const rows = [...document.querySelectorAll<HTMLElement>('[role="radio"]')];
	expect(rows.map((one) => one.querySelector('.note')?.textContent)).toEqual([
		'1 file',
		'1,204 files'
	]);
	expect(button('Add to Wren Halloway').disabled).toBe(true);

	rows[1].click();
	await settle();
	post.mockResolvedValueOnce({ person_id: 'p2' });
	button('Add to Wren Halloway').click();

	expect((await answer)?.id).toBe('p2');
	expect(post).toHaveBeenLastCalledWith(PRESS, { body: { join: 'p2' } });
});

it('hands on every other refusal, and one that comes after the answer', async () => {
	const off = new ApiError(409, 'off', 'Face recognition is turned off.');
	post.mockRejectedValueOnce(off);
	await expect(question.create('e1', 'Wren Halloway')).rejects.toBe(off);
	expect(dialog()).toBeNull();

	const gone = new ApiError(404, 'gone');
	post.mockRejectedValueOnce(taken(person('p1', 'Wren Halloway'))).mockRejectedValueOnce(gone);
	const answer = question.create('e1', 'Wren Halloway');
	await settle();
	button('Add to Wren Halloway').click();
	await expect(answer).rejects.toBe(gone);
});
