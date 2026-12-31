import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { allNamed, place, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { setFolderVault, type StillHidden } from '$lib/library/hiding';

/* Sharing, from the client's side. Nothing here decides anything. */

/** Everything a grant can be attached to: the server's list, taken from the server. */
export type ShareableType = components['schemas']['ObjectType'];

/** Share, or restrict. Likewise the server's, and likewise closed. */
export type Effect = components['schemas']['Effect'];

export type Grant = components['schemas']['GrantResponse'];

/** Who a thing is shared with once a press is made, and the task a large one is finished by. */
export type GrantsNow = components['schemas']['GrantsNow'];

export type ShareableUser = components['schemas']['ShareableUserResponse'];

/** What the panel is open on: one thing, named the way the server names it. */
export interface ShareTarget {
	type: ShareableType;
	id: string | null;
	/** What to call it on screen. The panel says what it is acting on; ids are not names. */
	label: string;
}

/** The three words, and the fourth answer that only exists when the panel holds several things. */
export type Standing = 'shared' | 'restricted' | 'private';
export type Reading = Standing | 'mixed';

/** What each kind of thing is called, so a panel open on several can name them. */
/* Exported so the hidden panel can say "this file" and "this tag" in its own sentences, the same
   words the sharing panel uses. */
export const NOUNS: Record<ShareableType, readonly [string, string]> = {
	global: ['everything', 'everything'],
	root: ['folder', 'folders'],
	folder: ['folder', 'folders'],
	item: ['file', 'files'],
	tag: ['tag', 'tags'],
	person: ['person', 'people'],
	collection: ['Collection', 'Collections'],
	site: ['Site', 'Sites'],
	photo_set: ['Photo Set', 'Photo Sets'],
	song: ['song', 'songs']
};

/** What the panel says it is acting on. One thing is called by its name, because that is the only
 * way to be sure it is the thing you meant. */
export function subjectOf(targets: ShareTarget[]): string {
	if (targets.length === 1) return targets[0].label;
	const [one, many] = NOUNS[targets[0]?.type ?? 'item'];
	return `${counted(targets.length)} ${targets.length === 1 ? one : many}`;
}

/** Who a change was made for, as a toast names them: the lists that hold them in Settings. */
interface SharedWith {
	guests: readonly { id: string; username: string }[];
	groups: readonly { id: string; name: string }[];
}

/** The most names the press after the first one opens onto in a toast. */
const MOST_NAMED = 20;

/** What Apply says: the thing by its link, each group and guest the change was made for, and where a
 * large change is followed. */
export function sharingSaid(targets: ShareTarget[], who: SharedWith, task = false): ToastPiece[] {
	return [
		{ text: 'Sharing of ' },
		...(targets.length === 1 ? [pieceFor(targets[0])] : [{ text: subjectOf(targets) }]),
		{ text: ' changed for ' },
		...allNamed(
			[
				...who.groups.map((one) => ({
					...thing('guest_group', one.id, one.name),
					href: '/settings/users#users.groups'
				})),
				...who.guests.map((one) => ({
					...thing('login', one.id, one.username),
					href: '/settings/users#users.guests'
				}))
			],
			MOST_NAMED
		),
		...(task
			? [
					{ text: '. ' },
					place('Activity', '/settings/tasks?show=now'),
					{ text: ' shows the task.' }
				]
			: [])
	];
}

/** One target as a link, where its kind has a page; a library folder's id is not a folder's. */
function pieceFor(target: ShareTarget): ToastPiece {
	if (target.id === null || target.type === 'root' || target.type === 'global')
		return { text: target.label };
	return thing(target.type === 'item' ? 'asset' : target.type, target.id, target.label);
}

export async function fetchUsers(): Promise<ShareableUser[]> {
	return api.get<ShareableUser[]>('/sharing/users');
}

/** One line under a guest: something that reaches the thing for them, and whether it decides. */
export interface SharingReason {
	effect: Effect;
	verb: string;
	lead: string;
	name: string | null;
	type: ShareableType;
	id: string | null;
	/** Set on the thing itself. */
	here: boolean;
	decides: boolean;
	/** What outranks it, where it does not decide. */
	why: string;
}

/** One grant that reaches a thing, and what it was actually made on. */
type Carried = components['schemas']['CarriedResponse'];
export type GrantSource = Omit<components['schemas']['GrantSourceResponse'], 'carried'> & {
	carried?: Carried | null;
};

/** What each kind of source is called in a sentence, so a line reads as English. */
const SOURCE_NOUNS: Record<ShareableType, string> = {
	global: 'the rule for everything in Sift',
	root: 'the library folder',
	folder: 'the folder',
	item: 'the file',
	tag: 'the tag',
	person: 'the person',
	collection: 'the Collection',
	site: 'the Site',
	photo_set: 'the Photo Set',
	song: 'the song'
};

/** The rest of the line after the word Shared or Restricted, in two pieces. */
interface SourceWords {
	lead: string;
	name: string | null;
	/** What the name opens, where that is not the source itself. */
	place?: { type: ShareableType; id: string | null };
}

/** Nobody restricted or hid the file: Sift did, as the file left a place that was. */
function keptWhen(carried: Carried, held: 'restricted' | 'hidden'): SourceWords {
	const kept = 'on this file itself, kept by Sift when the file left';
	if (carried.kind === null || carried.name === null)
		return {
			lead: `${kept} ${held === 'hidden' ? 'a hidden folder' : 'a restricted folder'}`,
			name: null
		};
	return {
		lead: `${kept} ${SOURCE_NOUNS[carried.kind]}`,
		name: carried.name,
		place: { type: carried.kind, id: carried.id }
	};
}

/** What a line's name opens: the place a file left, or the source itself. */
export function opens(
	words: SourceWords,
	source: { source_type: ShareableType; source_id: string | null }
): { type: ShareableType; id: string | null } {
	return words.place ?? { type: source.source_type, id: source.source_id };
}

export function sourceLabel(source: GrantSource, subject: ShareableType = 'item'): SourceWords {
	if (source.here && source.carried) return keptWhen(source.carried, 'restricted');
	if (source.here) return { lead: `on this ${NOUNS[subject][0]} itself`, name: null };
	return { lead: `by ${SOURCE_NOUNS[source.source_type]}`, name: source.source_name };
}

/** Why a grant is not the answer, for the ones that lost. */
/** How narrow a decision is, smallest first. */
const BREADTH: Record<ShareableType, number> = {
	item: 0,
	folder: 1,
	root: 2,
	tag: 3,
	person: 3,
	collection: 3,
	site: 3,
	/* A logical membership like the four above it, and at the same breadth: a set reaches its files
	   through one join, exactly as a collection does, so neither is narrower than the other. */
	photo_set: 3,
	/* And a song: one join from its files (`song_files`), the same reach as a Photo Set. */
	song: 3,
	global: 4
};

/** Where a named thing lives, so a line about it can be a way to it. */
export function sourceHref(type: ShareableType, id: string | null): string | null {
	if (id === null) return null;
	if (type === 'person') return `/people/${id}`;

	if (type === 'collection') return `/collections/${id}`;
	if (type === 'site') return `/sites/${id}`;
	if (type === 'photo_set') return `/photo-sets/${id}`;
	if (type === 'song') return `/songs/${id}`;
	if (type === 'tag') return `/browse?tag=${id}`;
	if (type === 'folder') return `/browse?folders=${id}`;
	return null;
}

export function breadthOf(source: GrantSource): number {
	return BREADTH[source.source_type];
}

/** How much MORE than the named thing a decision about a site covers, or nothing at all. */
export function includesSitesWithin(count: number): string | null {
	if (count < 1) return null;
	return `Includes the ${counted(count)} ${count === 1 ? 'Site' : 'Sites'} within it`;
}

/* A restrict is absolute: it beats every share, made nearer or broader, so a share that is not
 * in force lost to a restrict. */
export function beatenBy(source: GrantSource): string {
	return source.effect === 'share'
		? 'Has no effect, because Restricted always overrides Shared'
		: "Doesn't decide here, because the guest can still see files outside this restriction";
}

/** One thing YOU have hidden that is concealing this, and where you did it. */
export type VaultSource = Omit<components['schemas']['VaultSourceResponse'], 'carried'> & {
	carried?: Carried | null;
};

/** The rest of the line after the word Hidden, split the same way the sharing lines are. */
export function hiddenLabel(source: VaultSource, subject: ShareableType = 'item'): SourceWords {
	if (source.here && source.carried) return keptWhen(source.carried, 'hidden');
	if (source.here) return { lead: `on this ${NOUNS[subject][0]} itself`, name: null };
	return { lead: `by ${SOURCE_NOUNS[source.source_type]}`, name: source.source_name };
}

/** Whether the line names something to bring back. */
export function canUnhide(source: VaultSource): boolean {
	return source.source_id != null;
}

/** Bring one of the things named above back onto your own screens. A folder answers how many of the
 *  files that left it stay hidden. */
export async function unhide(source: VaultSource): Promise<StillHidden | void> {
	const id = source.source_id;
	if (id == null) throw new Error("there's no such thing to unhide");
	const body = { vault: false };
	switch (source.source_type) {
		case 'item':
			return api.put<void>(`/assets/${id}/vault`, { body });
		case 'folder':
			return setFolderVault(id, false);
		case 'root':
			return api.patch<StillHidden>(`/library/roots/${id}`, { body });
		case 'collection':
			return api.put<void>(`/collections/${id}/vault`, { body });
		case 'tag':
			return api.put<void>(`/tags/${id}/vault`, { body });
		case 'site':
			return api.put<void>(`/sites/${id}/vault`, { body });
		case 'photo_set':
			return api.put<void>(`/photo-sets/${id}/vault`, { body });
		case 'song':
			return api.put<void>(`/songs/${id}/vault`, { body });
		case 'person':
			return api.put<void>(`/people/${id}`, {
				body: { name: source.source_name ?? '', vault: false }
			});
		default:
			throw new Error("there's no such thing to unhide");
	}
}

export async function fetchVaultSources(target: ShareTarget): Promise<VaultSource[]> {
	return api.get<VaultSource[]>('/sharing/hidden-by', {
		query: { object_type: target.type, object_id: target.id ?? undefined }
	});
}

export async function fetchSources(target: ShareTarget): Promise<GrantSource[]> {
	return api.get<GrantSource[]>('/sharing/sources', {
		query: { object_type: target.type, object_id: target.id ?? undefined }
	});
}

/** The most things one request may name, as the server holds it. */
const MOST_AT_ONCE = 500;

type SharePanel = components['schemas']['SharePanel'];
interface Asked {
	target: ShareTarget;
	done: (panel: SharePanel) => void;
	failed: (error: unknown) => void;
}
let asked: Asked[] = [];

/** Who one thing is shared with or kept from, guests and groups. Every thing asked for in one turn
 * goes in one request: a sheet open on many things asks once, not twice a thing. */
export function panelOf(target: ShareTarget): Promise<SharePanel> {
	return new Promise((done, failed) => {
		if (asked.length === 0) queueMicrotask(() => void readAsked());
		asked.push({ target, done, failed });
	});
}

async function readAsked(): Promise<void> {
	// A thing asked about twice in the turn (its guests, its groups) is read once.
	const by = new Map<string, Asked[]>();
	for (const one of asked) {
		const key = `${one.target.type}:${one.target.id ?? ''}`;
		by.set(key, [...(by.get(key) ?? []), one]);
	}
	asked = [];
	const all = [...by.values()];
	for (let at = 0; at < all.length; at += MOST_AT_ONCE) {
		const part = all.slice(at, at + MOST_AT_ONCE);
		const things = part.map(([{ target }]) => ({ object_type: target.type, object_id: target.id }));
		try {
			const found = await api.post<SharePanel[]>('/sharing/on', { body: { things } });
			part.forEach((same, nth) => same.forEach((one) => one.done(found[nth])));
		} catch (error) {
			part.forEach((same) => same.forEach((one) => one.failed(error)));
		}
	}
}

export async function fetchGrants(target: ShareTarget): Promise<Grant[]> {
	return (await panelOf(target)).grants;
}

/** Make a grant. Answers the whole panel afterwards, not the row just written. */
export async function grant(
	target: ShareTarget,
	subjectUserId: string,
	effect: Effect
): Promise<GrantsNow> {
	return api.put<GrantsNow>('/sharing', {
		body: {
			object_type: target.type,
			object_id: target.id,
			subject_user_id: subjectUserId,
			effect
		}
	});
}

export async function revoke(
	target: ShareTarget,
	subjectUserId: string,
	effect: Effect
): Promise<GrantsNow> {
	return api.post<GrantsNow>('/sharing/revoke', {
		body: {
			object_type: target.type,
			object_id: target.id,
			subject_user_id: subjectUserId,
			effect
		}
	});
}

/** What one user currently holds on this thing, as one of the three words the interface uses. */
export function standingOf(grants: Grant[], subjectUserId: string): Standing {
	if (holds(grants, subjectUserId, 'restrict')) return 'restricted';
	if (holds(grants, subjectUserId, 'share')) return 'shared';
	return 'private';
}

/** One answer about one user across everything the panel is open on. */
export function readingOf(perTarget: Grant[][], subjectUserId: string): Reading {
	const words = perTarget.map((grants) => standingOf(grants, subjectUserId));
	const first = words[0] ?? 'private';
	return words.every((word) => word === first) ? first : 'mixed';
}

/** Whether a press was handed to a task, which goes on taking files once it has answered. */
export function hasTask(answer: { job_id?: string | null } | null | undefined): boolean {
	return Boolean(answer?.job_id);
}

/** Make one user's standing on one thing what somebody asked for, and nothing else; whether a task
 * finishes it. */
export async function put(
	target: ShareTarget,
	subjectUserId: string,
	desired: Standing,
	current: Grant[]
): Promise<boolean> {
	if (desired !== 'private') {
		const effect: Effect = desired === 'shared' ? 'share' : 'restrict';
		return hasTask(await grant(target, subjectUserId, effect));
	}
	let task = false;
	for (const effect of ['share', 'restrict'] as const) {
		if (holds(current, subjectUserId, effect)) {
			task = hasTask(await revoke(target, subjectUserId, effect)) || task;
		}
	}
	return task;
}

type SelectionAnswer = components['schemas']['SelectionGrantStarted'];

/** One request for a selection, or as many as its size needs; whether a task finishes any. */
export async function together(
	targets: ShareTarget[],
	send: (things: components['schemas']['SharedThing'][]) => Promise<SelectionAnswer>
): Promise<boolean> {
	const things = targets.map(({ type, id }) => ({ object_type: type, object_id: id }));
	let task = false;
	for (let at = 0; at < things.length; at += MOST_AT_ONCE) {
		task = hasTask(await send(things.slice(at, at + MOST_AT_ONCE))) || task;
	}
	return task;
}

/** `put` for a selection, sent together. `current` is what each target holds, in the same order. */
export async function putAll(
	targets: ShareTarget[],
	subjectUserId: string,
	desired: Standing,
	current: Grant[][]
): Promise<boolean> {
	if (desired !== 'private') {
		const effect: Effect = desired === 'shared' ? 'share' : 'restrict';
		return together(targets, (things) =>
			api.put<SelectionAnswer>('/sharing/selection', {
				body: { things, subject_user_id: subjectUserId, effect }
			})
		);
	}
	let task = false;
	for (const effect of ['share', 'restrict'] as const) {
		const holding = targets.filter((_, at) => holds(current[at] ?? [], subjectUserId, effect));
		const sent = await together(holding, (things) =>
			api.post<SelectionAnswer>('/sharing/selection/revoke', {
				body: { things, subject_user_id: subjectUserId, effect }
			})
		);
		task = sent || task;
	}
	return task;
}

/** Whether one specific row exists, which is a different question from the one above. */
export function holds(grants: Grant[], subjectUserId: string, effect: Effect): boolean {
	return grants.some((entry) => entry.subject_user_id === subjectUserId && entry.effect === effect);
}
