<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'FileVerbs',
		category: 'composition',
		role: 'the host behind every surface that shows files: the verbs and the sheets that ask before they write',
		basis: 'own'
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { counted as grouped } from '$lib/entity/entity-counts';
	import type { components } from '$lib/api/schema';
	/* NOT ON THE GALLERY: this draws no element of its own. */
	/* WHY NOT BITS-UI: not a control. */
	import { goto } from '$app/navigation';
	import { likeWall } from '$lib/search/like';
	import { openAsset } from '$lib/player/asset-view';
	import { showing } from '$lib/theater/wall.svelte';
	import { handedFiles } from '$lib/theater/plays';
	import { thing } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { vaultPrompt } from '$lib/shell/vault.svelte';
	import { enrichFiles, lookUpSongs } from '$lib/entity/enrich-many.svelte';
	import { loadRunNowGroups, runNow, runNowGroups } from '$lib/jobs/run-now.svelte';
	import {
		enrichBoxes,
		enrichmentOf,
		lastEnriched,
		loadEnrichBoxes,
		loadSongLookup,
		refusedOutside,
		songLookup,
		sayKeptLocal,
		setKeptLocal
	} from '$lib/entity/enrichment.svelte';
	import FileMatches from '$lib/components/organize/FileMatches.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { keptFromSwaps, setKeptFromSwaps } from '$lib/components/swap/swap';
	import { FOLDERS_UNREAD } from '$lib/library/destinations.svelte';
	import { movable } from '$lib/library/movable.svelte';
	import { askOrganize, type OrganizeAsk } from '$lib/organize/copies';
	import { decided } from '$lib/organize/organize.svelte';
	import { tags as tagStore } from '$lib/entity/tags.svelte';
	import { collections as collectionStore } from '$lib/library/collections.svelte';
	import { photoSets as photoSetStore } from '$lib/library/photo-sets.svelte';
	import { songs as songStore } from '$lib/entity/songs.svelte';
	import { saidOff } from '$lib/people/off-files';
	import { people as peopleStore, sites as siteStore } from '$lib/people/people.svelte';
	import {
		AssetActions,
		type Actionable,
		type DeleteMode,
		type PutOnHow,
		type Surroundings
	} from '$lib/grid/actions.svelte';
	import {
		fileVerbs,
		menuVerbs,
		type FileVerbHandlers,
		type Verb,
		type VerbId
	} from '$lib/grid/verbs';
	import {
		landedOf,
		lettingGo,
		lettingGoOn,
		typedChoice,
		type OnAlready,
		type PickChoice,
		type PickLanded,
		type PickPage
	} from '$lib/components/common/verbs';
	import { EverythingActions } from '$lib/grid/everything-actions.svelte';
	import { overEverything } from '$lib/grid/whole-verbs';
	import type { WallPicks } from '$lib/grid/wall-picks.svelte';
	import type { Everything } from '$lib/library/kept-selection.svelte';
	import { announceSkipped, type BulkWriteDone } from '$lib/library/bulk';
	import type { FilesAdded } from '$lib/library/files-added';
	import { libraryChanges, WalkingPace, whenChanged } from '$lib/library/changes.svelte';
	import { pickRow, type Drawable } from '$lib/entity/entity-picture';
	import { personRow } from '$lib/people/person-row';
	import { siteRow } from '$lib/entity/site-row';
	import { saveActionIcon, saveActionLabel } from '$lib/capture/copy-out';
	import { showFile } from '$lib/grid/show-file';
	import MoveDialog from '$lib/components/MoveDialog.svelte';
	import PersonOffFiles from '$lib/components/PersonOffFiles.svelte';
	import BatchRename from '$lib/organize/BatchRename.svelte';
	import CompressDialog from '$lib/components/CompressDialog.svelte';
	import EditDialog from '$lib/components/EditDialog.svelte';
	import { api } from '$lib/api/client';
	import type { EditableAsset } from '$lib/edit/edit.svelte';
	import DeleteDialog from '$lib/components/DeleteDialog.svelte';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import { swapAsk } from '$lib/swap/ask.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import type { Snippet } from 'svelte';

	interface Props<Item extends Actionable> {
		items: readonly Item[];
		around: Omit<Surroundings<Item>, 'lookup'> & { lookup?: (id: string) => Item | undefined };
		showingHidden?: boolean;
		pinnable?: boolean;
		mediaOf?: (id: string) => string | undefined;
		organizing?: OrganizeAsk;
		picks?: WallPicks;
		children: Snippet<
			[
				{
					bar: (ids: string[], whole?: Everything | null) => Verb[];
					menu: (ids: string[], subjectId?: string, whole?: Everything | null) => Verb[];
					named: (verb: VerbId, ids: string[], subjectId?: string) => Verb | undefined;
					actions: AssetActions<Item>;
				}
			]
		>;
	}

	let {
		items,
		around,
		showingHidden = false,
		pinnable = false,
		mediaOf,
		organizing,
		picks,
		children
	}: Props<Actionable> = $props();

	function playInTurn(ids: string[]): void {
		const among = ids.flatMap((id) => {
			const held = lookup(id);
			if (held?.concealed) return [];
			const media = held?.media_type ?? mediaOf?.(id);
			return [{ id, runs: media === 'video' || media === 'gif' }];
		});
		if (among.length === 0) return;
		openAsset(among[0].id, among);
		around.selection.clear();
	}

	function openInTheater(ids: string[]): void {
		const among = around.selection.asPicked(ids).filter((id) => !lookup(id)?.concealed);
		if (among.length === 0) return;
		showing.hand(handedFiles(among));
		around.selection.clear();
		void goto('/theater');
	}

	function nameOfOne(ids: readonly string[]): string | null {
		const held = ids.length === 1 ? lookup(ids[0]) : undefined;
		return held && !held.concealed ? held.original_filename || null : null;
	}

	const lookup = (id: string) => around.lookup?.(id) ?? items.find((one) => one.id === id);
	const actions = new AssetActions<Actionable>({
		lookup,
		get selection() {
			return around.selection;
		},
		setState: (id, state, keep) => around.setState?.(id, state, keep),
		forget: (id) => around.forget?.(id),
		forgetMany: (ids) =>
			around.forgetMany ? around.forgetMany(ids) : ids.forEach((id) => around.forget?.(id)),
		refresh: () => around.refresh?.(),
		stillBelongs: (item) => around.stillBelongs?.(item) ?? true,
		showingHidden: () => around.showingHidden?.() ?? false
	});

	const overAll = $derived(picks && new EverythingActions(picks));

	$effect(() => {
		if (session.isAdmin) void movable.ensure();
	});

	let unorganizable = $state<Record<string, boolean>>({});
	const organizeAsked = new Set<string>();
	whenChanged(libraryChanges, new WalkingPace(() => organizeAsked.clear()));

	function askAboutOrganizing(id: string | undefined): void {
		if (!session.isAdmin || id === undefined || organizeAsked.has(id)) return;
		organizeAsked.add(id);
		const asked = organizing?.id === id ? organizing : askOrganize(id);
		void asked.read.then((answer) => {
			unorganizable[id] = answer?.can_organize === false;
		});
	}

	let acting = $state<string[]>([]);
	let actingWhole = $state.raw<Everything | null>(null);
	let actingName = $state<string | null>(null);
	let moveOpen = $state(false);
	let renameOpen = $state(false);
	let renaming = $state<string[]>([]);
	let compressOpen = $state(false);
	let editOpen = $state(false);
	let personOff = $state<PersonOffFiles>();
	let editMode = $state<'trim' | 'gif'>('trim');
	let editing = $state<EditableAsset | null>(null);
	let deleting = $state<string[]>([]);
	let deletingWhole = $state.raw<Everything | null>(null);
	let deletingName = $state<string | null>(null);
	let deleteOpen = $state(false);
	let sharing = $state<ShareTarget[]>([]);
	let shareOpen = $state(false);
	const tagRow = (tag: Drawable) => pickRow('tag', tag);
	const collectionRow = (one: Drawable) => pickRow('collection', one);
	const photoSetRow = (set: Drawable) => pickRow('photo_set', set);
	const songRow = (one: Drawable) => pickRow('song', one);

	type MembershipsAnswer = components['schemas']['Memberships'];
	type MembershipList = components['schemas']['Membership'];

	const MOST_PER_ASK = 500;

	const NOTHING_ON: MembershipsAnswer = {
		people: { all: [], some: [] },
		sites: { all: [], some: [] },
		collections: { all: [], some: [] },
		photo_sets: { all: [], some: [] },
		tags: { all: [], some: [] },
		songs: { all: [], some: [] },
		favorite: 'none'
	};

	let askedAbout = '';
	let asked: Promise<MembershipsAnswer> | null = null;

	function membershipsOf(ids: string[]): Promise<MembershipsAnswer> {
		const key = ids.join(',');
		if (asked && askedAbout === key) return asked;
		askedAbout = key;
		asked = fetchMemberships(ids);
		return asked;
	}

	function membershipsMoved(): void {
		asked = null;
		askedAbout = '';
	}

	async function fetchMemberships(ids: string[]): Promise<MembershipsAnswer> {
		if (ids.length === 0) return NOTHING_ON;
		try {
			const pages: MembershipsAnswer[] = [];
			for (let start = 0; start < ids.length; start += MOST_PER_ASK) {
				pages.push(
					await api.post<MembershipsAnswer>('/assets/memberships', {
						body: { asset_ids: ids.slice(start, start + MOST_PER_ASK) }
					})
				);
			}
			return pages.length === 1 ? pages[0] : joinAnswers(pages);
		} catch {
			return NOTHING_ON;
		}
	}

	const NONE: MembershipList = { all: [], some: [] };

	function joinAnswers(pages: MembershipsAnswer[]): MembershipsAnswer {
		const join = (
			kind: (page: MembershipsAnswer) => MembershipList | null | undefined
		): MembershipList => {
			const of = (page: MembershipsAnswer): MembershipList => kind(page) ?? NONE;
			const all = pages
				.map(of)
				.reduce<string[]>(
					(kept, part) => kept.filter((id) => part.all.includes(id)),
					[...of(pages[0]).all]
				);
			const seen = new Set(pages.flatMap((page) => [...of(page).all, ...of(page).some]));
			for (const id of all) seen.delete(id);
			return { all, some: [...seen] };
		};
		const hearts = new Set(pages.map((page) => page.favorite));
		return {
			people: join((page) => page.people),
			sites: join((page) => page.sites),
			collections: join((page) => page.collections),
			photo_sets: join((page) => page.photo_sets),
			tags: join((page) => page.tags),
			songs: join((page) => page.songs),
			favorite: hearts.size === 1 ? [...hearts][0] : 'some'
		};
	}

	function onAlready(asked: MembershipList | null | undefined): Record<string, OnAlready> {
		const list = asked ?? NONE;
		const marks: Record<string, OnAlready> = {};
		for (const id of list.all) marks[id] = 'all';
		for (const id of list.some) marks[id] = 'some';
		return marks;
	}

	const TAKEN_OFF: Record<
		string,
		{ wall: string; lead: (files: string, single: boolean) => string }
	> = {
		tag: {
			wall: '/tags',
			lead: (files, single) => `${files} ${single ? 'is' : 'are'} no longer tagged`
		},
		collection: {
			wall: '/collections',
			lead: (files, single) => `${files} ${single ? 'was' : 'were'} removed from the Collection`
		},
		site: {
			wall: '/sites',
			lead: (files, single) => `${files} ${single ? 'was' : 'were'} removed from the Site`
		},
		photo_set: {
			wall: '/photo-sets',
			lead: (files, single) => `${files} ${single ? 'was' : 'were'} removed from the Photo Set`
		},
		song: {
			wall: '/songs',
			lead: (files, single) => `${files} ${single ? 'was' : 'were'} removed from the Song`
		}
	};

	function cameOff(
		ids: string[],
		choice: PickChoice,
		kind: string,
		done: FilesAdded,
		receipts: readonly string[] = []
	): void {
		membershipsMoved();
		libraryChanges.changed();
		const off = done.changed;
		if (off > 0) {
			const one = TAKEN_OFF[kind];
			const href = `${one.wall}/${encodeURIComponent(choice.id)}`;
			const alone = ids.length === 1;
			const name = alone ? lookup(ids[0])?.original_filename : done.only?.name;
			const which = name ? [thing('asset', alone ? ids[0] : done.only!.id, name)] : [];
			const single = alone ? 'The file' : 'One file';
			const files = name ? '' : off === 1 ? single : `${grouped(off)} files`;
			const words = [
				...which,
				`${one.lead(files, off === 1)} `,
				{ text: choice.name, kind, id: choice.id, href }
			];
			if (receipts.length > 0)
				decided(words, receipts, {
					after: () => {
						membershipsMoved();
						libraryChanges.changed();
					}
				});
			else toasts.show(words, { tone: 'success' });
		}
		announceSkipped(done, kind === 'photo_set' ? 'picture' : 'file');
	}

	async function takeOff<Done extends BulkWriteDone>(
		ids: string[],
		choice: PickChoice,
		kind: string,
		write: () => Promise<Done | null>,
		say: (done: Done) => void = (done) => cameOff(ids, choice, kind, done)
	): Promise<PickLanded> {
		if (ids.length === 0) return 'refused';
		try {
			const done = await write();
			if (done === null) return 'refused';
			say(done);
			return landedOf(done, ids.length);
		} catch (error) {
			const words = ["Sift couldn't remove ", thing(kind, choice.id, choice.name), '. Try again.'];
			toasts.show(words, { tone: 'error', failure: error });
			return 'refused';
		}
	}

	async function wentOn(
		ids: string[],
		run: (how: PutOnHow) => Promise<BulkWriteDone | null>
	): Promise<PickLanded> {
		membershipsMoved();
		const done = await run({ keepSelection: true, undone: membershipsMoved });
		membershipsMoved();
		return landedOf(done, ids.length);
	}

	function pageOf<T>(asked: { items: T[]; total: number }, row: (one: T) => PickChoice): PickPage {
		return { choices: asked.items.map(row), more: Math.max(0, asked.total - asked.items.length) };
	}

	const places: Pick<
		FileVerbHandlers,
		'tag' | 'assign' | 'site' | 'collect' | 'photoSet' | 'song'
	> = lettingGo(
		{
			tag: {
				kind: 'tag',
				plural: 'Tags',
				ask: async (typed) => pageOf(await tagStore.choices(typed), tagRow),
				already: async (ids) => onAlready((await membershipsOf(ids)).tags),
				pick: (ids, choice) => wentOn(ids, (how) => actions.tag(ids, [choice], how)),
				unpick: (ids, choice) =>
					takeOff(ids, choice, 'tag', () => tagStore.assign(ids, [choice.id], false)),
				create: (name: string) => Promise.resolve(typedChoice(name))
			},
			assign: {
				kind: 'person',
				plural: 'People',
				ask: async (typed) => pageOf(await peopleStore.choices(typed), personRow),
				already: async (ids) => onAlready((await membershipsOf(ids)).people),
				pick: (ids, choice) => wentOn(ids, (how) => actions.assign(ids, [choice], how)),
				unpick: (ids, choice) =>
					takeOff(
						ids,
						choice,
						'person',
						async () =>
							(await personOff?.ask(ids, choice, nameOfOne(ids)))
								? peopleStore.assign(ids, [choice.id], false)
								: null,
						(done) => {
							membershipsMoved();
							saidOff(choice, done, membershipsMoved);
						}
					),
				create: (name: string) => Promise.resolve(typedChoice(name))
			},
			site: {
				kind: 'site',
				plural: 'Sites',
				ask: async (typed) => pageOf(await siteStore.choices(typed), siteRow),
				already: async (ids) => onAlready((await membershipsOf(ids)).sites),
				pick: (ids, choice) => wentOn(ids, (how) => actions.site(ids, [choice], how)),
				unpick: (ids, choice) =>
					takeOff(
						ids,
						choice,
						'site',
						() => peopleStore.filedUnder(ids, [choice.id], false),
						(done) => cameOff(ids, choice, 'site', done, done.decision_ids)
					),
				create: (name: string) => siteStore.create(name)
			},
			collect: {
				kind: 'collection',
				plural: 'Collections',
				ask: async (typed) => pageOf(await collectionStore.choices(typed), collectionRow),
				already: async (ids) => onAlready((await membershipsOf(ids)).collections),
				pick: (ids, choice) => wentOn(ids, (how) => actions.collect(ids, [choice], how)),
				unpick: (ids, choice) =>
					takeOff(ids, choice, 'collection', () => collectionStore.removeItems(choice.id, ids)),
				create: (name: string) => collectionStore.create(name)
			},
			photoSet: {
				kind: 'photo_set',
				plural: 'Photo Sets',
				ask: async (typed) => pageOf(await photoSetStore.choices(typed), photoSetRow),
				already: async (ids) => onAlready((await membershipsOf(ids)).photo_sets),
				pick: (ids, choice) => wentOn(ids, (how) => actions.photoSet(ids, [choice], how)),
				unpick: (ids, choice) =>
					takeOff(ids, choice, 'photo_set', () => photoSetStore.remove(choice.id, ids)),
				create: (name: string) => photoSetStore.create(name)
			},
			song: {
				kind: 'song',
				plural: 'Songs',
				ask: async (typed) => pageOf(await songStore.choices(typed), songRow),
				already: async (ids) => onAlready((await membershipsOf(ids)).songs),
				pick: (ids, choice) => wentOn(ids, (how) => actions.song(ids, [choice], how)),
				unpick: (ids, choice) =>
					takeOff(ids, choice, 'song', () => songStore.remove(choice.id, ids)),
				create: async (name: string) => {
					const made = await songStore.create(name);
					return { id: made.id, name: made.name };
				}
			}
		},
		() => around.selection.clear()
	);

	async function tagFirst(name: string): Promise<PickChoice> {
		const made = await tagStore.create(name);
		return { id: made.id, name: made.name };
	}

	async function askToMove(ids: string[], whole: Everything | null = null) {
		if (ids.length === 0 && !whole) return;
		acting = ids;
		actingWhole = whole;
		actingName = nameOfOne(ids);
		await movable.ensure();
		if (movable.foldersRead === 'failed') {
			toasts.show(FOLDERS_UNREAD, { tone: 'error' });
			return;
		}
		if (!movable.possible) return nowhereToMove();
		moveOpen = true;
		await movable.heard;
		if (moveOpen && !movable.possible) {
			moveOpen = false;
			nowhereToMove();
		}
	}

	function nowhereToMove(): void {
		toasts.show(
			"Sift can't move files because all of your library folders are read-only. Allow Sift to change files in at least one of them first.",
			{ tone: 'error' }
		);
	}

	function askToCompress(ids: string[]) {
		if (ids.length === 0) return;
		acting = ids;
		compressOpen = true;
	}

	function heldForEditing(id: string): EditableAsset | null {
		const held: object | undefined = lookup(id);
		const needs = ['media_type', 'width', 'height', 'duration_ms', 'filename', 'art', 'sprite'];
		return held && needs.every((field) => field in held) ? (held as EditableAsset) : null;
	}

	async function askToEdit(ids: string[], mode: 'trim' | 'gif' = 'trim') {
		const id = ids[0];
		if (!id) return;
		const held = heldForEditing(id);
		if (held) {
			editing = held;
			editMode = mode;
			editOpen = true;
		}
		try {
			const fresh = await api.get<EditableAsset>(`/assets/${encodeURIComponent(id)}`);
			if (held && (!editOpen || editing?.id !== id)) return;
			editing = fresh;
			editMode = mode;
			editOpen = true;
		} catch (error) {
			if (!held)
				toasts.show("Sift couldn't open this file to edit", { tone: 'error', failure: error });
		}
	}

	function askToShare(ids: string[]) {
		sharing = actions.shareTargets(ids);
		if (sharing.length > 0) shareOpen = true;
	}

	function askToDelete(ids: string[], whole: Everything | null = null) {
		if (ids.length === 0 && !whole) return;
		deleting = ids;
		deletingWhole = whole;
		deletingName = nameOfOne(ids);
		deleteOpen = true;
	}

	let matching = $state('');
	let matchesOpen = $state(false);

	let enrichment = $state<
		Record<
			string,
			{ keptLocal: boolean; refused: boolean; why?: string; note?: string; keptOut?: boolean }
		>
	>({});
	const enrichmentAsked = new Set<string>();

	function askAboutEnrichment(id: string | undefined): void {
		if (id === undefined || enrichmentAsked.has(id)) return;
		enrichmentAsked.add(id);
		void enrichmentOf('asset', id).then((state) => {
			const { refused, why } = refusedOutside(state);
			enrichment[id] = {
				...enrichment[id],
				keptLocal: state?.kept_local ?? false,
				refused,
				...(why ? { why } : {}),
				note: lastEnriched(state) ?? undefined
			};
		});
		if (session.isAdmin)
			void keptFromSwaps('asset', id)
				.then((state) => {
					enrichment[id] = { ...enrichment[id], keptOut: state.kept_out_here };
				})
				.catch(() => {});
	}

	const done = (worked: Promise<boolean>) => lettingGoOn(worked, () => around.selection.clear());

	const handlers = {
		...places,
		favorite: (ids: string[]) => void actions.favorite(ids),
		rate: (ids: string[], rating: number | null) => void actions.rate(ids, rating),
		move: (ids: string[]) => void askToMove(ids),
		rename: (ids: string[]) => {
			renaming = ids;
			renameOpen = true;
		},
		compress: (ids: string[]) => askToCompress(ids),
		edit: (ids: string[]) => void askToEdit(ids),
		gif: (ids: string[]) => void askToEdit(ids, 'gif'),
		similar: (ids: string[]) => void goto(likeWall(ids[0])),
		play: (ids: string[]) => playInTurn(ids),
		theater: (ids: string[]) => openInTheater(ids),
		share: (ids: string[]) => askToShare(ids),
		ask: (ids: string[]) => {
			swapAsk.files(
				ids,
				(id) => nameOfOne([id]),
				() => around.selection.clear()
			);
		},
		hide: (ids: string[]) => void actions.hide(ids, !unhides(ids)),
		unhide: (ids: string[]) => void actions.hide(ids, false),
		unlock: () => vaultPrompt.ask(),
		save: (ids: string[]) => void actions.save(ids),
		link: (ids: string[]) => void actions.copyLink(ids[0]),
		explorer: (ids: string[]) => void showFile(ids[0]),
		autoEnrich: (ids: string[], box?: string) => {
			if (ids.length === 1 && enrichment[ids[0]]?.refused) {
				sayKeptLocal();
				return;
			}
			const name = ids.length === 1 ? (lookup(ids[0])?.original_filename ?? '') : '';
			done(
				enrichFiles(ids, { box: box ?? '', auto: true, name }).then((refused) => refused === null)
			);
		},
		enrich: (ids: string[]) => {
			if (ids.length === 1 && enrichment[ids[0]]?.refused) {
				sayKeptLocal();
				return;
			}
			if (ids.length === 1) {
				matching = ids[0];
				matchesOpen = true;
				return;
			}
			done(enrichFiles(ids).then((refused) => refused === null));
		},
		lookUpSongs: (ids: string[]) => done(lookUpSongs(ids)),
		lookUpSongsAgain: (ids: string[]) => done(lookUpSongs(ids, true)),
		keepLocal: (ids: string[], kept: boolean) => {
			const local = Promise.all(ids.map((id) => setKeptLocal('asset', id, kept))).then((states) => {
				for (const id of ids) enrichment[id] = { ...enrichment[id], keptLocal: kept };
				return states.every((state) => state !== null);
			});
			done(local);
		},
		keepFromSwaps: (ids: string[], kept: boolean) => {
			const out = Promise.all(ids.map((id) => setKeptFromSwaps('asset', id, kept))).then(
				(answers) => {
					for (const one of answers)
						enrichment[one.id] = { ...enrichment[one.id], keptOut: one.kept_out_here };
					toasts.show(kept ? 'Kept out of Swaps' : 'Allowed in Swaps again');
					return true;
				},
				(error: unknown) => {
					toasts.show("Sift couldn't change whether this stays out of Swaps. Try again.", {
						tone: 'error',
						failure: error
					});
					return false;
				}
			);
			done(out);
		},
		runNow: (ids: string[], run: string) => done(runNow(ids, run)),
		remove: (ids: string[]) => askToDelete(ids)
	};

	const pinHandler = $derived(
		pinnable ? { pin: (ids: string[], pinned: boolean) => void actions.pin(ids, pinned) } : {}
	);

	const onlyFavorites = $derived(around.stillBelongs?.({ favorite: false }) === false);

	function wholeHandlers(whole: Everything): Partial<FileVerbHandlers> {
		if (!overAll) return {};
		return {
			...overAll.handlers(
				whole,
				{ ...places, tag: { ...places.tag, create: tagFirst } },
				!onlyFavorites
			),
			...(pinnable ? { pin: (_ids, pinned) => void overAll.pin(whole, pinned) } : {}),
			hide: () => void overAll.hide(whole, !allInHidden(whole)),
			unhide: () => void overAll.hide(whole, false),
			move: () => void askToMove([], whole),
			remove: () => askToDelete([], whole)
		};
	}

	const saving = { label: saveActionLabel, icon: saveActionIcon };

	function unhides(ids: string[]): boolean {
		return showingHidden || (ids.length > 0 && ids.every((id) => lookup(id)?.hidden));
	}

	function allInHidden(whole: Everything): boolean {
		return showingHidden || whole.inHidden === 'all';
	}

	function allLocked(ids: string[]): boolean {
		return ids.length > 0 && ids.every((id) => lookup(id)?.concealed === true);
	}

	function allFavorited(ids: string[]): boolean {
		return ids.length > 0 && ids.every((id) => lookup(id)?.favorite);
	}

	function allArePinned(ids: string[]): boolean {
		return ids.length > 0 && ids.every((id) => lookup(id)?.pinned === true);
	}

	function sharedRating(ids: string[]): number | null {
		const first = lookup(ids[0])?.rating ?? null;
		return ids.every((id) => (lookup(id)?.rating ?? null) === first) ? first : null;
	}

	const factsOf = (ids: string[]) => ({
		count: ids.length,
		allFavorite: allFavorited(ids),
		allHidden: unhides(ids),
		someHidden: ids.some((id) => lookup(id)?.hidden && !lookup(id)?.concealed),
		handlers: { ...handlers, ...pinHandler } as FileVerbHandlers
	});

	function builtOver(whole: Everything): Verb[] {
		const facts = {
			...factsOf([]),
			count: whole.count,
			allFavorite: onlyFavorites,
			allHidden: allInHidden(whole),
			someHidden: whole.inHidden === 'some'
		};
		const verbs = built([], undefined, {
			...facts,
			handlers: { ...facts.handlers, ...wholeHandlers(whole) }
		});
		return picks ? overEverything(verbs, whole, () => picks.byId()) : verbs;
	}

	function built(ids: string[], subjectId?: string, facts = factsOf(ids)): Verb[] {
		const subject = subjectId ? lookup(subjectId) : null;
		askAboutEnrichment(ids.length === 1 ? ids[0] : undefined);
		askAboutOrganizing(ids.length === 1 ? ids[0] : undefined);
		const known = ids.length === 1 ? enrichment[ids[0]] : undefined;
		if (session.isAdmin) loadEnrichBoxes();
		if (session.isAdmin) loadSongLookup();
		if (session.isAdmin) loadRunNowGroups();
		const writable = movable.possible && !(ids.length === 1 && unorganizable[ids[0]]);
		return fileVerbs(
			{
				...facts,
				isAdmin: session.isAdmin,
				canSave: session.canSave,
				showingHidden,
				keptLocal: known?.keptLocal ?? false,
				keptFromSwaps: known?.keptOut ?? false,
				enrichRefused: known?.refused ?? false,
				...(known?.why ? { enrichWhy: known.why } : {}),
				enrichBoxes: enrichBoxes(),
				songLookup: songLookup(),
				runGroups: runNowGroups(),
				...(known?.note ? { lastEnriched: known.note } : {}),
				subject: subject
					? {
							media_type: subject.media_type,
							favorite: subject.favorite,
							pinned: subject.pinned ?? false,
							concealed: subject.concealed
						}
					: null,
				rating: sharedRating(ids),
				allLocked: allLocked(ids),
				allPinned: allArePinned(ids),
				canMove: writable,
				canCompress: writable
			},
			saving
		);
	}
