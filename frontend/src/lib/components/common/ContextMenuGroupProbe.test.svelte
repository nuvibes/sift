<script lang="ts">
	import MenuButton from './MenuButton.svelte';
	import ContextMenuItem from './ContextMenuItem.svelte';
	import VerbMenuItems from './VerbMenuItems.svelte';
	import type { Verb } from './verbs';

	interface Props {
		verbs: Verb[];
		extra?: 'rows' | 'none';
	}

	let { verbs, extra }: Props = $props();
</script>

{#snippet own()}
	{#if extra === 'rows'}
		<ContextMenuItem label="Choose as the cover" onselect={() => {}} />
	{/if}
{/snippet}

<MenuButton label="More for this file">
	<VerbMenuItems {verbs} ids={['one']} extra={extra ? own : undefined} />
</MenuButton>
