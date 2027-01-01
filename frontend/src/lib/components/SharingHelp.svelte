<script lang="ts">
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import { ONE_GUEST_EACH } from '$lib/library/sharing-marks';

	interface Props {
		subject: string;
		several: boolean;
		folded?: boolean;
	}

	let { subject, several, folded = false }: Props = $props();
</script>

{#snippet help()}
	<p class="note">
		A guest set to Restricted can never see {several ? `these ${subject}` : subject}, even if you
		later share a folder or Tag that includes {several ? 'them' : 'it'}.
	</p>
	<p class="note">
		To share one file from a restricted folder, remove the folder's restriction first.
	</p>
	<p class="note">{ONE_GUEST_EACH}</p>
{/snippet}

{#if folded}
	<div class="folded"><MoreAbout>{@render help()}</MoreAbout></div>
{:else}
	{@render help()}
{/if}

<style>
	.folded {
		padding-block-end: var(--space-4);
	}

	.note {
		margin: 0 0 var(--space-4);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
