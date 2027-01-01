<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import Icon from '$lib/components/Icon.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import type { OnTools } from '$lib/components/organize/OrganizeHeader.svelte';
	import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
	import {
		agreedWith,
		agreeingWith,
		facesSaid,
		markedAsNot,
		matchingSaid,
		rematching,
		markingAsNot
	} from '$lib/components/faces/WaitingForYou.svelte';
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { FACES_WORDS, WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import { onDestroy } from 'svelte';
	import { untrack } from 'svelte';

	import { goto } from '$app/navigation';
	import { page as address } from '$app/state';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { answered, decided } from '$lib/organize/organize.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import CardWall from '$lib/components/organize/CardWall.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import RecognitionStrength from '$lib/components/RecognitionStrength.svelte';
	import {
		CROPS_ON_A_CARD,
		IDENTIFIED_PEOPLE_PER_PAGE,
		confirmLookAlikes,
		identifiedPeople,
		referenceStrengths,
		rejectLookAlikes,
		type IdentifiedPerson,
		type ReferenceStrengths,
		type StartersShow
	} from '$lib/people/faces.svelte';
	import { momentary } from '$lib/tips/greyed';

	const starters = $derived<StartersShow | null>(
		((value) => (value === 'only' || value === 'without' ? value : null))(
			address.url.searchParams.get('starters')
		)
	);
	const addressWords = $derived(wordsIn(address.url, FACES_WORDS));
	const words = new WallWords(FACES_WORDS);
	let term = $state(untrack(() => wordsIn(address.url, FACES_WORDS)));
	$effect(() => {
		const arrived = addressWords;
		untrack(() => {
			if (!words.echoed(arrived)) term = arrived;
		});
	});

	let startersOnly = $state(0);
	let others = $state(0);

	let people = $state<IdentifiedPerson[]>([]);
	let total = $state(0);
	let loading = $state(true);
	const paging = new CardPaging(IDENTIFIED_PEOPLE_PER_PAGE, 'organize.people-sift-knows');

	let { onpaging, ontools }: { onpaging?: OnPaging; ontools?: OnTools } = $props();
	$effect(() => {
		onpaging?.(paging.asPager(people.length, total, 'People'));
	});
	$effect(() => {
		ontools?.(tabTools);
	});
	onDestroy(() => {
		onpaging?.(null);
		ontools?.(null);
	});
	let busy = $state<string | null>(null);

	const path = address.url.pathname;
	let arriving = true;
	let arrivedFor: string | null = null;

	function settle(at: number, first: string | null | undefined) {
		paging.land(at);
		rememberAnchor(address.url, path, first, at);
	}

	async function load() {
		const narrowing = starters;
		const asked = addressWords;
		const page = await paging.fill(
			`${narrowing ?? ''}:${asked}`,
			() => people,
			(query) => {
				loading = true;
				return identifiedPeople(query, narrowing, asked);
			},
			(answer) => ({
				rows: answer.people,
				total: answer.total,
				offset: answer.offset
			})
		);
		if (page === null) return;
		people = page.rows;
		total = page.total;
		if (page.answer) {
			startersOnly = page.answer.starters_only ?? 0;
			others = page.answer.others ?? 0;
		}
		settle(page.offset, people[0]?.person_id);
		loading = false;
	}

	$effect(() => {
		void paging.offset;
		void paging.size;
		const narrowing = `${starters ?? ''}:${addressWords}`;
		if (arriving || narrowing !== arrivedFor) {
			arriving = false;
			arrivedFor = narrowing;
			paging.arrive(untrack(() => anchorIn(address.url)));
		}
		untrack(() => void load());
	});

	function firstOf(person: IdentifiedPerson): string {
		return person.person_name?.trim().split(/\s+/)[0] || 'them';
	}

	function facesHref(person: IdentifiedPerson): string {
		const id = encodeURIComponent(person.person_id as string);
		return `/organize/known-people/${id}?show=${person.waiting > 0 ? 'suggested' : 'named'}`;
	}

	reloadOnLibraryChange(() => load());

	async function agree(person: IdentifiedPerson) {
		if (!person.person_id || person.waiting === 0 || busy) return;
		busy = person.person_id;
		try {
			const answer = await confirmLookAlikes(person.person_id);
			if (answer.changed > 0) rematching.after(person.person_id);
			if (answer.running) {
				toasts.show(agreeingWith(answer.changed), { tone: 'success' });
				answered.changed();
			} else {
				decided(
					agreedWith(answer, person.person_id, person.person_name),
					answer.decision_id ?? null,
					{ after: load }
				);
			}
			await load();
		} catch {
			toasts.show("Sift couldn't confirm those faces", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	async function refuse(person: IdentifiedPerson) {
		if (!person.person_id || person.waiting === 0 || busy) return;
		busy = person.person_id;
		try {
			const answer = await rejectLookAlikes(person.person_id);
			const said = answer.running ? markingAsNot : markedAsNot;
			decided(
				said(answer.changed, person.person_id, person.person_name),
				answer.decision_id ?? null,
				{ after: load }
			);
			await load();
		} catch {
			toasts.show("Sift couldn't clear those names", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	let strengths = $state<ReferenceStrengths | null>(null);
	$effect(() => {
		void answered.stamp;
		void referenceStrengths()
			.then((found) => (strengths = found))
			.catch(() => (strengths = null));
	});

	const selection = new Selection();
	const selecting = $derived(selection.count > 0);
	const pickable = $derived(
		people.filter((one) => one.waiting > 0 && one.person_id).map((one) => one.person_id as string)
	);
	const gesture = new TileGesture(selection, () => pickable);
	const picked = $derived(selection.ordered(pickable));
	const waitingPicked = $derived(
		people
			.filter((one) => one.person_id && picked.includes(one.person_id))
			.reduce((run, one) => run + one.waiting, 0)
	);

	$effect(() => {
		void paging.offset;
		void paging.size;
		void starters;
		selection.clear();
	});

	function startersHref(which: StartersShow): string {
		return which === starters ? path : `${path}?starters=${which}`;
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

	async function agreeToPicked() {
		if (picked.length === 0 || busy !== null) return;
		busy = 'selection';
		let agreed = 0;
		let running = false;
		const receipts: string[] = [];
		try {
			for (const id of picked) {
				const answer = await confirmLookAlikes(id);
				if (answer.changed > 0) rematching.after(id);
				agreed += answer.changed;
				running ||= answer.running;
				if (answer.decision_id) receipts.push(answer.decision_id);
			}
			selection.clear();
			if (running) {
				toasts.show(agreeingWith(agreed), { tone: 'success' });
				answered.changed();
			} else {
				decided(
					agreed === 1 ? 'That face is confirmed' : `${counted(agreed)} faces are confirmed`,
					receipts,
					{ after: load }
				);
			}
			await load();
		} catch {
			toasts.show("Sift couldn't confirm those faces", { tone: 'error' });
		} finally {
			busy = null;
		}
	}
</script>

<svelte:window onkeydown={onEscape} />

{#snippet tabTools()}
	<span class="tab-tools">
		<WallControls
			noun="Person"
			plural="People"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
		/>
		{#if startersOnly > 0 || starters !== null}{@render startersChips()}{/if}
	</span>
{/snippet}

{#snippet startersChips()}
	<span class="starters">
		<Chip
			shape="square"
			tone={starters === 'only' ? 'accent' : 'quiet'}
			selected={starters === 'only'}
			href={startersHref('only')}
		>
			Starter pictures only
			{#snippet trail()}<span class="data">{counted(startersOnly)}</span>{/snippet}
		</Chip>
		<Chip
			shape="square"
			tone={starters === 'without' ? 'accent' : 'quiet'}
			selected={starters === 'without'}
			href={startersHref('without')}
		>
			Everyone else
			{#snippet trail()}<span class="data">{counted(others)}</span>{/snippet}
		</Chip>
	</span>
{/snippet}

<section class="panel">
	{#if loading && people.length === 0}
		<PanelLoading of="cards" />
	{:else if people.length === 0 && addressWords}
		<Empty scope="page" icon="search">{emptyWallSays('People', addressWords, false, '')}</Empty>
	{:else if people.length === 0}
		<Empty scope="page" icon="person" title="Nobody recognized yet">
			People appear here after you name their faces. Start with a group in Unnamed faces.
		</Empty>
	{:else}
		<CardWall cards={paging.cards}>
			{#each people as person, at (`${at}:${person.person_id ?? 'nameless'}`)}
				<li>
					<DecisionCard opens={person.person_id ? facesHref(person) : undefined}>
						{#if person.person_id}
							<FaceCovers
								faces={person.faces}
								most={CROPS_ON_A_CARD}
								href={facesHref(person)}
								label={`Open every face named ${person.person_name ?? 'as them'}`}
								picked={selection.has(person.person_id)}
								onpointerdown={(event) => gesture.pressStart(person.person_id as string, event)}
								onpointerup={() => gesture.pressEnd()}
								onclickcapture={(event) => gesture.clicked(person.person_id as string, event)}
								sweepId={person.person_id}
							/>
						{:else}
							<FaceCovers faces={person.faces} most={CROPS_ON_A_CARD} />
						{/if}

						{#if person.person_id}
							<p class="who">
								<a href={`/people/${person.person_id}`}>{person.person_name}</a>
								{#if rematching.people.has(person.person_id)}
									<Tooltip label={matchingSaid(person.person_name)} placement="bottom">
										<Spinner size={12} label={matchingSaid(person.person_name)} />
									</Tooltip>
								{/if}
							</p>
						{:else}
							<p class="who">Hidden</p>
						{/if}
						<p class="counts">
							{#if person.confirmed + person.matched > 0}
								<span class="one">
									{facesSaid(person.confirmed + person.matched)} recognized as {firstOf(person)}
								</span>
							{/if}
							{#if person.waiting > 0}
								<span class="one pending">
									{person.waiting === 1
										? '1 face awaiting your input'
										: `${person.waiting.toLocaleString()} faces awaiting your input`}
								</span>
							{:else}
								<span class="one settled">Nothing needs your input</span>
							{/if}
						</p>

						{#if person.person_id}
							<RecognitionStrength
								personId={person.person_id}
								name={person.person_name}
								{strengths}
							/>
						{/if}

						{#if person.person_id && person.waiting > 0}
							<div class="row">
								<SplitButton
									tone="primary"
									icon="check"
									disabled={momentary(busy !== null)}
									trailingLabel={`More for ${person.person_name ?? 'them'}`}
									onclick={() => void agree(person)}
								>
									{busy === person.person_id
										? 'Answering\u2026'
										: `Yes (${person.waiting.toLocaleString()})`}
									{#snippet menu()}
										<ContextMenuGroup>
											<ContextMenuItem
												label={`No (${person.waiting.toLocaleString()})`}
												icon="close"
												onselect={() => void refuse(person)}
											/>
										</ContextMenuGroup>
										<ContextMenuGroup>
											<ContextMenuItem
												label="No, one at a time"
												icon="arrow_forward"
												onselect={() => void goto(facesHref(person))}
											/>
											<ContextMenuItem
												label="Show these faces"
												icon="arrow_forward"
												onselect={() => void goto(facesHref(person))}
											/>
										</ContextMenuGroup>
									{/snippet}
								</SplitButton>
							</div>
						{:else if person.person_id}
							<div class="row">
								<Button trailing="arrow_forward" onclick={() => void goto(facesHref(person))}>
									Show these faces
								</Button>
							</div>
						{/if}
					</DecisionCard>
				</li>
			{/each}
		</CardWall>
	{/if}
</section>

<ActionBar count={picked.length} noun="Person" plural="People" onclear={() => selection.clear()}>
	{#snippet actions()}
		<Button tone="primary" disabled={momentary(busy !== null)} onclick={() => void agreeToPicked()}>
			<Icon name="check" size={16} />
			{busy === 'selection' ? 'Answering\u2026' : `Yes (${waitingPicked.toLocaleString()})`}
		</Button>
	{/snippet}
</ActionBar>

<style>
	.starters {
		display: inline-flex;
		gap: var(--space-2);
	}

	.tab-tools {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	.starters .data {
		font-variant-numeric: tabular-nums;
	}

	.panel {
		display: flex;
		flex-direction: column;
	}

	.who {
		margin: 0;
		overflow-wrap: anywhere;
		color: var(--sift-ink);
	}

	.who a {
		margin-inline-end: var(--space-2);
		color: inherit;
		text-decoration: none;
	}

	.who a:hover {
		text-decoration: underline;
	}

	.who a:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
		border-radius: var(--radius-sm);
	}

	.who {
		margin-block-start: auto;
	}

	.counts {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-block-size: calc(2lh + var(--space-1));
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.one {
		color: var(--sift-ink-3);
	}

	.pending {
		color: var(--sift-ink-2);
	}

	.settled {
		color: var(--sift-ok);
	}

	.row {
		display: flex;
		justify-content: flex-start;
		gap: var(--space-2);
		min-inline-size: 0;
	}
</style>
