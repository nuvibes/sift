<script lang="ts">
	/* A wall whose search the server refused whole: its sentence, and the press that empties it. */
	import { Button, Empty } from '$lib/components/common';
	import type { IconName } from '$lib/design/icons';
	import { screenBar } from './screen-bar.svelte';

	interface Props {
		/** The server's sentence. */
		reason: string;
		icon?: IconName;
	}

	let { reason, icon }: Props = $props();
</script>

<Empty scope="page" {icon} action={screenBar.clearAll ? clear : undefined}>{reason}</Empty>

{#snippet clear()}
	<Button onclick={() => screenBar.clearAll?.()}>Clear all</Button>
{/snippet}
