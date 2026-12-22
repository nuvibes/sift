/*
 * The things that can be done to a person, a Site, a collection or a tag: the sibling of the file
 * list, drawn by the same two renderers. A verb with no handler is not offered.
 */

import {
	addToVerb,
	favoriteVerb,
	pinVerb,
	ratingVerb,
	type Verb,
	type VerbPick
} from '$lib/components/common/verbs';
import { autoEnrichRows } from '$lib/entity/enrichment.svelte';
import { askVerb } from '$lib/swap/requests';

export interface EntityVerbHandlers {
	/** One at a time, always. */
	rename?: (ids: string[]) => void;
	/** The tags the Tag row opens out into. Absent where the thing cannot carry a tag. */
	tag?: VerbPick;
	favorite?: (ids: string[]) => void;
	/** Takes the target state: toggling each row of a mixed pick would leave it more mixed. */
	pin?: (ids: string[], pinned: boolean) => void;
	rate?: (ids: string[], rating: number | null) => void;
	share?: (ids: string[]) => void;
	/** A guest's request for these in a swap; an admin starts one. */
	ask?: (ids: string[]) => void;
	/**
	 * Auto-enrich. Safe over a selection: only a single exact match is written, anything else waits
	 * under Organize. Absent where no stash-box knows the kind, as for a collection.
	 */
	enrich?: (ids: string[], box?: string) => void;
	/** Enrich: the same question with the answers on screen for a person to choose. One at a time. */
	lookUp?: (ids: string[]) => void;
	/** Takes the target state, as `pin` does. */
	keepLocal?: (ids: string[], kept: boolean) => void;
	/** Takes the target state; absent where swaps are never told about the kind. */
	keepFromSwaps?: (ids: string[], kept: boolean) => void;
	hide?: (ids: string[], hide: boolean) => void;
	/** One row folds into somebody picked next; several fold into one of themselves. */
	merge?: (ids: string[]) => void;
	remove?: (ids: string[]) => void;
	/** Add to filter: onto the Files wall's filter, files with any of them or with `all` of them. */
	filter?: EntityFilter;
}

interface EntityFilter {
	add: (ids: string[], all: boolean) => void;
	/** Whether a file can carry several of this kind, so "all of them" can find anything. */
	several: boolean;
}

interface EntityVerbsContext {
	isAdmin: boolean;
	/**
	 * Whether every row acted on is this account's to rename and delete, where the row says so (a
	 * collection's `editable`): a guest's own, and never a guest's for an admin, who may only delete
	 * that. Absent is the role's answer.
	 */
	editable?: boolean;
	/** Whether the wall is showing hidden rows, so the verb says Unhide there. */
	showingHidden?: boolean;
	/** The rating everything being acted on shares, or null when they do not share one. */
	rating?: number | null;
	/** Whether everything is ALREADY a favorite; mixed counts as not. */
	favorite?: boolean;
	/** Whether everything is ALREADY pinned; mixed counts as not, so the press pins the lot. */
	pinned?: boolean;
	/** Whether everything is ALREADY kept local; mixed counts as not, the direction that sends nothing. */
	keptLocal?: boolean;
	/**
	 * Whether anything about these may leave the machine, so the Enrich rows are drawn refused. The
	 * same as `keptLocal` for an entity; its own field because the file menu is handed two answers.
	 */
	enrichRefused?: boolean;
	/** Whether everything is ALREADY kept out of swaps; mixed counts as not. */
	keptFromSwaps?: boolean;
	/** Why, in the words the row says under itself. See `Verb.why`. */
	enrichWhy?: string;
	/** When this was last enriched, already worded; handed over only for one row. */
	lastEnriched?: string;
	/** The server's configured stash-boxes, for the Auto-enrich flyout; empty leaves a plain press. */
	enrichBoxes?: readonly { word: string; name: string }[];
	/** How many rows these verbs act on; "all of them" is offered from two. Absent is one. */
	count?: number;
	handlers: EntityVerbHandlers;
}

/** The verbs a set of rows is offered, by family: each family builds its rows in the order drawn. */
type EntityVerbFamily = (context: EntityVerbsContext) => Verb[];

/**
 * Every verb that applies, each in the group of the menu it is drawn in. The groups and the rows
 * shared with the file list come from the same builders, so both menus read alike.
 */
