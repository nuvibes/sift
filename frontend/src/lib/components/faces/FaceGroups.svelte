<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { pileHref } from '$lib/organize/addresses';
	import {
		fingerprintOffers,
		fingerprintQuestion,
		type FingerprintOffer
	} from '$lib/people/fingerprint-offers';
	import { NamesakeQuestion, type FromFingerprints } from '$lib/people/namesakes.svelte';
	import NamesakeDialog from './NamesakeDialog.svelte';
	import { goto } from '$app/navigation';
	import { pageOf } from '$lib/entity/related.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { untrack } from 'svelte';
	import type { Attachment } from 'svelte/attachments';
	/*
	 * The piles of faces nobody named, and the discarded ones: one list under two statuses. Naming
	 * a pile is one question for many sightings; Discard is not a delete. Every number is the
	 * server's.
	 */
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import { onDestroy } from 'svelte';
	import { page as address } from '$app/state';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import CardWall from '$lib/components/organize/CardWall.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import Answers, { type Answer } from '$lib/components/organize/Answers.svelte';
	import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
	import ReferenceCount from '$lib/components/faces/ReferenceCount.svelte';
	import {
		ActionBar,
		ConfirmDialog,
		ContextMenu,
		Empty,
		PickMenu,
		Problem,
		Selection,
		Skeleton,
		TileGesture,
		VerbButtons,
		VerbMenuItems,
		VerbMore
	} from '$lib/components/common';
	import { pileVerbs } from '$lib/components/faces/verbs';
	import { deleteGroupsAsks, discardGroupsAsks } from '$lib/components/faces/group-questions';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { barShape, type PickChoice, type PickPage } from '$lib/components/common/verbs';
	import { people } from '$lib/people/people.svelte';
	import { personRow } from '$lib/people/person-row';
	import { announceSkipped } from '$lib/library/bulk';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { decided } from '$lib/organize/organize.svelte';
	import {
		CROPS_ON_A_CARD,
		ignoreGroup,
		faceGroups,
		nameFaces,
		pileTrackIds,
		PILES_PER_PAGE,
		referenceStrengths,
		removeFaces,
		restoreGroup,
		type FaceGroup,
		type PileStatus,
		type ReferenceStrengths
	} from '$lib/people/faces.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		status: PileStatus;
		onpaging?: OnPaging;
		/**
		 * Groups read by a host (the review list); this draws them and asks the host to re-read.
		 */
		supplied?: FaceGroup[] | null;
		onreload?: () => Promise<void> | void;
		/** The host draws one empty state for its whole list. */
		quiet?: boolean;
		/** The tab this wall is on, carried into the group screen (`pileHref`). */
		tab?: string;
		measure?: Attachment<HTMLElement>;
	}

	let {
		status,
		onpaging,
		supplied = null,
		onreload,
		quiet = false,
		tab,
		measure
	}: Props = $props();

	const handed = $derived(supplied !== null);

	$effect(() => {
		// A handed list's pager is the host's.
		if (!handed) onpaging?.(paging.asPager(groups.length, total, 'groups'));
	});
	onDestroy(() => onpaging?.(null));

	let fetched = $state<FaceGroup[]>([]);
	const groups = $derived(supplied ?? fetched);
	let loading = $state(true);
	let failed = $state(false);

	/* Paged by whole rows of the window, like every wall. */
	const paging = new CardPaging(PILES_PER_PAGE, 'faces.groups');
	let total = $state(0);
	let busy = $state(false);
	/*
	 * The groups the open question is about, whichever menu or bar it was pressed on. Deleting has
	 * its own dialog: a reversible sentence must not confirm a permanent act.
	 */
	let asking = $state<FaceGroup[]>([]);
	let confirmOpen = $state(false);
	let removeOpen = $state(false);
	let aimed = $state<string | null>(null);
	/* Read once for the screen, not per keystroke. */
	let strengths = $state<ReferenceStrengths | null>(null);

	/*
	 * A page of the library's people from the server, with `total`, so a match past the wall is
	 * found.
	 */
	async function askPeople(typed: string): Promise<PickPage> {
		const asked = await people.choices(typed);
		return {
			choices: asked.items.map(personRow),
			more: Math.max(0, asked.total - asked.items.length)
		};
	}

	/* Where this wall was left, in the address (`$lib/grid/anchor`); `path` is captured once. */
	const path = address.url.pathname;
	let arriving = true;

	/** Through `land`, in the same step as the rows (`CardPaging.land`). */
	function settle(at: number, first: string | null | undefined) {
		paging.land(at);
		rememberAnchor(address.url, path, first, at);
	}

	/* Ours, or the host's re-read, which brings the counts back into step. */
	async function load() {
		if (handed) {
			await onreload?.();
			return;
		}
		failed = false;
		let overtaken = false;
		try {
			const asked = status;
			const page = await paging.fill(
				asked,
				() => fetched,
				(query) => {
					loading = true;
					return faceGroups(asked, query);
				},
				(answer) => ({ rows: answer.groups, total: answer.total, offset: answer.offset })
			);
			if (page === null) {
				overtaken = true;
				return;
			}
			fetched = page.rows;
			total = page.total;
			settle(page.offset, fetched[0]?.id);
		} catch {
			failed = true;
		} finally {
			if (!overtaken) loading = false;
		}
	}

	/* A new status starts at the top. */
	$effect(() => {
		void status;
		untrack(() => {
			paging.offset = 0;
		});
	});

	/* `paging.size` too: a taller window holds more rows. */
	$effect(() => {
		void status;
		void paging.offset;
		void paging.size;
		// A handed list is read by its host.
		if (handed) return;
		if (arriving) {
			arriving = false;
			// UNTRACKED: this effect's own answer writes the address.
			paging.arrive(untrack(() => anchorIn(address.url)));
		}
		/* UNTRACKED: tracked, `land` clearing the anchor would ask again. */
		untrack(() => void load());
	});

	/*
	 * Watching `loaded` alone: watching `loading` too loops as fast as the machine can go on a
	 * refusal.
	 */
	$effect(() => {
		const stale = !people.loaded;
		untrack(() => {
			if (stale && !people.loading) void people.load();
		});
	});

	$effect(() => {
		if (!strengths) {
			void referenceStrengths()
				.then((found) => (strengths = found))
				.catch(() => (strengths = null));
		}
	});

	/*
	 * Groups that look like somebody in a fingerprints file, asked about while that is off; open
	 * tab only.
	 */
	let offers = $state<Map<string, FingerprintOffer>>(new Map());
	let madeHere = $state<Map<string, FromFingerprints>>(new Map());
	const namesakes = new NamesakeQuestion();

	async function readOffers() {
		offers = status === 'open' ? await fingerprintOffers() : new Map();
	}

	$effect(() => {
		void status;
		untrack(() => void readOffers());
	});

	/* A share moving changes every pile's size; a handed list is reloaded by its host. */
	reloadOnLibraryChange(() => {
		void readOffers();
		if (!handed) void load();
	});

	async function makeFromFingerprints(group: FaceGroup, offer: FingerprintOffer) {
		busy = true;
		try {
			const made = await namesakes.create(offer.entry_id, offer.name);
			if (!made) return;
			madeHere = new Map(madeHere).set(group.id, made);
			const who = thing('person', made.id, made.name);
			toasts.show(made.joined ? ['Added these faces to ', who] : [who, ' is now in People'], {
				tone: 'success'
			});
		} catch {
			toasts.show("That person couldn't be created", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	/**
	 * Naming a pile confirms every face in it as that person, in one write (`/faces/name`,
	 * `whole_group`); a vaulted face is skipped and counted.
	 */
	async function name(group: FaceGroup, personId: string) {
		busy = true;
		try {
			const named = await nameFaces(
				group.faces.map((face) => face.track_id),
				{ personId },
				true
			);
			await load();
			announceSkipped(named, 'face');
		} catch {
			toasts.show("Those faces couldn't be named", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	/**
	 * Create and pick, as every picker does; the picker offers create only when no row has the
	 * name.
	 */
	async function makePerson(named: string): Promise<PickChoice> {
		const made = await people.create(named);
		return { id: made.id, name: made.name };
	}

	/*
	 * The shared selection gesture: a long press starts it, and clicks are caught on the way DOWN.
	 */
	const selection = new Selection();
	const selecting = $derived(selection.count > 0);
	const gesture = new TileGesture(selection, () => groups.map((group) => group.id));
	const picked = $derived(selection.ordered(groups.map((group) => group.id)));

	/*
	 * Both answers always built, one dimmed, so the bar keeps its shape; naming points at the card.
	 */
	const menuIds = $derived(aimed ? [aimed] : picked);
	const one = $derived(menuIds.length === 1);
	const verbs = $derived(
		pileVerbs({
			nameElsewhere: 'Name a group from its card',
			setAside: askToDiscard,
			restore: (ids) => void restoreAll(ids),
			remove: askToRemove
		}).map((verb) => {
			if (verb.id === 'set-aside') {
				return {
					...verb,
					label: 'Discard',
					disabled: busy || status !== 'open',
					why: one ? 'This group is already discarded' : 'These groups are already discarded'
				};
			}
			if (verb.id === 'restore') {
				return {
					...verb,
					disabled: busy || status !== 'ignored',
					why: one ? "This group isn't discarded" : "These groups aren't discarded"
				};
			}
			return { ...verb, disabled: verb.disabled || busy };
		})
	);
	const shape = $derived(barShape(verbs));

	/* Right-clicking a group that is not picked picks it. */
	function aimAt(groupId: string) {
		aimed = selection.has(groupId) ? null : groupId;
	}

	/* A page turn or a new tab lets go of the selection. */
	$effect(() => {
		void status;
		void paging.offset;
		selection.clear();
	});

	function pressed(group: FaceGroup, event: MouseEvent) {
		gesture.clicked(group.id, event);
	}

	function onEscape(event: KeyboardEvent) {
		// Picks only (`TileGesture.undoKeys`); no data.
		if (gesture.undoKeys(event)) {
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (event.key !== 'Escape') return;
		if (gesture.escaped(event)) event.stopPropagation();
	}

	async function restoreAll(ids: string[]) {
		if (ids.length === 0 || busy) return;
		busy = true;
		try {
			for (const id of ids) await restoreGroup(id);
			selection.clear();
			await load();
		} catch {
			toasts.show(
				ids.length === 1 ? "That group couldn't be restored" : "Those groups couldn't be restored",
				{ tone: 'error' }
			);
		} finally {
			busy = false;
		}
	}

	async function discard(chosen: FaceGroup[]) {
		if (chosen.length === 0 || busy) return;
		busy = true;
		const decisions: string[] = [];
		try {
			for (const group of chosen) decisions.push((await ignoreGroup(group.id)).decision_id);
			selection.clear();
		} catch {
			toasts.show(
				chosen.length === 1
					? "That group couldn't be discarded"
					: "Those groups couldn't all be discarded",
				{ tone: 'error' }
			);
		}
		// Undoable, those that went before a refusal included; permanent means no scan raises them.
		if (decisions.length > 0) {
			decided(
				decisions.length === 1
					? 'That group is discarded'
					: `Those ${counted(decisions.length)} groups are discarded`,
				decisions,
				{ after: load }
			);
			await load();
		}
		busy = false;
	}

	async function bringBack(group: FaceGroup) {
		try {
			await restoreGroup(group.id);
			await load();
		} catch {
			toasts.show("That group couldn't be restored", { tone: 'error' });
		}
	}

	const handedOver = (ids: string[]) => groups.filter((group) => ids.includes(group.id));

	function askToDiscard(ids: string[]) {
		asking = handedOver(ids);
		confirmOpen = true;
	}

	function askToRemove(ids: string[]) {
		asking = handedOver(ids);
		removeOpen = true;
	}

	/* Who the one group asked about looks like; nobody for several. */
	const looksLike = $derived(asking.length === 1 ? offers.get(asking[0].id)?.name : undefined);
	const discarding = $derived(discardGroupsAsks(asking.length, looksLike));
	const deleting = $derived(
		deleteGroupsAsks(
			asking.length,
			asking.reduce((sum, group) => sum + group.size, 0),
			looksLike
		)
	);

	/** The most faces one request may name (the server's `MAX_FACES_PER_DECISION`). */
	const FACES_A_REQUEST = 500;

	/** Forget every face in these groups, the ones past each card's few included; no file is touched. */
	async function removeAll(chosen: FaceGroup[]) {
		if (chosen.length === 0 || busy) return;
		busy = true;
		try {
			const tracks: string[] = [];
			for (const group of chosen) {
				tracks.push(
					...(group.size > group.faces.length
						? await pileTrackIds(group.id)
						: group.faces.map((face) => face.track_id))
				);
			}
			for (let at = 0; at < tracks.length; at += FACES_A_REQUEST) {
				announceSkipped(await removeFaces(tracks.slice(at, at + FACES_A_REQUEST)), 'face');
			}
			// No Undo: the server records no decision for a removal.
			decided(tracks.length === 1 ? 'That face is deleted' : 'Those faces are deleted', null, {
				after: load
			});
			selection.clear();
			await load();
		} catch {
			toasts.show("Those faces couldn't be deleted", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	function faceCount(group: FaceGroup): string {
		return group.size === 1 ? '1 face' : `${counted(group.size)} faces`;
	}

	function groupSays(group: FaceGroup): string {
		if (status !== 'open') return faceCount(group);
		return group.size === 1
			? 'One face, waiting for a name'
			: `${counted(group.size)} faces look like one person`;
	}

	/* The declared pile verbs behind the chevron, each asking its own confirmation. */
	function rarer(group: FaceGroup): Answer[] {
		return pileVerbs({
			setAside: askToDiscard,
			remove: askToRemove
		}).map((verb) => ({
			label: verb.label,
			icon: verb.icon,
			filled: verb.filled,
			destructive: verb.destructive,
			run: () => verb.run?.([group.id])
		}));
	}
</script>

<svelte:window onkeydown={onEscape} />

<!-- The shared bar every wall of tiles uses; the count is of piles. -->
<ActionBar count={picked.length} noun="group" onclear={() => selection.clear()}>
	{#snippet actions()}
		<!-- The same bar on both tabs; naming dimmed and pointing at the card. -->
		<VerbButtons verbs={shape.named} ids={picked} />
	{/snippet}
	{#snippet overflow()}
		<VerbMore verbs={shape.rest} ids={picked} noun="group" door={shape.door} />
	{/snippet}
</ActionBar>

<!-- Only while nothing is on screen: a reload keeps what is drawn. -->
{#if !handed && loading && groups.length === 0}
	<Skeleton lines={3} />
{:else if failed}
	<Problem message="Those groups couldn't be loaded." />
{:else if groups.length === 0 && quiet}
	<!-- Nothing: the host draws one empty state for the whole list. -->
{:else if groups.length === 0}
	<Empty scope="block">
		{status === 'open'
			? "No faces are waiting for a name. Sift groups faces it doesn't recognize here, so you name a person one time instead of in every file."
			: 'Nothing has been discarded. Groups you discard stay listed here, and you can restore them.'}
	</Empty>
{:else}
	<CardWall cards={handed ? measure : paging.cards}>
		{#each groups as group (group.id)}
			{@const offer = status === 'open' ? offers.get(group.id) : undefined}
			{@const made = madeHere.get(group.id)}
			<li>
				<!-- `DecisionCard`'s shape: the crops, "Who is this?", the answers. -->
				{#snippet asked()}
					{#if made?.joined}
						Added these faces to <a href={pageOf('person', made.id)}>{made.name}</a>
					{:else if made}
						<a href={pageOf('person', made.id)}>{made.name}</a> is now in People
					{:else if offer}
						{fingerprintQuestion(offer)}
					{:else}
						Who is this?
					{/if}
				{/snippet}
				{#snippet said()}{groupSays(group)}{/snippet}
				{#snippet answered()}
					{#if made}
						<!-- Answered: the link in the question is the way on. -->
					{:else if offer}
						<Answers
							yes={{
								label: 'Create a person',
								icon: 'add',
								run: () => void makeFromFingerprints(group, offer)
							}}
							rest={[
								{
									label: 'Open this group',
									icon: 'arrow_forward',
									run: () => void goto(pileHref(group, tab))
								},
								...rarer(group)
							]}
							about="this group"
							disabled={momentary(busy)}
						/>
					{:else if status === 'open'}
						<Answers
							yes={{
								label: 'Add as person',
								icon: 'person_add',
								menu: picker,
								menuLabel: 'Name this group',
								scrolls: false
							}}
							rest={rarer(group)}
							about="this group"
							disabled={momentary(busy)}
						/>
					{:else}
						<Answers
							yes={{ label: 'Restore', icon: 'history', run: () => void bringBack(group) }}
							about="this group"
							disabled={momentary(busy)}
						/>
					{/if}
				{/snippet}
				<!--
				`PickMenu` behind the button, portalled, so a right-click there reaches the
				browser's own menu.
				-->
				{#snippet picker()}
					<PickMenu
						label="Add as person"
						icon="person_add"
						kind="person"
						plural="people"
						inline
						ask={askPeople}
						onpick={(choice) => void name(group, choice.id)}
						oncreate={makePerson}
					>
						{#snippet hint(choice)}
							<ReferenceCount personId={choice.id} {strengths} />
						{/snippet}
					</PickMenu>
				{/snippet}
				<!--
				The thumbnails link into the whole pile, Discarded too; the menu answers anywhere on
				the card.
				-->
				<ContextMenu
					label="Actions for this group"
					triggerClass="group-trigger"
					onOpenChange={(isOpen) => {
						if (!isOpen && aimed === group.id) aimed = null;
					}}
				>
					<DecisionCard
						question={status === 'open' ? asked : undefined}
						detail={said}
						answers={answered}
						opens={pileHref(group, tab)}
					>
						<FaceCovers
							faces={group.faces}
							most={CROPS_ON_A_CARD}
							href={pileHref(group, tab)}
							label="Open this group"
							picked={selection.has(group.id) || aimed === group.id}
							oncontextmenu={() => aimAt(group.id)}
							onpointerdown={(event) => gesture.pressStart(group.id, event)}
							onpointerup={() => gesture.pressEnd()}
							onclickcapture={(event) => pressed(group, event)}
							sweepId={group.id}
						/>
					</DecisionCard>

					{#snippet items()}
						<VerbMenuItems ids={menuIds} {verbs} />
					{/snippet}
				</ContextMenu>
			</li>
		{/each}
	</CardWall>
{/if}

<NamesakeDialog question={namesakes} />

<ConfirmDialog
	bind:open={confirmOpen}
	{...discarding}
	confirmLabel="Discard"
	onconfirm={() => void discard(asking)}
/>

<ConfirmDialog
	bind:open={removeOpen}
	{...deleting}
	confirmLabel="Delete"
	onconfirm={() => void removeAll(asking)}
/>

<style>
	/* No box of its own, as `DataRow`'s `.row-trigger`. */
	:global(.group-trigger) {
		display: contents;
	}
</style>
