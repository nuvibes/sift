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
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import PickMenu from '$lib/components/common/PickMenu.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import CardSkeleton from '$lib/components/common/CardSkeleton.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import VerbButtons from '$lib/components/common/VerbButtons.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import VerbMore from '$lib/components/common/VerbMore.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import { pileVerbs } from '$lib/components/faces/verbs';
	import { deleteGroupsAsks, discardGroupsAsks } from '$lib/components/faces/group-questions';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { barShape, type PickChoice, type PickPage } from '$lib/components/common/verbs';
	import { typedPerson, whoIs } from '$lib/people/typed-person';
	import { people } from '$lib/people/people.svelte';
	import { personRow } from '$lib/people/person-row';
	import { PickerStrengths } from '$lib/people/strengths.svelte';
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
		removeFaces,
		restoreGroup,
		type FaceGroup,
		type PileStatus
	} from '$lib/people/faces.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		status: PileStatus;
		onpaging?: OnPaging;
		supplied?: FaceGroup[] | null;
		onreload?: () => Promise<void> | void;
		quiet?: boolean;
		measure?: Attachment<HTMLElement>;
	}

	let { status, onpaging, supplied = null, onreload, quiet = false, measure }: Props = $props();

	const handed = $derived(supplied !== null);

	$effect(() => {
		if (!handed) onpaging?.(paging.asPager(groups.length, total, 'groups'));
	});
	onDestroy(() => onpaging?.(null));

	let fetched = $state<FaceGroup[]>([]);
	const groups = $derived(supplied ?? fetched);
	let loading = $state(true);
	let failed = $state(false);

	const paging = new CardPaging(PILES_PER_PAGE, 'faces.groups');
	let total = $state(0);
	let busy = $state(false);
	let asking = $state<FaceGroup[]>([]);
	let confirmOpen = $state(false);
	let removeOpen = $state(false);
	let aimed = $state<string | null>(null);
	const strengths = new PickerStrengths();

	async function askPeople(typed: string): Promise<PickPage> {
		const asking = people.choices(typed);
		void strengths.read();
		const asked = await asking;
		return {
			choices: asked.items.map(personRow),
			more: Math.max(0, asked.total - asked.items.length)
		};
	}

	const path = address.url.pathname;
	let arriving = true;

	function settle(at: number, first: string | null | undefined) {
		paging.land(at);
		rememberAnchor(address.url, path, first, at);
	}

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

	$effect(() => {
		void status;
		untrack(() => {
			paging.offset = 0;
		});
	});

	$effect(() => {
		void status;
		void paging.offset;
		void paging.size;
		if (handed) return;
		if (arriving) {
			arriving = false;
			paging.arrive(untrack(() => anchorIn(address.url)));
		}
		untrack(() => void load());
	});

	$effect(() => {
		const stale = !people.loaded;
		untrack(() => {
			if (stale && !people.loading) void people.load();
		});
	});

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
			toasts.show("Sift couldn't create that Person", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	async function name(group: FaceGroup, who: PickChoice) {
		busy = true;
		try {
			const named = await nameFaces(
				group.faces.map((face) => face.track_id),
				whoIs(who),
				true
			);
			await load();
			announceSkipped(named, 'face');
		} catch {
			toasts.show("Sift couldn't name those faces", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	function makePerson(named: string): Promise<PickChoice> {
		return Promise.resolve(typedPerson(named));
	}

	const selection = new Selection();
	const selecting = $derived(selection.count > 0);
	const gesture = new TileGesture(selection, () => groups.map((group) => group.id));
	const picked = $derived(selection.ordered(groups.map((group) => group.id)));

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
					why: one ? "You haven't discarded this group" : "These groups aren't discarded"
				};
			}
			return { ...verb, disabled: verb.disabled || busy };
		})
	);
	const shape = $derived(barShape(verbs));

	function aimAt(groupId: string) {
		aimed = selection.has(groupId) ? null : groupId;
	}

	$effect(() => {
		void status;
		void paging.offset;
		selection.clear();
	});

	function pressed(group: FaceGroup, event: MouseEvent) {
		gesture.clicked(group.id, event);
	}

	function onEscape(event: KeyboardEvent) {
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
				ids.length === 1
					? "Sift couldn't restore that group"
					: "Sift couldn't restore those groups",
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
					? "Sift couldn't discard that group"
					: "Those groups couldn't all be discarded",
				{ tone: 'error' }
			);
		}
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
			toasts.show("Sift couldn't restore that group", { tone: 'error' });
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

	const looksLike = $derived(asking.length === 1 ? offers.get(asking[0].id)?.name : undefined);
	const discarding = $derived(discardGroupsAsks(asking.length, looksLike));
	const deleting = $derived(
		deleteGroupsAsks(
			asking.length,
			asking.reduce((sum, group) => sum + group.size, 0),
			looksLike
		)
	);

	const FACES_A_REQUEST = 500;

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
			decided(tracks.length === 1 ? 'That face is deleted' : 'Those faces are deleted', null, {
				after: load
			});
			selection.clear();
			await load();
		} catch {
			toasts.show("Sift couldn't delete those faces", { tone: 'error' });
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
			: `${counted(group.size)} faces that look like one Person`;
	}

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

<ActionBar count={picked.length} noun="group" onclear={() => selection.clear()}>
	{#snippet actions()}
		<VerbButtons verbs={shape.named} ids={picked} />
	{/snippet}
	{#snippet overflow()}
		<VerbMore verbs={shape.rest} ids={picked} noun="group" door={shape.door} />
	{/snippet}
</ActionBar>

{#if !handed && loading && groups.length === 0}
	<Loading>
		<CardWall>
			{#each Array.from({ length: 24 }, (_, at) => at) as at (at)}<li>
					<CardSkeleton shape="faces" />
				</li>{/each}
		</CardWall>
	</Loading>
{:else if failed}
	<Problem message="Sift couldn't load those groups." />
{:else if groups.length === 0 && quiet}

{:else if groups.length === 0}
	<Empty scope="block">
		{status === 'open'
			? "No unnamed faces. Sift groups faces it doesn't recognize here, so you can name a Person once instead of in every file."
			: 'No discarded groups yet. You can restore groups you discard here.'}
	</Empty>
{:else}
	<CardWall cards={handed ? measure : paging.cards}>
		{#each groups as group (group.id)}
			{@const offer = status === 'open' ? offers.get(group.id) : undefined}
			{@const made = madeHere.get(group.id)}
			<li>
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

					{:else if offer}
						<Answers
							yes={{
								label: 'Create a Person',
								icon: 'add',
								run: () => void makeFromFingerprints(group, offer)
							}}
							rest={[
								{
									label: 'Open this group',
									icon: 'arrow_forward',
									run: () => void goto(pileHref(group))
								},
								...rarer(group)
							]}
							about="this group"
							disabled={momentary(busy)}
						/>
					{:else if status === 'open'}
						<Answers
							yes={{
								label: 'Add as Person',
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
				{#snippet picker()}
					<PickMenu
						label="Add as Person"
						icon="person_add"
						kind="person"
						plural="People"
						inline
						ask={askPeople}
						onpick={(choice) => void name(group, choice)}
						oncreate={makePerson}
					>
						{#snippet hint(choice)}
							<ReferenceCount personId={choice.id} strengths={strengths.now} />
						{/snippet}
					</PickMenu>
				{/snippet}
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
						opens={pileHref(group)}
					>
						<FaceCovers
							faces={group.faces}
							most={CROPS_ON_A_CARD}
							href={pileHref(group)}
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
	:global(.group-trigger) {
		display: contents;
	}
</style>
