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
import { askVerb } from '$lib/swap/requests';

export { barVerbs, flatVerbs, menuVerbs } from '$lib/components/common/verbs';
export type { Verb } from '$lib/components/common/verbs';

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
	| 'unhide'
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
	showingHidden: boolean;
	keptLocal?: boolean;
	keptFromSwaps?: boolean;
	enrichRefused?: boolean;
	enrichWhy?: string;
	lastEnriched?: string;
	enrichBoxes?: readonly { word: string; name: string }[];
	songLookup?: { word: string; name: string } | null;
	runGroups?: readonly RunNowGroup[];
	allHidden?: boolean;
	someHidden?: boolean;
	allLocked?: boolean;
	allFavorite?: boolean;
	allPinned?: boolean;
	subject?: {
		media_type: string;
		favorite: boolean;
		pinned?: boolean;
		concealed: boolean;
	} | null;
	count: number;
	rating?: number | null;
	canMove?: boolean;
	canCompress?: boolean;
	handlers: FileVerbHandlers;
}

export interface FileVerbHandlers {
	tag: VerbPick;
	collect: VerbPick;
	assign: VerbPick;
	site: VerbPick;
	photoSet: VerbPick;
	song: VerbPick;
	favorite: (ids: string[]) => void;
	pin?: (ids: string[], pinned: boolean) => void;
	rate: (ids: string[], rating: number | null) => void;
	move: (ids: string[]) => void;
	rename: (ids: string[]) => void;
	compress: (ids: string[]) => void;
	edit: (ids: string[]) => void;
	gif?: (ids: string[]) => void;
	similar?: (ids: string[]) => void;
	play?: (ids: string[]) => void;
	theater?: (ids: string[]) => void;
	share: (ids: string[]) => void;
	ask?: (ids: string[]) => void;
	hide: (ids: string[]) => void;
	unhide?: (ids: string[]) => void;
	unlock?: () => void;
	save: (ids: string[]) => void;
	link: (ids: string[]) => void;
	explorer?: (ids: string[]) => void;
	autoEnrich: (ids: string[], box?: string) => void;
	enrich: (ids: string[]) => void;
	lookUpSongs?: (ids: string[]) => void;
	lookUpSongsAgain?: (ids: string[]) => void;
	keepLocal?: (ids: string[], kept: boolean) => void;
	keepFromSwaps?: (ids: string[], kept: boolean) => void;
	runNow?: (ids: string[], run: string) => void;
	remove: (ids: string[]) => void;
}

const STAGE_ICON: Record<string, IconName> = {
	scan: 'split_scene',
	generate: 'error_med',
	identify: 'person'
};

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

export function editLabel(mediaType: string | undefined): string {
	return mediaType === 'video' ? 'Trim' : 'Modify';
}

const gifLabel = 'Create GIF';

export const NO_WRITABLE_FOLDER = 'No writable folder';

export function clipEditsOffered(): boolean {
	return !phoneWidth.yes;
}

const compressLabel = 'Compress';

type VerbFamily = (context: FileVerbsContext, saving: SaveWording) => Verb[];

export function fileVerbs(context: FileVerbsContext, saving: SaveWording): Verb[] {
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

export function theaterOffered(): boolean {
	return THEATER_ON_A_PHONE || !phoneWidth.yes;
}

function theaterVerb(context: FileVerbsContext): Verb | null {
	const opening = context.handlers.theater;
	if (!opening || !theaterOffered()) return null;
	return {
		id: 'theater',
		label: 'Open in Theater',
		icon: 'interactive_space',
		group: 'open',
		otherWayTo: 'play',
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

function askVerbs(context: FileVerbsContext): Verb[] {
	const { isAdmin, allLocked = false, handlers } = context;
	const asking = handlers.ask;
	if (isAdmin || allLocked || !asking) return [];
	return [askVerb(asking)];
}

function hideVerbs(context: FileVerbsContext): Verb[] {
	const { showingHidden, allHidden = false, someHidden = false } = context;
	const { allLocked = false, handlers } = context;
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
		if (someHidden && !unhides && handlers.unhide)
			verbs.push({
				id: 'unhide',
				label: 'Unhide',
				icon: 'visibility',
				group: 'share',
				run: handlers.unhide
			});
	}
	return verbs;
}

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

function editable(subject: FileVerbsContext['subject'], count: number): boolean {
	return count === 1 && !!subject && subject.media_type !== 'gif';
}

export function withoutVerbs(verbs: readonly Verb[], gone: readonly string[]): Verb[] {
	if (gone.length === 0) return [...verbs];
	return verbs.flatMap((verb) => {
		if (gone.includes(verb.id)) return [];
		if (verb.children === undefined) return [verb];
		const children = withoutVerbs(verb.children, gone);
		return children.length > 0 ? [{ ...verb, children }] : [];
	});
}
