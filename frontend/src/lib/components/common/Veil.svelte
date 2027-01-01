<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Veil',
		category: 'surface',
		role: 'the dimmed sheet over the window behind a panel, which closes the panel when pressed',
		basis: 'site:<button>',
		states: ['asset', 'settings', 'dialog']
	} satisfies DesignEntry;

	export type VeilLayer = 'asset' | 'settings' | 'dialog';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: the library's Dialog has an overlay of its own, and `Modal` uses it. */

	import { veil } from '$lib/shell/motion.svelte';

	interface Props {
		label: string;
		onclose: () => void;
		layer?: VeilLayer;
	}

	let { label, onclose, layer = 'asset' }: Props = $props();
</script>

<!-- DRESSED BY: .veil (app.css draws the sheet every veil in the app is; this file adds only the layer) -->
<button
	type="button"
	class="veil"
	style:z-index="var(--z-{layer}-veil)"
	aria-label={label}
	onclick={onclose}
	transition:veil|global
></button>

<style>
	button {
		border: 0;
		padding: 0;
		cursor: default;
	}
</style>
