/* The people picker's two questions ("who is on this page of people?" */

import type { PickChoice, PickPage } from '$lib/components/common/verbs';
import { people } from '$lib/people/people.svelte';
import { personRow } from '$lib/people/person-row';
import { typedPerson } from '$lib/people/typed-person';

/** One page of people for the picker, from the server and drawn by their faces. */
export async function askPeople(typed: string): Promise<PickPage> {
	const asked = await people.choices(typed);
	return {
		choices: asked.items.map(personRow),
		more: Math.max(0, asked.total - asked.items.length)
	};
}

/* Somebody the library has never heard of, picked by the name typed: the join carries it, so
 * nobody is made by a call of their own (`typed-person`). */
export function makePerson(named: string): Promise<PickChoice> {
	return Promise.resolve(typedPerson(named));
}
