/* Why a person's faces are asked about: one short sentence, each reason with its count. Only the
 * first reason names the person, so a card with all four keeps to its two lines. */
import type { components } from '$lib/api/schema';

type Asked = components['schemas']['AskedCount'];

const REASONS: Record<Asked['by'], (one: boolean, name: string, first: boolean) => string> = {
	match: (one, name) => `${one ? 'looks' : 'look'} like ${name}`,
	group: (one, name, first) =>
		`${one ? 'is' : 'are'} from ${first ? `a group named ${name}` : 'a named group'}`,
	undone: () => 'had a match undone',
	unsure: () => 'had a name Sift is no longer sure of',
	box: (one, name, first) =>
		`${one ? 'is in a file' : 'are in files'} a stash-box filed${first ? ` as ${name}` : ''}`
};

/** "12 look like Wren and 3 had a match undone.", or nothing where no reason came or the
 * likeness is the only one: the card's heading already asks that. */
export function whyAsked(name: string, asked: readonly Asked[] | undefined): string {
	if (asked?.length === 1 && asked[0].by === 'match') return '';
	const said = (asked ?? []).map(
		({ by, faces }, at) => `${faces.toLocaleString()} ${REASONS[by](faces === 1, name, at === 0)}`
	);
	if (said.length === 0) return '';
	const last = said.pop();
	return said.length === 0 ? `${last}.` : `${said.join(', ')} and ${last}.`;
}