</script>

{@render children({
	bar: (ids: string[], whole?: Everything | null) => (whole ? builtOver(whole) : built(ids)),
	menu: (ids: string[], subjectId?: string, whole?: Everything | null) =>
		menuVerbs(whole ? builtOver(whole) : built(ids, subjectId)),
	named: (verb: VerbId, ids: string[], subjectId?: string) =>
		built(ids, subjectId).find((one) => one.id === verb),
	actions
})}

<MoveDialog
	bind:open={moveOpen}
	count={actingWhole?.count ?? acting.length}
	name={actingName}
	folders={movable.folders}
	assetId={acting.length === 1 ? acting[0] : undefined}
	files={actingWhole ? { selection: actingWhole.asked } : { asset_ids: acting }}
	onconfirm={(folderId, locationId) =>
		void (actingWhole
			? overAll?.move(actingWhole, folderId)
			: actions.move(
					acting,
					folderId,
					locationId,
					movable.folders.find((one) => one.id === folderId)?.name
				))}
/>

<PersonOffFiles bind:this={personOff} />

<BatchRename bind:open={renameOpen} assetIds={renaming} />

<CompressDialog
	bind:open={compressOpen}
	assetIds={acting}
	onqueued={() => around.selection.clear()}
/>

{#if editing}
	<EditDialog
		bind:open={editOpen}
		asset={editing}
		mode={editMode}
		onqueued={() => around.selection.clear()}
	/>
{/if}

<DeleteDialog
	bind:open={deleteOpen}
	count={deletingWhole?.count ?? deleting.length}
	name={deletingName}
	ids={deleting}
	whole={deletingWhole}
	canDeleteFromDisk={session.isAdmin}
	unavailableReason="Only admins can delete files from disk."
	onconfirm={(mode: DeleteMode) =>
		void (deletingWhole ? overAll?.remove(deletingWhole, mode) : actions.remove(deleting, mode))}
/>

<ShareDialog bind:open={shareOpen} targets={sharing} onapplied={() => around.selection.clear()} />

{#if matching}
	<FileMatches
		bind:open={matchesOpen}
		assetId={matching}
		onapplied={() => around.selection.clear()}
	/>
{/if}
