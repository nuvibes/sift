<script lang="ts">
	/* WHY NOT BITS-UI: a sentence, a press and a list of links, each Sift's own already. */
	/*
	 * What a page delete could not delete: one file by name, more by their count, which opens onto
	 * each of them. Every name opens its file.
	 */
	import { AssetLink, Button, Problem, ShowMore } from '$lib/components/common';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import type { Stayed } from '$lib/organize/not-deleted.svelte';

	interface Props {
		files: readonly Stayed[];
		/** What they are, more than one of them: "files", or "copies" of one. */
		noun: 'files' | 'copies';
		/** Why, where that can be said of all of them. */
		why?: string;
	}

	let { files, noun, why = '' }: Props = $props();

	const only = $derived(files.length === 1 ? files[0] : null);
	const because = $derived(why ? ` ${why}` : '');

	/* Shut again for the next press's files. */
	let openedFor = $state.raw<readonly Stayed[] | null>(null);
	const open = $derived(openedFor === files);
	const steps = $derived.by(() => {
		const held = files;
		return new FirstFew(() => held.length);
	});
</script>

{#if only}
	<Problem message="Sift couldn't delete">
		{#snippet action()}<AssetLink id={only.id}>
				<PathText path={only.name} />
			</AssetLink>.{because}{/snippet}
	</Problem>
{:else if files.length > 0}
	<Problem message="{counted(files.length)} {noun} couldn't be deleted.{because}">
		{#snippet action()}
			<Button tone="link" aria-expanded={open} onclick={() => (openedFor = open ? null : files)}>
				Show which
			</Button>
		{/snippet}
	</Problem>
	{#if open}
		<ul class="stayed" aria-label="The {noun} that couldn't be deleted">
			{#each steps.of(files) as file, at (at)}
				<li>
					<AssetLink id={file.id}><PathText path={file.name} /></AssetLink>
					{#if file.where}<span class="where"><PathText path={file.where} /></span>{/if}
				</li>
			{/each}
		</ul>
		<ShowMore of={steps} {noun} />
	{/if}
{/if}

<style>
	.stayed {
		display: grid;
		gap: var(--space-2);
		margin: 0 0 var(--space-4);
		padding: 0;
		list-style: none;
		font: var(--text-body-sm);
	}

	.stayed li {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.where {
		color: var(--sift-ink-3);
		font: var(--text-micro);
	}
</style>
