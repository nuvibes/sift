/* A name typed in a face's picker stands for nobody yet: the naming carries it and the server
   makes the person with it, so one Undo takes back both. */
const TYPED = 'typed-name:';

/** The picker's choice for a name nobody has. */
export function typedPerson(name: string): { id: string; name: string } {
	return { id: `${TYPED}${name}`, name };
}

/** Who a picked choice names, for `nameFaces`. */
export function whoIs(choice: {
	id: string;
	name: string;
}): { personId: string } | { name: string } {
	return choice.id.startsWith(TYPED) ? { name: choice.name } : { personId: choice.id };
}
