/*
 * The things that can be done to a FILE, for the bar and the menu alike
 * (`$lib/components/common/verbs`).
 */

import type { IconName } from '$lib/design/icons';
import { bridge } from '$lib/bridge';
import {
	addToVerb,
	favoriteVerb,
	pinVerb,
	ratingVerb,
	type Verb,
	type VerbPick
} from '$lib/components/common/verbs';
import { autoEnrichRows, songAgainRow, songLookupRow } from '$lib/entity/enrichment.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { RunNowGroup } from '$lib/jobs/run-now.svelte';
import { THEATER_ON_A_PHONE } from '$lib/components/shell/nav';
import { counted } from '$lib/entity/entity-counts';
import { askVerb } from '$lib/swap/requests';

export { barVerbs, flatVerbs, menuVerbs } from '$lib/components/common/verbs';
export type { Verb } from '$lib/components/common/verbs';

/** Stable: what the drift test names them by. */
export type VerbId =
	| 'play'
	| 'theater'
	| 'tag'
	| 'add'
	| 'collect'
	| 'assign'
	| 'site'
	| 'photo_set'
	| 'song'
	| 'favorite'
	| 'pin'
	| 'rate'
	| 'move'
	| 'compress'
	| 'edit'
	| 'gif'
	| 'share'
	| 'ask'
	| 'hide'
	| 'save'
	| 'link'
	| 'explorer'
	| 'auto-enrich'
	| 'enrich'
	| 'keep-local'
	| 'keep-from-swaps'
	| 'run-now'
	| 'delete';

interface FileVerbsContext {
	isAdmin: boolean;
	canSave: boolean;
	/** On Hidden the hide verb points the other way. */
	showingHidden: boolean;
	/** Every file already kept local, so the verb reverses; mixed reads as not. */
	keptLocal?: boolean;
	/** As `keptLocal`, for swaps. */
	keptFromSwaps?: boolean;
	/** Whether anything may leave the machine at all: enrichment rows are drawn REFUSED. */
	enrichRefused?: boolean;
	enrichWhy?: string;
	/** One file only: forty files have forty answers. */
	lastEnriched?: string;
	/** The server's configured boxes; empty leaves a plain press. */
	enrichBoxes?: readonly { word: string; name: string }[];
	/** Null draws none; offered when off, so the refusal says where to turn it on. */
	songLookup?: { word: string; name: string } | null;
	/** Empty leaves Run task out (`$lib/jobs/run-now`). */
	runGroups?: readonly RunNowGroup[];
	/** With the vault open hidden files sit on ordinary walls, so the screen alone cannot say. */
	allHidden?: boolean;
	/**
	 * A LOCKED TILE: Hide is false and Unhide needs the PIN, so the row offers the PIN or nothing.
	 */
	allLocked?: boolean;
	allFavorite?: boolean;
	/** A MIXED set reads as not pinned and pins the lot. */
	allPinned?: boolean;
	/** The one file a menu was opened on, for "Remove from favorites". */
	subject?: {
		media_type: string;
		favorite: boolean;
		pinned?: boolean;
		concealed: boolean;
	} | null;
	/** Save's wording differs for one. */
	count: number;
	/** How many of the picks are pictures, which a Theater cell does not play. */
	pictures?: number;
	rating?: number | null;
	/** False leaves Move out rather than greying it. */
	canMove?: boolean;
	/** Compressing and editing write a new file, so they need a writable folder. */
	canCompress?: boolean;
	handlers: FileVerbHandlers;
}

