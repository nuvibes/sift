<script lang="ts">
	/* What Restricted means, how to share one file from a restricted folder, and that a guest is one
	 * person: under the lists on a wide window, folded away on a phone. */
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import { ONE_GUEST_EACH } from '$lib/library/sharing-marks';

	interface Props {
		/** What the panel is open on, in words. */
		subject: string;
		several: boolean;
		folded?: boolean;
	}

	let { subject, several, folded = false }: Props = $props();
</script>

{#snippet help()}
	<p class="note">
		A guest set to Restricted never sees {several ? `these ${subject}` : subject}, even if you later
		share a folder or tag that includes {several ? 'them' : 'it'}.
	</p>
	<p class="note">
		To share one file from a restricted folder, take the restriction off the folder first.
	</p>
	<p class="note">{ONE_GUEST_EACH}</p>
{/snippet}

{#if folded}
	<div class="folded"><MoreAbout>{@render help()}</MoreAbout></div>
{:else}
	{@render help()}
{/if}

<style>
	/* The fold's press reaches past its line, and the reach is the sheet's to hold. */
	.folded {
		padding-block-end: var(--space-4);
	}

	.note {
		margin: 0 0 var(--space-4);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
