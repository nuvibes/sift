<script lang="ts">
	import Panel, { type PanelTone } from './Panel.svelte';

	interface Props {
		tone?: PanelTone;
		edge?: boolean;
		floating?: boolean;
		elevated?: boolean | 'low';
		inset?: 'lg';
		words?: string;
	}

	let {
		tone,
		edge,
		floating,
		elevated,
		inset,
		words = 'Something worth reading.'
	}: Props = $props();
</script>

{#if floating !== undefined || elevated !== undefined}
	<Panel floating={floating ?? false} elevated={elevated ?? false}>{words}</Panel>
{:else if tone !== undefined && edge !== undefined}
	<Panel {tone} {edge}>{words}</Panel>
{:else if tone !== undefined}
	<Panel {tone}>{words}</Panel>
{:else}
	<Panel {inset}>{words}</Panel>
{/if}
