<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import type { Verb } from '$lib/components/common/verbs';

	interface Props {
		verbs: readonly Verb[];
		id: string;
	}

	let { verbs, id }: Props = $props();

	const only = $derived(verbs.length === 1 && verbs[0].run && !verbs[0].disabled ? verbs[0] : null);
</script>

{#if only}
	<Button
		tone="ghost"
		icon={only.icon}
		iconFilled={only.filled ?? false}
		iconSize={20}
		onclick={() => only.run?.([id])}
	>
		{only.label}
	</Button>
{:else if verbs.length > 0}
	<MenuButton label="More for this file">
		{#snippet trigger({ props })}
			<Button
				{...props}
				tone="ghost"
				icon="more_vert"
				iconSize={20}
				aria-label="More for this file"
			>
				More
			</Button>
		{/snippet}
		<VerbMenuItems {verbs} ids={[id]} subjectId={id} />
	</MenuButton>
{/if}
