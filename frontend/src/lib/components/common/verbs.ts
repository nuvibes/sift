import type { IconName } from '$lib/design/icons';
import type { FrequentKind } from '$lib/search/frequent.svelte';
import { byName } from '$lib/search/name-order';
import type { Choice } from '$lib/components/common/PickDialog.svelte';
import type { BulkWriteDone } from '$lib/library/bulk';
import { phoneWidth } from './phone-width.svelte';

export interface ChoicePicture {
	src: string;
	instead?: string | null;
	mark?: boolean;
}

export interface PickChoice extends Choice {
	picture?: ChoicePicture;
	depth?: number;
	within?: string;
	refused?: string;
	typed?: true;
	strength?: { band: string; said: string };
}

export function typedChoice(name: string): PickChoice {
	return { id: `typed:${name}`, name, typed: true };
}

export function askedOf(chosen: readonly PickChoice[]): { ids: string[]; typed?: PickChoice } {
	const typed = chosen.find((one) => one.typed);
	return {
		ids: chosen.filter((one) => !one.typed).map((one) => one.id),
		...(typed ? { typed } : {})
	};
}

export function settleTyped(
	typed: PickChoice | undefined,
	who: { id: string; name: string } | null | undefined
): void {
	if (!typed || !who) return;
	typed.id = who.id;
	typed.name = who.name;
	delete typed.typed;
}

export interface PickPage {
	choices: PickChoice[];
	more: number;
}

export type PickAsk = (typed: string) => Promise<PickPage>;

export interface VerbPick {
	kind: FrequentKind;
	plural: string;
	ask: PickAsk;
	pick: (ids: string[], choice: PickChoice) => Promise<PickLanded>;
	unpick?: (ids: string[], choice: PickChoice) => Promise<PickLanded>;
	already?: (ids: string[]) => Promise<Record<string, OnAlready>>;
	create?: (name: string) => Promise<PickChoice | null>;
	finished?: () => void;
}

export function lettingGo<Lists extends Record<string, VerbPick>>(
	lists: Lists,
	letGo: () => void
): Lists {
	const each = Object.entries(lists).map(([key, list]) => [key, { ...list, finished: letGo }]);
	return Object.fromEntries(each) as Lists;
}

export function lettingGoOn(worked: Promise<boolean>, letGo: () => void): void {
	void worked.then(
		(yes) => {
			if (yes) letGo();
		},
		() => {}
	);
}

export type OnAlready = 'all' | 'some' | 'none';

export type PickLanded = 'landed' | 'partly' | 'refused';

export function landedOf(done: BulkWriteDone | null, asked: number): PickLanded {
	if (done === null) return 'refused';
	if (done.skipped <= 0) return 'landed';
	return done.skipped >= asked ? 'refused' : 'partly';
}

export type VerbGroup = 'open' | 'file' | 'keep' | 'change' | 'enrich' | 'share';

export const VERB_GROUPS: readonly { group: VerbGroup; arranged: boolean }[] = [
	{ group: 'open', arranged: false },
	{ group: 'file', arranged: false },
	{ group: 'keep', arranged: false },
	{ group: 'change', arranged: false },
	{ group: 'enrich', arranged: true },
	{ group: 'share', arranged: false }
];

export interface Verb {
	id: string;
	group?: VerbGroup;
	label: string;
	icon: IconName;
	filled?: boolean;
	destructive?: boolean;
	disabled?: boolean;
	why?: string;
	stars?: boolean;
	rating?: number | null;
	flyout?: boolean;
	primary?: boolean;
	leads?: boolean;
	otherWayTo?: string;
	ways?: readonly Verb[];
	note?: string;
	singleOnly?: boolean;
	children?: readonly Verb[];
	alone?: boolean;
	pick?: VerbPick;
	run?: (ids: string[]) => void;
	rate?: (ids: string[], rating: number | null) => void;
}

export function flatVerbs(verbs: readonly Verb[]): Verb[] {
	return verbs.flatMap((verb) =>
		verb.children === undefined
			? [verb]
			: flatVerbs(
					verb.children.map((child) =>
						child.alone ? { ...child } : { ...child, label: `${verb.label} ${child.label}` }
					)
				)
	);
}

