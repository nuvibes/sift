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
	rename?: (ids: string[]) => void;
	tag?: VerbPick;
	favorite?: (ids: string[]) => void;
	pin?: (ids: string[], pinned: boolean) => void;
	rate?: (ids: string[], rating: number | null) => void;
	share?: (ids: string[]) => void;
	ask?: (ids: string[]) => void;
	enrich?: (ids: string[], box?: string) => void;
	lookUp?: (ids: string[]) => void;
	keepLocal?: (ids: string[], kept: boolean) => void;
	keepFromSwaps?: (ids: string[], kept: boolean) => void;
	hide?: (ids: string[], hide: boolean) => void;
	merge?: (ids: string[]) => void;
	remove?: (ids: string[]) => void;
	filter?: EntityFilter;
}

interface EntityFilter {
	add: (ids: string[], all: boolean) => void;
	several: boolean;
}

interface EntityVerbsContext {
	isAdmin: boolean;
	editable?: boolean;
	showingHidden?: boolean;
	rating?: number | null;
	favorite?: boolean;
	pinned?: boolean;
	keptLocal?: boolean;
	enrichRefused?: boolean;
	keptFromSwaps?: boolean;
	enrichWhy?: string;
	lastEnriched?: string;
	enrichBoxes?: readonly { word: string; name: string }[];
	count?: number;
	handlers: EntityVerbHandlers;
}

type EntityVerbFamily = (context: EntityVerbsContext) => Verb[];

export function entityVerbs(context: EntityVerbsContext): Verb[] {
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
			...(insideAddTo ? {} : { group: 'file' as const, primary: true }),
			pick: tagging
		});
	}
	if (handlers.favorite) places.push(favoriteVerb(favorite, handlers.favorite, insideAddTo));
	if (insideAddTo) verbs.push(addToVerb(places));
	else verbs.push(...places);
	return verbs;
}

function ownVerbs(context: EntityVerbsContext): Verb[] {
	const { pinned = false, handlers } = context;
	const verbs: Verb[] = [];
	if (handlers.pin) verbs.push(pinVerb(pinned, handlers.pin));
	if (handlers.rate) verbs.push(ratingVerb(context.rating ?? null, handlers.rate));
	return verbs;
}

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
			primary: true,
			...(enrichRefused ? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) } : {}),
			...(lastEnriched ? { note: lastEnriched } : {}),
			...(enrichBoxes.length > 0 && !enrichRefused
				? { children: autoEnrichRows(enrichBoxes, (ids, box) => enriching(ids, box)) }
				: { run: (ids: string[]) => enriching(ids) })
		});
	}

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

function askVerbs({ isAdmin, handlers }: EntityVerbsContext): Verb[] {
	return isAdmin || !handlers.ask ? [] : [askVerb(handlers.ask)];
}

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