/** The five places are LISTS (`VerbPick`), so every surface draws the list. */
export interface FileVerbHandlers {
	tag: VerbPick;
	collect: VerbPick;
	assign: VerbPick;
	/** The flyout's cleared row takes a wrong Site off the whole set. */
	site: VerbPick;
	photoSet: VerbPick;
	/** A file carries one song. */
	song: VerbPick;
	favorite: (ids: string[]) => void;
	/** OPTIONAL: a pin belongs only on curated walls. Takes the target state. */
	pin?: (ids: string[], pinned: boolean) => void;
	rate: (ids: string[], rating: number | null) => void;
	move: (ids: string[]) => void;
	rename: (ids: string[]) => void;
	compress: (ids: string[]) => void;
	edit: (ids: string[]) => void;
	/** OPTIONAL: Create GIF's own door. */
	gif?: (ids: string[]) => void;
	/** OPTIONAL: the Files wall at `like:<id>`. */
	similar?: (ids: string[]) => void;
	/** OPTIONAL: these files one after another in the player, in the order given. */
	play?: (ids: string[]) => void;
	/** OPTIONAL: these files across the Theater's cells, in the order given. */
	theater?: (ids: string[]) => void;
	share: (ids: string[]) => void;
	/** OPTIONAL: a guest's request for these in a swap into their own Sift. */
	ask?: (ids: string[]) => void;
	hide: (ids: string[]) => void;
	/** OPTIONAL: absent, a locked tile's menu has no row about hiding. */
	unlock?: () => void;
	save: (ids: string[]) => void;
	link: (ids: string[]) => void;
	/** OPTIONAL: the file shown in its folder by the Sift app (`bridge.showFile`). */
	explorer?: (ids: string[]) => void;
	/** The press is the consent: an exact-hash match is written; the rest waits under Organize. */
	autoEnrich: (ids: string[], box?: string) => void;
	/** Decides nothing: answers wait under Organize. */
	enrich: (ids: string[]) => void;
	/** OPTIONAL: AcoustID's lookup. */
	lookUpSongs?: (ids: string[]) => void;
	lookUpSongsAgain?: (ids: string[]) => void;
	/** Takes the target state; mixed keeps the lot local. */
	keepLocal?: (ids: string[], kept: boolean) => void;
	/** OPTIONAL: "Don't swap", as a row. */
	keepFromSwaps?: (ids: string[], kept: boolean) => void;
	runNow?: (ids: string[], run: string) => void;
	remove: (ids: string[]) => void;
}

/** The Importing pane's glyphs, so a press looks the same in both places. */
const STAGE_ICON: Record<string, IconName> = {
	scan: 'split_scene',
	generate: 'error_med',
	identify: 'person'
};

/**
 * "Run task": Importing's presses, each with its every-pass row and its per-file passes; null when
 * empty.
 */
export function runNowVerb(
	groups: readonly RunNowGroup[],
	run: (ids: string[], pass: string) => void
): Verb | null {
	const stages = groups
		.filter((group) => group.passes.length > 0)
		.map((group) => {
			const icon = STAGE_ICON[group.family] ?? 'play_arrow';
			return {
				id: `run-now:${group.family}`,
				label: group.label,
				icon,
				alone: true,
				/* The every-pass row first, filled by the server's `every`. */
				children: [
					{ pass: group.every, filled: true },
					...group.passes.map((pass) => ({ pass, filled: false }))
				].map(({ pass, filled }) => ({
					id: `run-now:${group.family}:${pass.key}`,
					label: pass.label,
					icon,
					filled,
					run: (ids: string[]) => run(ids, pass.key)
				}))
			};
		});
	if (stages.length === 0) return null;
	return {
		id: 'run-now',
		label: 'Run task',
		icon: 'play_arrow',
		group: 'change',
		children: stages
	};
}

interface SaveWording {
	label: (mediaType: string, count: number) => string;
	icon: (mediaType: string, count: number) => IconName;
}

/** Trim or Modify, never "Edit", which means renaming elsewhere. */
export function editLabel(mediaType: string | undefined): string {
	return mediaType === 'video' ? 'Trim' : 'Modify';
}

const gifLabel = 'Create GIF';

export const NO_WRITABLE_FOLDER = 'No writable folder';

/** Not at a phone's width, where a finger covers the frame it is choosing. */
export function clipEditsOffered(): boolean {
	return !phoneWidth.yes;
}

const compressLabel = 'Compress';

type VerbFamily = (context: FileVerbsContext, saving: SaveWording) => Verb[];

