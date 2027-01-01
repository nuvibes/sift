import type { PickChoice, PickPage } from '$lib/components/common/verbs';
import { people } from '$lib/people/people.svelte';
import { personRow } from '$lib/people/person-row';
import { typedPerson } from '$lib/people/typed-person';

export async function askPeople(typed: string): Promise<PickPage> {
	const asked = await people.choices(typed);
	return {
		choices: asked.items.map(personRow),
		more: Math.max(0, asked.total - asked.items.length)
	};
}

export function makePerson(named: string): Promise<PickChoice> {
	return Promise.resolve(typedPerson(named));
}
