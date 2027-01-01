<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { page as address } from '$app/state';
	import { goto } from '$app/navigation';
	import { onDestroy, untrack } from 'svelte';

	import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import CardWall from '$lib/components/organize/CardWall.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import MayBeCard from '$lib/components/organize/MayBeCard.svelte';
	import MergeEntities from '$lib/components/entity/MergeEntities.svelte';
	import SamePersonCard from '$lib/components/organize/SamePersonCard.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import type { OnTools } from '$lib/components/organize/OrganizeHeader.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { FACES_WORDS, WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import { answered, decided } from '$lib/organize/organize.svelte';
	import { whyAsked } from '$lib/organize/why-asked';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import {
		agreedWith,
		agreeingWith,
		markingAsNot
	} from '$lib/components/faces/WaitingForYou.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing, type ToastWords } from '$lib/components/common/toast-pieces';
	import {
		CROPS_ON_A_CARD,
		TO_CHECK_PER_PAGE as PAGE,
		confirmGroups,
		confirmLookAlikes,
		rejectGroups,
		rejectLookAlikes,
		sayDifferent,
		toCheck,
		type ToCheckItem,
		type ToCheckKind
	} from '$lib/people/faces.svelte';
	import { momentary } from '$lib/tips/greyed';

	const TIERS: readonly ToCheckKind[] = ['person', 'may_be', 'pair'];

	let { onpaging, ontools }: { onpaging?: OnPaging; ontools?: OnTools } = $props();

	const addressWords = $derived(wordsIn(address.url, FACES_WORDS));
	const words = new WallWords(FACES_WORDS);
	let term = $state(untrack(() => wordsIn(address.url, FACES_WORDS)));
	$effect(() => {
		const arrived = addressWords;
		untrack(() => {
			if (!words.echoed(arrived)) term = arrived;
		});
	});
	let readFor = untrack(() => wordsIn(address.url, FACES_WORDS));

	let people = $state<ToCheckItem[]>([]);
	let total = $state(0);
	let loading = $state(true);
	const paging = new CardPaging(PAGE, 'faces.to-confirm');
	paging.arrive(anchorIn(address.url));
	let merging = $state<string[]>([]);
	let mergeOpen = $state(false);
	let busy = $state<string | null>(null);

	async function load() {
		const path = address.url.pathname;
		const asked = addressWords;
		const page = await paging.fill(
			`person:${asked}`,
			() => people,
			(query) => {
				loading = true;
				return toCheck(query, 'waiting', TIERS, asked);
			},
			(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset })
		);
		if (page === null) return;
		people = page.rows;
		total = page.total;
		paging.land(page.offset);
		rememberAnchor(address.url, path, people[0]?.id, page.offset);
		loading = false;
	}

	$effect(() => {
		void paging.offset;
		void paging.size;
		void answered.stamp;
		const arrived = addressWords;
		untrack(() => {
			if (arrived !== readFor) {
				readFor = arrived;
				if (paging.restart()) return;
			}
			void load();
		});
	});

	$effect(() => {
		ontools?.(searchBox);
	});

	reloadOnLibraryChange(() => load());

	$effect(() => {
		onpaging?.(paging.asPager(people.length, total, 'questions'));
	});
	onDestroy(() => {
		onpaging?.(null);
		ontools?.(null);
	});

	function asked(person: ToCheckItem): string {
		return person.size === 1
			? `Is this ${person.person_name}?`
			: `Are these ${person.size.toLocaleString()} faces ${person.person_name}?`;
	}

	function surest(person: ToCheckItem): string | null {
		return person.best === null || person.best === undefined
			? null
			: `Up to ${Math.round(person.best * 100)}% sure`;
	}

	function reviewHref(person: ToCheckItem): string {
		return `/organize/known-people/${encodeURIComponent(person.id)}?show=suggested&via=faces`;
	}

	function personHref(id: string): string {
		return `/people/${encodeURIComponent(id)}`;
	}

	async function refuse(person: ToCheckItem) {
		if (busy) return;
		busy = key(person);
		try {
			const answer = await rejectLookAlikes(person.id);
			if (answer.running) {
				toasts.show(markingAsNot(answer.changed, person.id, person.person_name), {
					tone: 'success'
				});
				return;
			}
			decided(
				answer.changed === 1
					? "Sift won't suggest that face for this Person again"
					: `Sift won't suggest those ${counted(answer.changed)} faces for this Person again`,
				answer.decision_id ?? null
			);
		} catch {
			toasts.show("Sift couldn't discard those suggestions", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	function key(item: ToCheckItem): string {
		return `${item.kind}:${item.id}`;
	}

	function namedFaces(answer: { changed: number; offered: number }, card: ToCheckItem): ToastWords {
		return agreedWith(answer, card.person_id ?? card.id, card.person_name);
	}

	async function agreeGroups(card: ToCheckItem, pileIds: string[], trackIds: string[]) {
		if (busy) return;
		busy = key(card);
		try {
			const answer = await confirmGroups(card.id, pileIds, trackIds);
			decided(namedFaces(answer, card), answer.decision_id ?? null);
		} catch {
			toasts.show("Sift couldn't confirm those faces", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	async function refuseGroups(card: ToCheckItem, pileIds: string[]) {
		if (busy) return;
		busy = key(card);
		try {
			const answer = await rejectGroups(card.id, pileIds);
			decided(
				answer.changed === 1
					? "Sift won't suggest that face for this Person again"
					: `Sift won't suggest those ${counted(answer.changed)} faces for this Person again`,
				answer.decision_id ?? null
			);
		} catch {
			toasts.show("Sift couldn't discard those suggestions", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	function mergeThese(card: ToCheckItem) {
		merging = card.pair.map((one) => one.id);
		mergeOpen = true;
	}

	async function keepApart(card: ToCheckItem) {
		if (busy) return;
		busy = key(card);
		const [one, other] = card.pair;
		try {
			const answer = await sayDifferent(one.id, other.id);
			decided(
				[
					'You said ',
					thing('person', one.id, one.name),
					' and ',
					thing('person', other.id, other.name),
					' are different people'
				],
				answer.decision_id ?? null
			);
		} catch {
			toasts.show("Sift couldn't save that answer", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	async function agree(person: ToCheckItem) {
		if (busy) return;
		busy = key(person);
		try {
			const answer = await confirmLookAlikes(person.id);
			if (answer.running) {
				toasts.show(agreeingWith(answer.changed), { tone: 'success' });
				return;
			}
			decided(namedFaces(answer, person), answer.decision_id ?? null);
		} catch {
			toasts.show("Sift couldn't confirm those faces", { tone: 'error' });
		} finally {
			busy = null;
		}
	}
</script>

{#snippet searchBox()}
	<WallControls
		noun="Person"
		plural="People"
		bind:term
		onsettled={(typed) => words.write(address.url, typed)}
	/>
{/snippet}

{#snippet alsoLike(person: ToCheckItem)}
	{#if person.also_like}
		{@const { id, name } = person.also_like}
		{' '}Could also be <a href={personHref(id)}>{name}</a>.
	{/if}
{/snippet}

<section class="panel">
	{#if loading && people.length === 0}
		<PanelLoading of="decisions" />
	{:else if people.length === 0 && addressWords}
		<Empty scope="page" icon="search">{emptyWallSays('People', addressWords, false, '')}</Empty>
	{:else if people.length === 0}
		<Empty scope="page" icon="person" title="Nothing to confirm">
			Faces that look like People you've already named appear here.
		</Empty>
	{:else}
		<CardWall cards={paging.cards}>
			{#each people as person (key(person))}
				<li>
					{#if person.kind === 'may_be'}
						<MayBeCard
							card={person}
							busy={busy !== null}
							answering={busy === key(person)}
							onyes={(pileIds, trackIds) => void agreeGroups(person, pileIds, trackIds)}
							onno={(pileIds) => void refuseGroups(person, pileIds)}
						/>
					{:else if person.kind === 'pair'}
						<SamePersonCard
							card={person}
							busy={busy !== null}
							answering={busy === key(person)}
							onsame={() => mergeThese(person)}
							ondifferent={() => void keepApart(person)}
						/>
					{:else}
						<DecisionCard opens={reviewHref(person)} detailLines={2}>
							<FaceCovers
								faces={person.faces}
								most={CROPS_ON_A_CARD}
								total={person.size}
								href={reviewHref(person)}
								label={`Review every face suggested for ${person.person_name}`}
							/>
							<p class="facts">{surest(person) ?? ''}</p>
							{#snippet question()}{asked(person)}{/snippet}
							{#snippet detail()}
								{whyAsked(person.person_name ?? '', person.asked)}{@render alsoLike(person)}
							{/snippet}
							{#snippet answers()}
								<Answers
									yes={{ label: 'Yes', icon: 'check', run: () => void agree(person) }}
									rest={[
										{ label: 'No', icon: 'close', run: () => void refuse(person) },
										{
											label: 'No, one at a time',
											icon: 'arrow_forward',
											run: () => void goto(reviewHref(person))
										},
										{
											label: 'Show these faces',
											icon: 'arrow_forward',
											run: () => void goto(reviewHref(person))
										}
									]}
									about={person.person_name ?? ''}
									busy={busy === key(person)}
									disabled={momentary(busy !== null)}
								/>
							{/snippet}
						</DecisionCard>
					{/if}
				</li>
			{/each}
		</CardWall>
	{/if}
</section>

<MergeEntities
	ids={merging}
	withButton={false}
	bind:open={mergeOpen}
	onmerged={() => {
		mergeOpen = false;
		answered.changed();
	}}
/>

<style>
	.panel {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.facts {
		display: flex;
		align-items: center;
		min-block-size: var(--control-height);
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