/** Every verb that applies, decided here so both surfaces offer a guest the same set. */
export function fileVerbs(context: FileVerbsContext, saving: SaveWording): Verb[] {
	// No Open: clicking a tile does that.
	const families: VerbFamily[] = [
		playVerbs,
		vocabularyVerbs,
		keepVerbs,
		diskVerbs,
		changeVerbs,
		enrichVerbs,
		runTaskVerbs,
		shareVerbs,
		askVerbs,
		hideVerbs,
		removeVerbs
	];
	return families.flatMap((family) => family(context, saving));
}

/**
 * Play: picked files one after another. On the bar for any pick; in a menu, which names the file it
 * was opened on (`subject`), only over several, since a press on one file already opens it. Not
 * where every one is a locked tile. Open in Theater stays on one file's own menu: a press opens
 * the player, never the Theater.
 */
function playVerbs(context: FileVerbsContext): Verb[] {
	const { count, subject, allLocked = false, handlers } = context;
	if (allLocked || count === 0 || (count === 1 && subject?.concealed)) return [];
	const verbs: Verb[] = [];
	const playing = count === 1 && subject ? undefined : handlers.play;
	if (playing)
		verbs.push({
			id: 'play',
			label: 'Play',
			icon: 'play_arrow',
			group: 'open',
			primary: true,
			run: playing
		});
	const theater = theaterVerb(context);
	if (theater) verbs.push(theater);
	return verbs;
}

/** At a width the Theater draws, and while at least one pick plays there. */
export function theaterOffered(): boolean {
	return THEATER_ON_A_PHONE || !phoneWidth.yes;
}

/** The pictures left out, said before the press; nothing when none are. */
export function picturesLeftOut(pictures: number): string | undefined {
	if (pictures <= 0) return undefined;
	const said =
		pictures === 1 ? '1 picture is left out' : `${counted(pictures)} pictures are left out`;
	return `${said}, because Theater plays videos and GIFs only`;
}

function theaterVerb(context: FileVerbsContext): Verb | null {
	const { count, pictures = 0, handlers } = context;
	const opening = handlers.theater;
	if (!opening || !theaterOffered() || pictures >= count) return null;
	const note = picturesLeftOut(pictures);
	return {
		id: 'theater',
		label: 'Open in Theater',
		icon: 'interactive_space',
		group: 'open',
		otherWayTo: 'play',
		...(note ? { note } : {}),
		run: opening
	};
}

function vocabularyVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, allFavorite = false, allPinned = false, subject, handlers } = context;
	const verbs: Verb[] = [];
	const favoriteAlready = Boolean(subject?.favorite || allFavorite);

	if (isAdmin) {
		verbs.push(
			addToVerb([
				{ id: 'assign', label: 'Person', icon: 'person', pick: handlers.assign },
				{ id: 'site', label: 'Site', icon: 'public', pick: handlers.site },
				{ id: 'collect', label: 'Collection', icon: 'box', pick: handlers.collect },
				{ id: 'photo_set', label: 'Photo Set', icon: 'photo_library', pick: handlers.photoSet },
				{ id: 'tag', label: 'Tag', icon: 'shoppingmode', pick: handlers.tag },
				{ id: 'song', label: 'Song', icon: 'music_note_2', pick: handlers.song },
				favoriteVerb(favoriteAlready, handlers.favorite, true)
			])
		);
	}

	/* A guest puts files on their own collections and on their favorites, and on nothing else: the
	 * rows they cannot use are not drawn. */
	if (!isAdmin) {
		verbs.push(
			addToVerb([
				{ id: 'collect', label: 'Collection', icon: 'box', pick: handlers.collect },
				favoriteVerb(favoriteAlready, handlers.favorite, true)
			])
		);
	}

	if (handlers.pin) {
		verbs.push(pinVerb(Boolean(subject?.pinned || allPinned), handlers.pin));
	}

	verbs.push(ratingVerb(context.rating ?? null, handlers.rate));
	return verbs;
}

