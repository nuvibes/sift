<script lang="ts">
	/* The last press on a phone's bar under a file: More, and the sheet of every verb the bar does
	 * not name. Where that is one verb, as for a guest, the press is the verb. */
	import { Button, MenuButton, VerbMenuItems } from '$lib/components/common';
	import type { Verb } from '$lib/components/common/verbs';

	interface Props {
		verbs: readonly Verb[];
		/** The file. */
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
