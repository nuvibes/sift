import { holdsSomething, usernamesBy, type Username } from '$lib/people/usernames.svelte';

interface UsernamesHere {
	held: Map<string, Username[]>;
	bare: Map<string, Username[]>;
	loose: Username[];
}

export function usernamesHere(all: readonly Username[]): UsernamesHere {
	const bare = new Map<string, Username[]>();
	const loose: Username[] = [];
	for (const one of all) {
		if (!one.username.trim()) continue;
		if (!one.person_id) {
			if (holdsSomething(one)) loose.push(one);
			continue;
		}
		if (holdsSomething(one)) continue;
		bare.set(one.person_id, [...(bare.get(one.person_id) ?? []), one]);
	}
	return { held: usernamesBy(all, 'person_id'), bare, loose };
}

export function bareLine(one: Username): string {
	return `@${one.username.trim()}, no files here`;
}