function keepVerbs(context: FileVerbsContext, saving: SaveWording): Verb[] {
	const { canSave, subject, count, handlers } = context;
	const verbs: Verb[] = [];
	if (handlers.similar && !subject?.concealed) {
		verbs.push({
			id: 'similar',
			label: 'Show similar',
			icon: 'image_search',
			group: 'open',
			singleOnly: true,
			run: handlers.similar
		});
	}

	verbs.push({
		id: 'link',
		label: 'Copy link',
		icon: 'link',
		group: 'keep',
		singleOnly: true,
		run: handlers.link
	});

	/* An admin's, in the Sift app only, for one file that is not a locked tile. */
	const explorer = handlers.explorer;
	const locked = Boolean(subject?.concealed || context.allLocked);
	if (explorer && context.isAdmin && bridge.canShowFile() && !locked) {
		verbs.push({
			id: 'explorer',
			label: 'Open in Explorer',
			icon: 'folder',
			group: 'keep',
			singleOnly: true,
			run: explorer
		});
	}

	if (canSave && !subject?.concealed) {
		verbs.push({
			id: 'save',
			label: saving.label(subject?.media_type ?? 'video', count),
			icon: saving.icon(subject?.media_type ?? 'video', count),
			group: 'keep',
			run: handlers.save
		});
	}
	return verbs;
}

function diskVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, handlers } = context;
	const verbs: Verb[] = [];
	if (isAdmin && context.canMove) {
		verbs.push({
			id: 'move',
			label: 'Move',
			icon: 'drive_file_move',
			group: 'change',
			run: handlers.move
		});
		verbs.push({
			id: 'rename',
			label: 'Rename',
			icon: 'edit_square',
			group: 'change',
			run: handlers.rename
		});
	}
	return verbs;
}

/** Each lands a new file, so greyed with the reason where nothing is writable. */
function changeVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, subject, count, handlers } = context;
	const verbs: Verb[] = [];
	if (isAdmin) {
		const refused = context.canCompress ? {} : { disabled: true, why: NO_WRITABLE_FOLDER };
		const one = count === 1 && !!subject;
		const clips = clipEditsOffered();
		if (editable(subject, count) && (subject?.media_type !== 'video' || clips)) {
			verbs.push({
				id: 'edit',
				label: editLabel(subject?.media_type),
				icon: subject?.media_type === 'video' ? 'content_cut' : 'design_services',
				group: 'change',
				singleOnly: true,
				run: handlers.edit,
				...refused
			});
		}
		if (handlers.gif && editable(subject, count) && subject?.media_type === 'video' && clips) {
			verbs.push({
				id: 'gif',
				label: gifLabel,
				icon: 'gif_box',
				group: 'change',
				singleOnly: true,
				run: handlers.gif,
				...refused
			});
		}
		if (!one || subject?.media_type !== 'image') {
			verbs.push({
				id: 'compress',
				label: compressLabel,
				icon: 'compress',
				group: 'change',
				run: handlers.compress,
				...refused
			});
		}
	}
	return verbs;
}

function autoEnrichChildren(context: FileVerbsContext): Verb[] {
	const { enrichBoxes = [], handlers } = context;
	const autoEnriching = handlers.autoEnrich;
	const lookingUp = handlers.lookUpSongs;
	const songRow =
		context.songLookup && lookingUp
			? songLookupRow(context.songLookup, (ids) => lookingUp(ids))
			: null;
	const askingAgain = handlers.lookUpSongsAgain;
	const againRow =
		songRow && context.songLookup && askingAgain
			? songAgainRow(context.songLookup, (ids) => askingAgain(ids))
			: null;
	return [
		...(enrichBoxes.length > 0 || songRow
			? autoEnrichRows(enrichBoxes, (ids, box) => autoEnriching(ids, box))
			: []),
		...(songRow ? [songRow] : []),
		...(againRow ? [againRow] : [])
	];
}

