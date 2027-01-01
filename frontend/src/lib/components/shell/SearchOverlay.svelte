<script lang="ts">
	/* NOT ON THE GALLERY: a singleton over the whole window, opened from the shared search state. */

	import { tick, untrack } from 'svelte';
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import SearchBox from '$lib/components/shell/SearchBox.svelte';
	import { arrive } from '$lib/shell/motion.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Veil from '$lib/components/common/Veil.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { keystrokeIsUnanswered } from '$lib/shell/layers';
	import { searchBox } from '$lib/search/search.svelte';
	import { matches } from '$lib/shell/shortcuts';

	let open = $state(false);
	closesOnBack({ open: () => open, close: () => (open = false) });

	$effect(() => {
		searchBox.sheetOpen = open;
	});

	let answered = 0;
	$effect(() => {
		const wanted = searchBox.sheetWanted;
		if (wanted === answered) return;
		answered = wanted;
		untrack(() => void show());
	});
	let sheet = $state<HTMLElement | null>(null);

	async function show() {
		open = true;
		await tick();
		sheet?.querySelector('input')?.focus();
	}

	afterNavigate(({ from, to }) => {
		if (searchBox.switching) {
			searchBox.switching = false;
			return;
		}
		if (!phoneWidth.yes && from && to && from.url.pathname === to.url.pathname) {
			const asked = (url: URL) => url.searchParams.get('q') ?? '';
			if (asked(from.url) === asked(to.url)) return;
		}
		open = false;
	});

	const inSettings = $derived(page.state.settings !== undefined);
	$effect(() => {
		if (inSettings) open = false;
	});

	function onEscape(event: KeyboardEvent) {
		if (event.key !== 'Escape' || !open) return;
		event.stopPropagation();
		open = false;
	}

	function onKeydown(event: KeyboardEvent) {
		if (!keystrokeIsUnanswered(event)) return;
		if (!matches(event, 'app.search')) return;
		event.preventDefault();
		void show();
	}
</script>

<svelte:window onkeydowncapture={onEscape} onkeydown={onKeydown} />

{#if open}
	<Veil label="Close search" layer="asset" onclose={() => (open = false)} />

	<div
		class="overlay"
		role="dialog"
		aria-modal="true"
		aria-label="Search"
		bind:this={sheet}
		transition:arrive={{ y: -8, pace: 'base', scale: 0.98 }}
	>
		<div class="box">
			<SearchBox exclusive />
		</div>
	</div>
{/if}

<style>
	.overlay {
		grid-area: 1 / 1 / -1 / -1;
		position: absolute;
		z-index: var(--z-asset-sheet);
		inset-block-start: calc(var(--topbar-height) + var(--space-16));
		inset-inline: 0;
		display: flex;
		justify-content: center;
		padding-inline: var(--space-6);
		pointer-events: none;
	}

	.box {
		inline-size: min(840px, 100%);
		pointer-events: auto;
		font-size: 1.125rem;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.overlay {
			inset-block-start: var(--space-2);
			padding-inline: var(--space-4);
		}
	}
</style>
