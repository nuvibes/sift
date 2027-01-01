<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing at all until a verb opens something, and each of the sheets it draws has its own entry. */
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import NamedFew from './NamedFew.svelte';
	import RenameDialog from './RenameDialog.svelte';
	import HiddenDialog from '$lib/components/HiddenDialog.svelte';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import MergeEntities from '$lib/components/entity/MergeEntities.svelte';
	import type { WallVerbs } from './wall-verbs.svelte';

	interface Props {
		verbs: WallVerbs;
	}

	let { verbs }: Props = $props();
</script>

<RenameDialog
	bind:open={verbs.renameOpen}
	named={verbs.renaming?.name ?? ''}
	consequence="This changes the name for everyone who uses your library."
	bind:value={verbs.renameTo}
	maxlength={verbs.facts.nameLimit}
	onconfirm={() => void verbs.rename()}
/>

<ShareDialog
	bind:open={verbs.shareOpen}
	targets={verbs.sharing}
	onapplied={() => verbs.applied()}
/>
<HiddenDialog bind:open={verbs.hiddenOpen} target={verbs.hiddenAbout} />

<ConfirmDialog
	bind:open={verbs.confirmOpen}
	title={verbs.deleteTitle}
	consequence={verbs.deleteConsequence}
	confirmLabel={verbs.deleteLabel}
	extra={verbs.confirming.length > 1 ? going : undefined}
	onconfirm={() => void verbs.remove()}
/>

{#snippet going()}
	<NamedFew
		names={verbs.confirming.map((row) => row.name || 'One in Hidden')}
		noun={verbs.facts.many}
	/>
{/snippet}

{#if verbs.facts.mergeable}
	<MergeEntities
		people={verbs.merging.map((row) => ({
			id: row.id,
			name: row.name,
			files: row.count,
			picture: row.picture
		}))}
		kind={verbs.facts.mergeable}
		withButton={false}
		bind:open={verbs.mergeOpen}
		onmerged={() => {
			verbs.mergeOpen = false;
			verbs.applied();
		}}
	/>
{/if}