export function entityVerbs(context: EntityVerbsContext): Verb[] {
	// No Open: a card is a link, and a row could only repeat the click.
	const families: EntityVerbFamily[] = [
		filterVerbs,
		renameVerbs,
		placeVerbs,
		ownVerbs,
		enrichVerbs,
		shareVerbs,
		askVerbs,
		hideVerbs,
		mergeVerbs,
		deleteVerbs
	];
	return families.flatMap((family) => family(context));
}

/**
 * Add to filter, everybody's: it only narrows what the asker sees. Files with any of them is the
 * press; with all of them is the second row, from two picks, where a file can carry several.
 */
function filterVerbs({ count = 1, handlers }: EntityVerbsContext): Verb[] {
	const filtering = handlers.filter;
	if (!filtering) return [];
	const anyOf = (ids: string[]) => filtering.add(ids, false);
	if (!filtering.several || count < 2) {
		return [
			{
				id: 'filter',
				label: 'Add to filter',
				icon: 'filter_alt',
				group: 'open',
				primary: true,
				run: anyOf
			}
		];
	}
	return [
		{
			id: 'filter',
			label: 'Add to filter',
			icon: 'filter_alt',
			group: 'open',
			primary: true,
			children: [
				{
					id: 'filter-any',
					label: 'Add any of your selection',
					icon: 'filter_alt',
					alone: true,
					run: anyOf
				},
				{
					id: 'filter-all',
					label: 'Add all of your selection',
					icon: 'filter_alt',
					alone: true,
					run: (ids) => filtering.add(ids, true)
				}
			]
		}
	];
}

/** Rename, an admin's: a name here is shared vocabulary. One at a time. A guest's own collection
 * is theirs to rename, and nobody else's. */
function renameVerbs({ isAdmin, editable = isAdmin, handlers }: EntityVerbsContext): Verb[] {
	const verbs: Verb[] = [];
	if (editable && handlers.rename) {
		verbs.push({
			id: 'rename',
			label: 'Rename',
			icon: 'edit_square',
			group: 'change',
			singleOnly: true,
			run: handlers.rename
		});
	}
	return verbs;
}

/**
 * Tag and the heart behind the Add to door a file's menu opens with. The door is drawn only when it
 * holds two rows: a guest, or a tag, gets the heart as a row of its own.
 */
function placeVerbs(context: EntityVerbsContext): Verb[] {
	const { isAdmin, favorite = false, handlers } = context;
	const verbs: Verb[] = [];
	const tagging = isAdmin ? handlers.tag : undefined;
	const insideAddTo = (tagging ? 1 : 0) + (handlers.favorite ? 1 : 0) > 1;
	const places: Verb[] = [];
	if (tagging) {
		places.push({
			id: 'tag',
			label: 'Tag',
			icon: 'shoppingmode',
			// A row of its own only where there is no door: then it is the one the bar names.
			...(insideAddTo ? {} : { group: 'file' as const, primary: true }),
			pick: tagging
		});
	}
	if (handlers.favorite) places.push(favoriteVerb(favorite, handlers.favorite, insideAddTo));
	if (insideAddTo) verbs.push(addToVerb(places));
	else verbs.push(...places);
	return verbs;
}

/** The pin and the stars: this account's own, like the heart. */
function ownVerbs(context: EntityVerbsContext): Verb[] {
	const { pinned = false, handlers } = context;
	const verbs: Verb[] = [];
	if (handlers.pin) verbs.push(pinVerb(pinned, handlers.pin));
	if (handlers.rate) verbs.push(ratingVerb(context.rating ?? null, handlers.rate));
	return verbs;
}

