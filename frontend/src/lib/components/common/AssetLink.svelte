<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'AssetLink',
		category: 'primitive',
		role: 'a link to a file that opens it in place instead of tearing down the screen behind it',
		basis: 'site:<a>',
		states: ['default', 'hover']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it is an anchor. */

	import type { Snippet } from 'svelte';
	import { openAssetInstead } from '$lib/player/asset-view';

	interface Props {
		id: string;
		children: Snippet;
		extra?: string;
	}

	let { id, children, extra = '' }: Props = $props();
</script>

<a
	class="asset-link word-link {extra}"
	href="/asset/{id}"
	onclick={(event) => openAssetInstead(event, id)}
>
	<span>{@render children()}</span>
</a>

<style>
	.asset-link {
		color: var(--sift-accent-text);
		text-decoration: none;
		text-underline-offset: 2px;
		border-radius: var(--radius-sm);
		transition: color var(--dur-instant) var(--ease);
	}

	.asset-link:hover,
	.asset-link:focus-visible {
		text-decoration: underline;
	}
</style>
