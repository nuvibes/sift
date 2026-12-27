/* Why a person's faces are asked about: one short sentence, each reason with its count. */
import type { components } from '$lib/api/schema';

type Asked = components['schemas']['AskedCount'];

const REASONS: Record<Asked['by'], (one: boolean, name: string) => string> = {
	match: (one, name) => `${one ? 'looks' : 'look'} like ${name}`,
	group: (one, name) => `${one ? 'is' : 'are'} from a group named ${name}`,
	undone: () => 'had a match undone',
	box: (one, name) => `${one ? 'is in a file' : 'are in files'} a stash-box filed as ${name}`
};

/** "12 look like Wren and 3 had a match undone.", or nothing where no reason came. */
export function whyAsked(name: string, asked: readonly Asked[] | undefined): string {
	const said = (asked ?? []).map(
		({ by, faces }) => `${faces.toLocaleString()} ${REASONS[by](faces === 1, name)}`
	);
	if (said.length === 0) return '';
	const last = said.pop();
	return said.length === 0 ? `${last}.` : `${said.join(', ')} and ${last}.`;
}