/** An admin's: it sends a fingerprint out. */
function enrichVerbs(context: FileVerbsContext): Verb[] {
	const {
		isAdmin,
		keptLocal = false,
		keptFromSwaps = false,
		enrichRefused = false,
		enrichWhy,
		handlers
	} = context;
	const verbs: Verb[] = [];
	if (isAdmin) {
		const autoEnriching = handlers.autoEnrich;
		const refused = enrichRefused
			? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) }
			: {};
		const autoChildren = autoEnrichChildren(context);
		verbs.push({
			id: 'auto-enrich',
			label: 'Auto-enrich',
			icon: 'auto_fix_high',
			group: 'enrich',
			...refused,
			...(context.lastEnriched ? { note: context.lastEnriched } : {}),
			...(autoChildren.length > 0 && !enrichRefused
				? { children: autoChildren }
				: { run: (ids: string[]) => autoEnriching(ids) })
		});
		const enriching = handlers.enrich;
		verbs.push({
			id: 'enrich',
			label: 'Enrich',
			icon: 'backlight_low',
			group: 'enrich',
			...refused,
			run: (ids: string[]) => enriching(ids)
		});

		const keeping = handlers.keepLocal;
		if (keeping) {
			verbs.push({
				id: 'keep-local',
				label: keptLocal ? 'Allow enrichment' : "Don't enrich",
				icon: keptLocal ? 'public' : 'shield',
				group: 'enrich',
				run: (ids: string[]) => keeping(ids, !keptLocal)
			});
		}

		const keepingOut = handlers.keepFromSwaps;
		if (keepingOut) {
			verbs.push({
				id: 'keep-from-swaps',
				label: keptFromSwaps ? 'Allow swapping' : "Don't swap",
				icon: keptFromSwaps ? 'swap_horiz' : 'do_not_disturb_on',
				group: 'enrich',
				run: (ids: string[]) => keepingOut(ids, !keptFromSwaps)
			});
		}
	}
	return verbs;
}

function runTaskVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, handlers } = context;
	const verbs: Verb[] = [];
	if (isAdmin && handlers.runNow && context.runGroups) {
		const running = runNowVerb(context.runGroups, handlers.runNow);
		if (running) verbs.push(running);
	}
	return verbs;
}

function shareVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, handlers } = context;
	const verbs: Verb[] = [];
	if (isAdmin) {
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

/** A guest's: an admin opens a swap directly. Not where every pick is a locked tile. */
function askVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, allLocked = false, handlers } = context;
	const asking = handlers.ask;
	if (isAdmin || allLocked || !asking) return [];
	return [askVerb(asking)];
}

function hideVerbs(context: FileVerbsContext): Verb[] {
	const { showingHidden, allHidden = false, allLocked = false, handlers } = context;
	const verbs: Verb[] = [];
	const unhides = showingHidden || allHidden;
	if (allLocked && !showingHidden) {
		const { unlock } = handlers;
		if (unlock) {
			verbs.push({
				id: 'unlock',
				label: 'Unlock',
				icon: 'lock',
				group: 'share',
				run: () => unlock()
			});
		}
	} else {
		verbs.push({
			id: 'hide',
			label: unhides ? 'Unhide' : 'Hide',
			icon: unhides ? 'visibility' : 'visibility_off',
			group: 'share',
			run: handlers.hide
		});
	}
	return verbs;
}

/** The id stays `delete`. */
function removeVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, handlers } = context;
	const verbs: Verb[] = [];
	if (isAdmin) {
		verbs.push({
			id: 'delete',
			label: 'Remove',
			icon: 'delete',
			destructive: true,
			run: handlers.remove
		});
	}
	return verbs;
}

/** Not a GIF, whose frames depend on the one before. */
function editable(subject: FileVerbsContext['subject'], count: number): boolean {
	return count === 1 && !!subject && subject.media_type !== 'gif';
}

/** A door left empty goes with its last child. */
export function withoutVerbs(verbs: readonly Verb[], gone: readonly string[]): Verb[] {
	if (gone.length === 0) return [...verbs];
	return verbs.flatMap((verb) => {
		if (gone.includes(verb.id)) return [];
		if (verb.children === undefined) return [verb];
		const children = withoutVerbs(verb.children, gone);
		return children.length > 0 ? [{ ...verb, children }] : [];
	});
}
