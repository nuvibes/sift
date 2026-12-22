<script lang="ts">
	/* WHY NOT BITS-UI: it is a list of names and the site's own Show more.
	 * What a question counts, by name, inside its dialog. Words and no links: a link would leave
	 * the question unanswered.
	 * NOT ON THE GALLERY: it is drawn only inside a ConfirmDialog. */
	import { ShowMore } from '$lib/components/common';
	import { FirstFew } from '$lib/components/common/show-more.svelte';

	interface Props {
		names: readonly string[];
		/** What they are, plural ("files"), for the list's name and its count. */
		noun: string;
	}

	let { names, noun }: Props = $props();

	const few = new FirstFew(() => names.length);
</script>

<ul class="named" aria-label={noun}>
	{#each few.of(names) as name, at (at)}
		<li>{name}</li>
	{/each}
</ul>
<ShowMore of={few} {noun} />

<style>
	.named {
		display: grid;
		gap: var(--space-1);
		margin: 0 0 var(--space-3);
		padding: 0;
		list-style: none;
		font: var(--text-body-sm);
	}

	.named li {
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}
</style>
