<script lang="ts">
	import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import { drawnBy } from '$lib/entity/entity-picture';
	import { CROPS_ON_A_CARD, type ToCheckItem } from '$lib/people/faces.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		card: ToCheckItem;
		busy: boolean;
		answering: boolean;
		onsame: () => void;
		ondifferent: () => void;
	}

	let { card, busy, answering, onsame, ondifferent }: Props = $props();

	const names = $derived(card.pair.map((one) => one.name).join(' and '));

	const told = $derived(
		`Their faces are ${Math.round((card.best ?? 0) * 100)}% similar. ` +
			"If they're the same Person, you can merge them."
	);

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
	.two {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: var(--space-4);
	}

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
