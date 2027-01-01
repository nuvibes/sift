<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PressSize',
		category: 'composition',
		role: 'gives the presses inside a holder that is itself small the small height',
		basis: 'own',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it draws no element of its own. */
	/* WHY NOT BITS-UI: bits-ui has no such primitive: this sets a context and draws nothing of its own. */
	import type { Snippet } from 'svelte';
	import type { ButtonSize } from './Button.svelte';
	import { givePressSize } from './press-size';

	let { size, children }: { size: ButtonSize | undefined; children: Snippet } = $props();

	// svelte-ignore state_referenced_locally
	givePressSize(size);
</script>

{@render children()}
