<script lang="ts">
	/* "Are X and Y the same person?": two people whose pictures are alike, side by side. Yes opens
	 * the merge sheet, which stores nothing until it is confirmed; No is kept with an Undo. */
	import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import { Avatar } from '$lib/components/common';
	import { drawnBy } from '$lib/entity/entity-picture';
	import { CROPS_ON_A_CARD, type ToCheckItem } from '$lib/people/faces.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		/** The `pair` card: the two people are `pair`, and `best` is how alike they are. */
		card: ToCheckItem;
		/** Some card on the list is answering, so none may be pressed. */
		busy: boolean;
		/** This card is the one answering. */
		answering: boolean;
		onsame: () => void;
		ondifferent: () => void;
	}

	let { card, busy, answering, onsame, ondifferent }: Props = $props();

	const names = $derived(card.pair.map((one) => one.name).join(' and '));

	const told = $derived(
		`Their pictures are ${Math.round((card.best ?? 0) * 100)}% alike. ` +
			"If they're the same person, you can merge them into one."
	);

	/** The faces named as one of them, to look through. */
	function facesHref(id: string): string {
		return `/organize/known-people/${encodeURIComponent(id)}?via=faces`;
	}
</script>

<DecisionCard detailLines={2}>
	<div class="two">
		{#each card.pair as person (person.id)}
			{#if person.faces.length > 0}
				<FaceCovers
					faces={person.faces}
					most={CROPS_ON_A_CARD / 2}
					across={3}
					href={facesHref(person.id)}
					label={`Review the faces named ${person.name}`}
				/>
			{:else}
				<!-- Known from pictures alone, so their own picture stands where the faces would. -->
				<div class="alone">
					<Avatar {...drawnBy('person', person)} name={person.name} lazy />
				</div>
			{/if}
		{/each}
	</div>
	<div class="two">
		{#each card.pair as person (person.id)}
			<a class="who" href={`/people/${encodeURIComponent(person.id)}`}>
				<span class="face"><Avatar {...drawnBy('person', person)} name={person.name} lazy /></span>
				<span class="name">{person.name}</span>
			</a>
		{/each}
	</div>

	{#snippet question()}Are {names} the same person?{/snippet}
	{#snippet detail()}{told}{/snippet}
	{#snippet answers()}
		<Answers
			yes={{ label: 'Same person', icon: 'merge', run: onsame }}
			rest={[{ label: 'Different people', icon: 'close', run: ondifferent }]}
			about={names}
			busy={answering}
			disabled={momentary(busy)}
		/>
	{/snippet}
</DecisionCard>

<style>
	/* The strip's six columns shared by two, apart enough that one's faces never read as the other's. */
	.two {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: var(--space-4);
	}

	/* As tall as two rows of crops: two of the block's three columns, and square. */
	.alone {
		inline-size: calc((200% - var(--space-1)) / 3);
	}

	.who {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
		min-block-size: var(--control-height);
		border-radius: var(--radius-md);
		font: var(--text-body-sm);
		color: var(--sift-ink);
		text-decoration: none;
	}

	.who:hover .name {
		text-decoration: underline;
	}

	.who:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.face {
		flex: none;
		overflow: hidden;
		inline-size: var(--space-6);
		border-radius: var(--radius-full);
	}

	.name {
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}
</style>