/** Auto-enrich, Enrich and Don't enrich: an admin's, since a name is sent to another service. */
function enrichVerbs(context: EntityVerbsContext): Verb[] {
	const {
		isAdmin,
		keptLocal = false,
		enrichRefused = false,
		enrichWhy,
		lastEnriched,
		enrichBoxes = [],
		handlers
	} = context;
	const verbs: Verb[] = [];
	if (isAdmin && handlers.enrich) {
		const enriching = handlers.enrich;
		verbs.push({
			id: 'auto-enrich',
			label: 'Auto-enrich',
			icon: 'auto_fix_high',
			group: 'enrich',
			// Named even before the boxes load, so the bar does not change shape.
			primary: true,
			// A refused parent refuses its flyout too, or the press would happen one level down.
			...(enrichRefused ? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) } : {}),
			...(lastEnriched ? { note: lastEnriched } : {}),
			/* A plain press sends no box, which the server reads as the Settings choice. */
			...(enrichBoxes.length > 0 && !enrichRefused
				? { children: autoEnrichRows(enrichBoxes, (ids, box) => enriching(ids, box)) }
				: { run: (ids: string[]) => enriching(ids) })
		});
	}

	// The two entity pages declare this verb by hand; `design/one-glyph-per-verb.test.ts` keeps
	// their glyph the same as this one.
	if (isAdmin && handlers.lookUp) {
		verbs.push({
			id: 'enrich',
			label: 'Enrich',
			icon: 'backlight_low',
			group: 'enrich',
			primary: true,
			...(enrichRefused ? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) } : {}),
			...(lastEnriched ? { note: lastEnriched } : {}),
			run: handlers.lookUp
		});
	}

	/* An admin's: recorded on the row, and every pass in the installation reads it. */
	if (isAdmin && handlers.keepLocal) {
		const keeping = handlers.keepLocal;
		verbs.push({
			id: 'keep-local',
			label: keptLocal ? 'Allow enrichment' : "Don't enrich",
			icon: keptLocal ? 'public' : 'shield',
			group: 'enrich',
			run: (ids) => keeping(ids, !keptLocal)
		});
	}
	return [...verbs, ...swapStanding(context)];
}

/** "Don't swap", and its way back, for an admin where swaps are told about the kind. */
function swapStanding({
	isAdmin,
	handlers,
	keptFromSwaps: kept = false
}: EntityVerbsContext): Verb[] {
	const keepingOut = handlers.keepFromSwaps;
	if (!isAdmin || !keepingOut) return [];
	return [
		{
			id: 'keep-from-swaps',
			label: kept ? 'Allow swapping' : "Don't swap",
			icon: kept ? 'swap_horiz' : 'do_not_disturb_on',
			group: 'enrich',
			run: (ids) => keepingOut(ids, !kept)
		}
	];
}

/** Share: who may see this one. */
function shareVerbs({ isAdmin, handlers }: EntityVerbsContext): Verb[] {
	const verbs: Verb[] = [];
	if (isAdmin && handlers.share) {
		verbs.push({
			id: 'share',
			label: 'Share',
			icon: 'group',
			filled: true,
			group: 'share',
			run: handlers.share
		});
	}
	return verbs;
}

/** Ask for a swap, a guest's, where the file menu has it: beside who sees the thing. */
function askVerbs({ isAdmin, handlers }: EntityVerbsContext): Verb[] {
	return isAdmin || !handlers.ask ? [] : [askVerb(handlers.ask)];
}

/** Hide, every account's: it changes only the view of whoever asked. */
function hideVerbs(context: EntityVerbsContext): Verb[] {
	const { showingHidden = false, handlers } = context;
	const verbs: Verb[] = [];
	if (handlers.hide) {
		const hiding = handlers.hide;
		verbs.push({
			id: 'hide',
			label: showingHidden ? 'Unhide' : 'Hide',
			icon: showingHidden ? 'visibility' : 'visibility_off',
			group: 'share',
			run: (ids) => hiding(ids, !showingHidden)
		});
	}
	return verbs;
}

/**
 * Merge, an admin's, and not `singleOnly`: two rows just noticed to be one must reach it from the
 * bar. It cannot be taken back, so the press asks which survives.
 */
function mergeVerbs({ isAdmin, handlers }: EntityVerbsContext): Verb[] {
	const verbs: Verb[] = [];
	if (isAdmin && handlers.merge) {
		verbs.push({
			id: 'merge',
			label: 'Merge',
			icon: 'merge',
			group: 'change',
			primary: true,
			run: handlers.merge
		});
	}
	return verbs;
}

function deleteVerbs({ isAdmin, editable = false, handlers }: EntityVerbsContext): Verb[] {
	const verbs: Verb[] = [];
	if ((isAdmin || editable) && handlers.remove) {
		verbs.push({
			id: 'delete',
			label: 'Delete',
			icon: 'delete',
			destructive: true,
			run: handlers.remove
		});
	}
	return verbs;
}
