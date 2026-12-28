<script lang="ts">
	/* NOT ON THE GALLERY: the phone tab bar is a singleton the layout renders, fixed to the bottom of the
	   window and hidden on anything but a phone; a second one would duplicate it. */

	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { MOBILE_TABS, isTabActive } from './nav';

	const pathname = $derived(page.url.pathname);

	/* A guest is not offered a tab whose screen is an admin's, for the rail's reason: the server
	   refuses what is behind it, and a door that will not open is worse than none. */
	const tabs = $derived(MOBILE_TABS.filter((item) => !item.admin || session.isAdmin));
</script>

<nav class="tabs" aria-label="Main">
	{#each tabs as item (item.href)}
		{@const active = isTabActive(item, pathname)}
		<!-- Plain links: More is a screen at its own address, so Back lands on it again. -->
		<a href={item.href} class="tab" class:active aria-current={active ? 'page' : undefined}>
			<span class="lit"><Icon name={item.icon} filled={active} size={20} /></span>
			<span>{item.label}</span>
		</a>
	{/each}
</nav>

<style>
	/* Shown here, not by the layout: scoped style outranks a :global() rule aimed at it. */
	.tabs {
		grid-area: tabs;
		display: none;
		background: var(--sift-surface-1);
		border-top: 1px solid var(--border);
		/* Clear of the home indicator on a phone, and nothing extra where there isn't one. */
		padding-bottom: var(--safe-bottom);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.tabs {
			display: flex;
		}
	}

	.tab {
		flex: 1;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: var(--space-half);
		/* Over a finger's size (`--touch-target`): the glyph, the gap and the word. */
		min-height: var(--tab-bar-height);
		color: var(--sift-ink-2);
		text-decoration: none;
		font: var(--text-label);
		/* The lit colour steps over `--dur-instant`, as a selection does everywhere. */
		transition: color var(--dur-instant) var(--ease);
	}

	/* On its side a phone has the width: the word stands beside its glyph. */
	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		.tab {
			flex-direction: row;
			gap: var(--space-2);
		}
	}

	/* The lit tab's pill stands behind its glyph: a word's own width is too near the tab's. */
	.lit {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--space-12);
		block-size: calc(var(--space-6) + var(--space-1));
		border-radius: var(--radius-full);
		transition: background-color var(--dur-instant) var(--ease);
	}

	.tab.active {
		color: var(--sift-accent-text);
	}

	.tab.active .lit {
		background: var(--sift-accent-bg);
	}
</style>