export function menuGroups(verbs: readonly Verb[]): Verb[][] {
	const benign = verbs.filter((verb) => !verb.destructive);
	const destroying = verbs.filter((verb) => verb.destructive);
	const groups: Verb[][] = [benign.filter((verb) => verb.group === undefined)];
	for (const { group, arranged } of VERB_GROUPS) {
		const rows = benign.filter((verb) => verb.group === group);
		groups.push(underTheirs(arranged ? rows : [...rows].sort(byLabel)));
	}
	groups.push(destroying);
	return groups.filter((rows) => rows.length > 0);
}

function underTheirs(rows: readonly Verb[]): Verb[] {
	const hosted = (verb: Verb): boolean => rows.some((one) => one.id === verb.otherWayTo);
	return rows
		.filter((verb) => !hosted(verb))
		.flatMap((verb) => [verb, ...rows.filter((one) => one.otherWayTo === verb.id)]);
}

function byLabel(one: Verb, other: Verb): number {
	return byName({ name: one.label }, { name: other.label });
}

export function barVerbs(verbs: readonly Verb[]): Verb[] {
	return flatVerbs(menuVerbs(verbs)).filter((verb) => !verb.singleOnly);
}

export function menuVerbs(verbs: readonly Verb[]): Verb[] {
	return menuGroups(verbs).flat();
}

export const PHONE_BAR_NAMED = 4;

export function barShape(
	verbs: readonly Verb[],
	most: number = phoneWidth.yes ? PHONE_BAR_NAMED : Number.POSITIVE_INFINITY,
	joined: boolean = !phoneWidth.yes
): { named: Verb[]; rest: Verb[]; door: Verb | null } {
	const rows = overASet(menuVerbs(verbs));
	const stays = (verb: Verb): boolean => verb.primary === true || verb.destructive === true;
	const kept = keepTheMost(rows.filter(stays), most);
	const door = (joined && kept.find((verb) => verb.leads === true)) || null;
	const waysTo = (verb: Verb): Verb[] =>
		joined ? rows.filter((one) => one.otherWayTo === verb.id && !kept.includes(one)) : [];
	const named = kept.filter((verb) => verb !== door);
	const behind = named.flatMap(waysTo);
	return {
		named: named.map((verb) => {
			const ways = waysTo(verb);
			return ways.length > 0 ? { ...verb, ways } : verb;
		}),
		rest: rows.filter((verb) => !kept.includes(verb) && !behind.includes(verb)),
		door
	};
}

function keepTheMost(named: readonly Verb[], most: number): Verb[] {
	if (named.length <= most) return [...named];
	const destroying = named.filter((verb) => verb.destructive === true).slice(0, most);
	let room = most - destroying.length;
	return named.filter((verb) => {
		if (verb.destructive === true) return destroying.includes(verb);
		if (room <= 0) return false;
		room -= 1;
		return true;
	});
}

function overASet(verbs: readonly Verb[]): Verb[] {
	return verbs
		.filter((verb) => !verb.singleOnly)
		.map((verb) =>
			verb.children === undefined ? verb : { ...verb, children: overASet(verb.children) }
		)
		.filter((verb) => verb.children === undefined || verb.children.length > 0);
}

export function addToVerb(children: readonly Verb[]): Verb {
	return {
		id: 'add',
		label: 'Add to',
		icon: 'add',
		group: 'file',
		primary: true,
		leads: true,
		children
	};
}

export function favoriteVerb(
	already: boolean,
	run: (ids: string[]) => void,
	insideAddTo: boolean
): Verb {
	return {
		id: 'favorite',
		label: already ? 'Remove from favorites' : insideAddTo ? 'Favorites' : 'Add to favorites',
		icon: 'favorite',
		group: 'file',
		alone: true,
		primary: true,
		run
	};
}

export function pinVerb(already: boolean, run: (ids: string[], pinned: boolean) => void): Verb {
	return {
		id: 'pin',
		label: already ? 'Unpin' : 'Pin',
		icon: already ? 'keep_off' : 'keep',
		group: 'file',
		alone: true,
		run: (ids) => run(ids, !already)
	};
}

export function ratingVerb(
	rating: number | null,
	rate: ((ids: string[], rating: number | null) => void) | undefined
): Verb {
	return {
		id: 'rate',
		label: 'Rating',
		icon: 'star',
		group: 'file',
		stars: true,
		flyout: true,
		rating,
		...(rate ? { rate } : {})
	};
}
