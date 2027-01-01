<script lang="ts">
	/* NOT ON THE GALLERY: the phone's top bar draws the one there is, from what the window is searching. */
	import { page } from '$app/state';
	import Button from '$lib/components/common/Button.svelte';
	import { addressQuery, searchBox } from '$lib/search/search.svelte';
	import { cardsSaid } from './filter-types';
	import { screenBar } from './screen-bar.svelte';

	const words = $derived(addressQuery(page.url.searchParams, screenBar.ownBox).trim());

	const count = $derived(page.url.pathname === '/browse' ? screenBar.tools.count : undefined);
	const said = $derived(count ? `Search ${cardsSaid('asset', count)}` : 'Search');
</script>

<div class="door" class:asked={words !== ''}>
	<Button
		tone="secondary"
		full
		icon="search"
		data-tip="search"
		aria-label={words ? `Search: ${words}` : said}
		aria-haspopup="dialog"
		onclick={() => searchBox.askForSheet()}
	>
		{words || said}
	</Button>
</div>

<style>
	.door {
		flex: 1;
		min-inline-size: 0;
	}

	.door.door > :global(.btn) {
		justify-content: flex-start;
		padding-inline: var(--space-3);
	}

	.door:not(.asked) > :global(.btn) {
		color: var(--sift-ink-3);
	}

	.door.door > :global(.btn > .label) {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		line-height: 1.5;
	}
</style>
