<script lang="ts">
	/* NOT ON THE GALLERY: it is `Modal` with `ChoiceCard`s in it, both of which the gallery draws. */
	import Avatar from '$lib/components/common/Avatar.svelte';
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ChoiceGroup from '$lib/components/common/ChoiceGroup.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { personRow } from '$lib/people/person-row';
	import type { NamesakeQuestion } from '$lib/people/namesakes.svelte';

	interface Props {
		question: NamesakeQuestion;
	}

	let { question }: Props = $props();

	let picked = $state('');

	$effect(() => {
		picked = question.people.length === 1 ? question.people[0].id : '';
	});

	const several = $derived(question.people.length > 1);
	const chosen = $derived(question.people.find((one) => one.id === picked));

	const byAlias = $derived(
		!several && chosen?.name.toLowerCase() !== question.name.trim().toLowerCase()
	);
	const asks = $derived.by(() => {
		if (several) {
			return `You already have a Person called ${question.name}. Add these faces to them, or create another Person with the same name?`;
		}
		if (byAlias) {
			return `Add these faces to ${chosen?.name}, or create a Person called ${question.name}?`;
		}
		return `Add these faces to ${chosen?.name}, or create another Person with the same name?`;
	});
	const help = $derived(
		byAlias
			? `${chosen?.name} is also known as ${question.name}.`
			: 'Two People can have the same name, so check that these faces are the same Person.'
	);
</script>

<Modal
	bind:open={question.open}
	insistent
	title={asks}
	description={help}
	onOpenChange={(open) => {
		if (!open) question.settle(null);
	}}
>
	{#snippet children({ Cancel, Act })}
		{#if several}
			<div class="people">
				<ChoiceGroup label="Who to add these faces to" layout="column" bind:value={picked}>
					{#each question.people as person (person.id)}
						{@const picture = personRow(person).picture}
						<ChoiceCard
							dense
							value={person.id}
							name={person.name}
							note={`${counted(person.files)} ${person.files === 1 ? 'file' : 'files'}`}
						>
							{#snippet preview()}
								<span class="face">
									<Avatar lazy src={picture?.src} instead={picture?.instead} name={person.name} />
								</span>
							{/snippet}
						</ChoiceCard>
					{/each}
				</ChoiceGroup>
			</div>
		{/if}

		<div class="buttons">
			<Cancel class="cancel">Cancel</Cancel>
			<Act class="cancel" onclick={() => question.settle({ another: true })}>
				Create another person
			</Act>
			<Hint
				onlyWhy
				shrinks
				heading="Add these faces"
				sentence={chosen ? '' : 'Choose a Person first.'}
			>
				<Act
					class="confirm"
					disabled={!chosen}
					onclick={() => chosen && question.settle({ join: chosen.id })}
				>
					<span class="who">Add to {chosen?.name ?? question.name}</span>
				</Act>
			</Hint>
		</div>
	{/snippet}
</Modal>

<style>
	.people {
		margin-block-end: var(--space-6);
	}

	.face {
		display: block;
		inline-size: var(--space-10);
		block-size: var(--space-10);
	}

	.buttons {
		flex-wrap: wrap;
	}

	.buttons :global(.confirm) {
		min-inline-size: 0;
		max-inline-size: 100%;
	}

	.who {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		line-height: normal;
	}
</style>
