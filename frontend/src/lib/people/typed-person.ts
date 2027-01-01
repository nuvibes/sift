const TYPED = 'typed-name:';

export function typedPerson(name: string): { id: string; name: string } {
	return { id: `${TYPED}${name}`, name };
}

export function whoIs(choice: {
	id: string;
	name: string;
}): { personId: string } | { name: string } {
	return choice.id.startsWith(TYPED) ? { name: choice.name } : { personId: choice.id };
}

export function joinedTo(choice: {
	id: string;
	name: string;
}): { personId: string } | { newPersonName: string } {
	const who = whoIs(choice);
	return 'name' in who ? { newPersonName: who.name } : who;
}
