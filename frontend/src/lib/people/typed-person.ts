/* A name typed in a people picker stands for nobody yet: the press it is picked for carries it
   and the server makes the person with it, so one Undo takes back both. */
const TYPED = 'typed-name:';

/** The picker's choice for a name nobody has. */
export function typedPerson(name: string): { id: string; name: string } {
	return { id: `${TYPED}${name}`, name };
}

/** Who a picked choice names, for the call that carries it. */
export function whoIs(choice: {
	id: string;
	name: string;
}): { personId: string } | { name: string } {
	return choice.id.startsWith(TYPED) ? { name: choice.name } : { personId: choice.id };
}

/** Who a picked choice is, for `usernames.attach`. */
export function joinedTo(choice: {
	id: string;
	name: string;
}): { personId: string } | { newPersonName: string } {
	const who = whoIs(choice);
	return 'name' in who ? { newPersonName: who.name } : who;
}
