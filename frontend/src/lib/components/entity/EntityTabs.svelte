<script lang="ts" module>
	import type { TabLink } from '$lib/components/common/Tabs.svelte';

	export function emptyLast(tabs: readonly TabLink[]): TabLink[] {
		const empty = (tab: TabLink) => tab.count === 0 && !tab.attention;
		return [...tabs.filter((tab) => !empty(tab)), ...tabs.filter(empty)];
	}
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it is `Tabs`, which the gallery draws, inside the shared `Scroller`. */

	import Scroller from '$lib/components/common/Scroller.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';

	interface Props {
		tabs: readonly TabLink[];
		current: string;
		label: string;
	}

	let { tabs, current, label }: Props = $props();

	let strip = $state<HTMLElement | null>(null);
	const ordered = $derived(emptyLast(tabs));

	$effect(() => {
		void current;
		void ordered;
		const lit = strip?.querySelector<HTMLElement>('[aria-current="page"]');
		if (!strip || !lit) return;
		const box = strip.getBoundingClientRect();
		const tab = lit.getBoundingClientRect();
		if (tab.left >= box.left && tab.right <= box.right) return;
		strip.scrollLeft += tab.left - box.left - (box.width - tab.width) / 2;
	});
</script>

{#if phoneWidth.yes}
	<div class="strip">
		<Scroller horizontal visibility="scroll" onviewport={(element) => (strip = element)}>
			<div class="line"><Tabs tabs={ordered} {current} {label} /></div>
		</Scroller>
	</div>
{:else}
	<Tabs {tabs} {current} {label} />
{/if}

<style>
	.strip {
		flex: 1 0 100%;
		min-inline-size: 0;
		margin-block: calc(-1 * var(--space-2));
	}

	.line {
		inline-size: max-content;
		padding-block: var(--space-2);
	}

	.line :global(.row) {
		flex-wrap: nowrap;
	}
</style>
