<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import type { IconName } from '$lib/design/icons';
	import { screenBar } from './screen-bar.svelte';

	interface Props {
		reason: string;
		icon?: IconName;
	}

	let { reason, icon }: Props = $props();
</script>

<Empty scope="page" {icon} action={screenBar.clearAll ? clear : undefined}>{reason}</Empty>

{#snippet clear()}
	<Button onclick={() => screenBar.clearAll?.()}>Clear all</Button>
{/snippet}
